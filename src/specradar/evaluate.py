"""Compare SpecRadar with simpler systems on problems that 3GPP corrected later.

Usage:
    python -m specradar.evaluate cases                # choose development and no-known-fix cases
    python -m specradar.evaluate plan  [SET]          # cases, calls and cost limit, no model
    python -m specradar.evaluate run   [SET]          # every system, three times; can be stopped
    python -m specradar.evaluate label [SET]          # a person labels findings to check the judge
    python -m specradar.evaluate score [SET] [--check]   # the results table, no model
    python -m specradar.evaluate lint             # what the checks without a model find

SET is final_test (default), development or no_known_fix. Full answers quote the specification, so
they stay in data/evals. evals/results gets positions, labels and costs only.
"""

import argparse
import asyncio
import csv
import json
import random
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from math import comb, sqrt
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.memory import InMemorySaver
from tenacity import retry, retry_if_exception_type, stop_after_attempt

from specradar import agent, crs, lint, prompts, search, server
from specradar.spec import DATA, load, published, version_code

CASES = Path("evals")
RESULTS = Path("evals/results")
SETS = ("final_test", "development", "no_known_fix")
SYSTEMS = ("plain", "rag", "full")  # "no_challenge" is read from the same runs as "full"
REPEATS = 3
PARALLEL = 4
Row = dict[str, Any]


@dataclass(frozen=True)
class Case:
    name: str  # number of the correction, or the clause if there is none
    version: str
    clause: str
    correction: str

    @property
    def as_of(self) -> str:
        return published(version_code(self.version))


def read_cases(set_name: str) -> list[Case]:
    with (CASES / f"{set_name}.csv").open(newline="") as handle:
        return [
            Case(
                row["correction"] or row["clause"], row["version"], row["clause"], row["correction"]
            )
            for row in csv.DictReader(handle)
            if row["use"] == "yes"
        ]


def write_rows(path: Path, rows: list[Row]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


# Choosing cases with fixed rules, so that nobody picks the easy ones


def development_cases() -> list[Row]:
    """Older corrections about handover or re-establishment that change an existing procedure."""
    rows = []
    for request in crs.load():
        known = request.date <= crs.MODEL_CUTOFF and crs.SCOPE_WORDS.search(request.title)
        try:
            clauses = load(version_code(request.version_from))
        except FileNotFoundError:
            continue
        touched = Counter(c.clause for c in request.changes if c.clause.startswith("5."))
        touched = Counter({name: n for name, n in touched.items() if name in clauses})
        if known and touched and len(request.changes) <= 30:  # larger ones introduce features
            clause = touched.most_common(1)[0][0]
            rows.append(case_row(request.number, request.version_from, clause))
    return rows


def no_known_fix_cases(paired: list[Case]) -> list[Row]:
    """For each case, the clause of most similar length that no later version has changed.

    It comes from the same chapter if possible. No clause is used twice, not even in two versions.
    """
    changed = {change.clause for request in crs.load() for change in request.changes}
    used = {case.clause for case in paired}
    rows = []
    for case in paired:
        code = version_code(case.version)
        newest = next(branch[-1] for branch in lint.release_branches() if code in branch)
        now, later = load(code), load(newest)
        chapter, size = case.clause.split(".")[0], len(now[case.clause].text)
        candidates = [
            (number.split(".")[0] != chapter, abs(len(clause.text) - size), number)
            for number, clause in now.items()
            if number not in used
            and number not in changed
            and number in later
            and later[number].text == clause.text
        ]
        *_, number = min(candidates)
        used.add(number)
        rows.append(case_row("", case.version, number, f"paired with {case.name}"))
    return rows


def case_row(correction: str, version: str, clause: str, why: str = "fixed rule") -> Row:
    return {
        "correction": correction,
        "version": version,
        "clause": clause,
        "use": "yes",
        "kind": "",
        "why": why,
    }


# Running


def passages(case: Case) -> str:
    """What plain RAG adds: the clauses that search finds for this clause."""
    code = version_code(case.version)
    clauses = load(code)
    clause = clauses[case.clause]
    context = ""
    for number in search.combined_search(code, f"{clause.title}\n{clause.text}", 6):
        text = f"<clause>\n{clauses[number].heading}\n{clauses[number].text}\n</clause>\n"
        if number != case.clause and len(context) + len(text) <= agent.MAX_CONTEXT_CHARS:
            context += text
    return f"Related clauses:\n{context}\n"


@retry(retry=retry_if_exception_type(agent.ModelFailed), stop=stop_after_attempt(3), reraise=True)
async def answer(system: str, case: Case, model: BaseChatModel) -> tuple[list[Row], list[Row]]:
    """Findings and token use of one system on one case. It sees nothing newer than the version."""
    place = {"clause": case.clause, "version": case.version}
    async with agent.open_tools(case.as_of) as tools:
        if system == "full":
            graph = agent.build(model, tools, InMemorySaver(), review=False)
            state = await graph.ainvoke(
                place, {"configurable": {"thread_id": "1"}}, interrupt_before=["check_history"]
            )
            rebutted = {c["id"] for c in state.get("challenges", []) if c["answered"]}
            kept = [{**f, "reported": f["id"] not in rebutted} for f in state["findings"]]
            return kept + [{**f, "reported": False} for f in state["dropped"]], state["usage"]
        text = await agent.use(tools, "get_clause", **place)
    context = passages(case) if system == "rag" else ""
    found, usage = await agent.ask(
        model, system, prompts.Findings, prompts.PLAIN, f"{context}<clause>\n{text}\n</clause>"
    )
    findings = [f.model_dump() for f in found.findings[: prompts.MAX_FINDINGS]]
    return [{"id": f"F{i}", **f, "reported": True} for i, f in enumerate(findings, 1)], usage


def answer_path(set_name: str, system: str, case: Case, number: int) -> Path:
    name = case.name.replace("/", "_")
    return DATA / f"evals/{set_name}/{system}/{case.version}-{name}-{number}.json"


async def run(set_name: str, model: BaseChatModel) -> None:
    """Ask every system, then judge. Finished answers are on disk and are not asked again."""
    limit = asyncio.Semaphore(PARALLEL)

    async def one(system: str, case: Case, number: int) -> None:
        path = answer_path(set_name, system, case, number)
        if path.exists():
            return
        async with limit:
            start, error = time.monotonic(), ""
            try:
                findings, usage = await answer(system, case, model)
            except (agent.ModelFailed, agent.ModelRefused) as problem:
                findings, usage, error = [], [], f"{type(problem).__name__}: {problem}"
            seconds = round(time.monotonic() - start, 1)
            # The findings are final now. Only from here on may later corrections be opened.
            found = server.find_crs(case.clause, case.as_of)["found"]
            for finding in findings:
                match, used = await agent.find_fix(model, finding, found)
                finding["match"] = match["correction"] if match else ""
                usage += used
        path.parent.mkdir(parents=True, exist_ok=True)
        saved = {"findings": findings, "usage": usage, "seconds": seconds, "error": error}
        path.write_text(json.dumps(saved, indent=1, ensure_ascii=False))

    cases = read_cases(set_name)
    await asyncio.gather(
        *(one(system, case, n) for n in range(REPEATS) for case in cases for system in SYSTEMS)
    )
    export(set_name, cases)


def export(set_name: str, cases: list[Case]) -> None:
    """Write what may be published: numbers, labels and positions, no specification text."""
    runs, findings = [], []
    for case in cases:
        lines = [
            agent.normal(line.text) for line in load(version_code(case.version))[case.clause].lines
        ]
        for system in SYSTEMS:
            for number in range(REPEATS):
                saved = json.loads(answer_path(set_name, system, case, number).read_text())
                key = {"system": system, "version": case.version, "case": case.name, "run": number}
                by_step = defaultdict(list)
                for used in saved["usage"]:
                    by_step[used["step"]].append(used)
                judging = agent.cost(by_step.pop("history", []))
                runs.append(
                    {
                        **key,
                        "target": case.correction,
                        "seconds": saved["seconds"],
                        "cost": round(sum(agent.cost(used) for used in by_step.values()), 6),
                        "challenge_cost": round(agent.cost(by_step.get("challenge", [])), 6),
                        "judge_cost": round(judging, 6),
                        "error": saved["error"].split(":")[0],
                    }
                )
                for f in saved["findings"]:
                    start = agent.normal(f["quote"])[: agent.MIN_QUOTE_CHARS]
                    where = [i for i, line in enumerate(lines) if start and start in line]
                    findings.append(
                        {
                            **key,
                            "id": f["id"],
                            "kind": f["kind"],
                            "line": where[0] if where else "",
                            "quoted": int(agent.is_quoted(f["quote"], "\n".join(lines))),
                            "reported": int(f["reported"]),
                            "match": f["match"],
                        }
                    )
    write_rows(RESULTS / f"{set_name}_runs.csv", runs)
    if findings:
        write_rows(RESULTS / f"{set_name}_findings.csv", findings)


# Planning and labelling


def plan(set_name: str) -> str:
    """Calls and an upper limit of the cost, from text lengths. No model is called."""
    cases = read_cases(set_name)
    most = {"input": 0, "output": 0, "calls": 0}
    for case in cases:
        size = min(len(load(version_code(case.version))[case.clause].text), server.MAX_CHARS)
        context = agent.MAX_CONTEXT_CHARS
        rounds = agent.MAX_TOOL_ROUNDS + 1
        # characters read: plain, rag, hunt, then every finding challenged and judged
        read = size + 2 * (size + context) + prompts.MAX_FINDINGS * rounds * (size + context)
        judged = len(SYSTEMS) * prompts.MAX_FINDINGS * 20_000
        most["input"] += REPEATS * (read + judged) // 3  # at least 3 characters per token
        calls = len(SYSTEMS) + prompts.MAX_FINDINGS * (rounds + len(SYSTEMS))
        most["calls"] += REPEATS * calls
        most["output"] += REPEATS * calls * 2_000
    dollars = agent.cost([{"input": 0, "output": most["output"]}]) + most["input"] * 0.10 / 1e6
    return (
        f"{set_name}: {len(cases)} cases x {len(SYSTEMS)} systems x {REPEATS} runs\n"
        f"at most {most['calls']} calls, {most['input'] / 1e6:.0f} million tokens read, "
        f"about ${dollars:.0f} with {agent.MODEL}"
    )


def label(set_name: str, count: int = 50) -> None:
    """Ask a person about random findings. The answers check the judge and give the precision."""
    path = RESULTS / f"{set_name}_labels.csv"
    done = read_rows(path)
    seen = {(r["system"], r["version"], r["case"], r["run"], r["id"]) for r in done}
    pairs = []
    for case in read_cases(set_name):
        for system in SYSTEMS:
            for number in range(REPEATS):
                saved = json.loads(answer_path(set_name, system, case, number).read_text())
                pairs += [(system, case, number, f) for f in saved["findings"]]
    random.Random(0).shuffle(pairs)
    requests = {request.number: request for request in crs.load()}
    for system, case, number, f in pairs:
        key = (system, case.version, case.name, str(number), f["id"])
        if len(done) >= count or key in seen:
            continue
        print(f"\n--- {len(done) + 1} of {count}: clause {case.clause}, version {case.version}")
        for name in ("quote", "situation", "problem"):
            print(f"{name}: {f[name]}")
        if case.correction:
            print(f"\nCorrection {case.correction}: {requests[case.correction].reason}")
        same = input("Same problem as the correction? y/n ") if case.correction else ""
        real = input("A real problem in the text? y/n/? ")
        columns = ("system", "version", "case", "run", "id")
        done.append({**dict(zip(columns, key, strict=True)), "same": same, "real": real})
        write_rows(path, done)


# Scoring


def wilson(hits: int, total: int) -> tuple[float, float]:
    """95% range for a share. Unlike "plus or minus", it is right for small numbers too."""
    if not total:
        return 0.0, 1.0
    z, share = 1.96, hits / total
    middle = share + z * z / (2 * total)
    spread = z * sqrt(share * (1 - share) / total + z * z / (4 * total * total))
    return (middle - spread) / (1 + z * z / total), (middle + spread) / (1 + z * z / total)


def share(hits: int, total: int) -> str:
    low, high = wilson(hits, total)
    return f"{hits}/{total} = {hits / total:.0%} ({low:.0%} to {high:.0%})" if total else "none"


def sign_test(only_first: int, only_second: int) -> float:
    """Chance of a split at least this uneven if both systems were equally good."""
    total = only_first + only_second
    tail = sum(comb(total, k) for k in range(min(only_first, only_second) + 1)) / 2**total
    return min(1.0, 2 * tail)


def found_by(findings: Iterable[dict[str, str]], runs: list[dict[str, str]]) -> dict[str, set[str]]:
    """For each system, the cases it found in most of the runs."""
    target = {(r["version"], r["case"]): r["target"] for r in runs}
    hits: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for f in findings:
        if f["match"] and f["match"] == target[f["version"], f["case"]]:
            if f["reported"] == "1":
                hits[f["system"]][f["case"]].add(f["run"])
            if f["system"] == "full" and f["quoted"] == "1":
                hits["no_challenge"][f["case"]].add(f["run"])
    return {
        system: {case for case, seen in cases.items() if len(seen) * 2 > REPEATS}
        for system, cases in hits.items()
    }


def score(set_name: str) -> dict[str, int]:
    """Print the results table. Returns the number of cases each system found."""
    runs = read_rows(RESULTS / f"{set_name}_runs.csv")
    findings = read_rows(RESULTS / f"{set_name}_findings.csv")
    if not runs:
        print(f"{set_name}: no saved results yet. Run: python -m specradar.evaluate run {set_name}")
        return {}
    cases = {(r["version"], r["case"]) for r in runs}
    with_target = {r["case"] for r in runs if r["target"]}
    found = found_by(findings, runs)
    print(f"{set_name}: {len(cases)} cases, {REPEATS} runs each, found = in most of the runs\n")
    print(f"{'system':<14}{'found (95% range)':<30}{'findings':>9}{'cost':>10}{'seconds':>9}")
    for system in (*SYSTEMS, "no_challenge"):
        source = "full" if system == "no_challenge" else system
        mine = [r for r in runs if r["system"] == source]
        reported = [
            f
            for f in findings
            if f["system"] == source
            and (f["quoted"] if system == "no_challenge" else f["reported"]) == "1"
        ]
        cost = sum(float(r["cost"]) for r in mine)
        if system == "no_challenge":
            cost -= sum(float(r["challenge_cost"]) for r in mine)
        seconds = sum(float(r["seconds"]) for r in mine) / len(mine)
        print(
            f"{system:<14}{share(len(found.get(system, ())), len(with_target)):<30}"
            f"{len(reported) / len(mine):>9.1f}{'$' + format(cost / len(mine), '.4f'):>10}"
            + (f"{seconds:>9.0f}" if system != "no_challenge" else f"{'-':>9}")
        )
    invented = Counter(f["system"] for f in findings if f["quoted"] == "0")
    failed = Counter(r["system"] for r in runs if r["error"])
    print(
        f"\nfindings, cost and seconds are per clause. Invented quotes: {dict(invented) or 'none'}."
    )
    print(f"Runs without an answer: {dict(failed) or 'none'}.")
    # Chosen before any run: some problems only show next to another specification.
    rows = read_rows(CASES / f"{set_name}.csv")
    alone = {row["correction"] for row in rows if row.get("evidence") == "this spec"}
    if alone:
        print("\nOnly problems that this specification alone can show")
        for system in (*SYSTEMS, "no_challenge"):
            print(f"  {system:<12}{share(len(found.get(system, set()) & alone), len(alone))}")
    if with_target:
        print("\nCase by case (p: chance of such a split if both were equally good)")
        for other in ("plain", "rag", "no_challenge"):
            first, second = found.get("full", set()), found.get(other, set())
            a, b = len(first - second), len(second - first)
            print(f"  only full {a}, only {other} {b}, p = {sign_test(a, b):.2f}")
    score_labels(set_name, findings)
    return {system: len(cases) for system, cases in found.items()}


def score_labels(set_name: str, findings: list[dict[str, str]]) -> None:
    """How often the judge agrees with a person, and how many findings are real."""
    columns = ("system", "version", "case", "run", "id")
    judged = {tuple(f[c] for c in columns): f for f in findings}
    labels = read_rows(RESULTS / f"{set_name}_labels.csv")
    checked = [r for r in labels if r["same"] in ("y", "n")]
    agree = sum(
        (judged[tuple(r[c] for c in columns)]["match"] == r["case"]) == (r["same"] == "y")
        for r in checked
    )
    print(f"\nJudge agrees with a person: {share(agree, len(checked))}")
    for system in SYSTEMS:
        mine = [r for r in labels if r["system"] == system and r["real"] in ("y", "n")]
        print(f"Real findings, {system}: {share(sum(r['real'] == 'y' for r in mine), len(mine))}")


def score_lint() -> None:
    """Count the corrections that take out something the checks without a model had flagged."""
    in_final_test = {case.correction for case in read_cases("final_test")}
    flagged: dict[str, list[lint.Defect]] = {}
    rows = []
    for request in crs.load():
        code = version_code(request.version_from)
        try:
            flagged[code] = flagged.get(code) or lint.defects(load(code))
        except FileNotFoundError:
            continue
        found = lint.removed_by(request.changes, flagged[code])
        recent = "final_test" if request.number in in_final_test else "left out"
        rows.append(
            {
                "correction": request.number,
                "version": request.version_from,
                "set": recent if request.date > crs.MODEL_CUTOFF else "older",
                "clause": " ".join(dict.fromkeys(defect.clause for defect in found)),
                "found": " ".join(dict.fromkeys(defect.name for defect in found)),
            }
        )
    write_rows(RESULTS / "lint_corrections.csv", rows)
    print("corrections that remove a defect flagged without a model")
    for name in ("final_test", "left out", "older"):
        mine = [row["found"] != "" for row in rows if row["set"] == name]
        print(f"  {name:<12}{share(sum(mine), len(mine))}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("command", choices=["cases", "plan", "run", "label", "score", "lint"])
    parser.add_argument("set", nargs="?", default="final_test", choices=SETS)
    parser.add_argument("--check", action="store_true", help="fail if below the saved baseline")
    arguments = parser.parse_args()
    if arguments.command == "cases":
        write_rows(CASES / "development.csv", development_cases())
        write_rows(CASES / "no_known_fix.csv", no_known_fix_cases(read_cases("final_test")))
    elif arguments.command == "plan":
        print(plan(arguments.set))
    elif arguments.command == "run":
        asyncio.run(run(arguments.set, agent.chat_model()))
        score(arguments.set)
    elif arguments.command == "label":
        label(arguments.set)
    elif arguments.command == "lint":
        score_lint()
    else:
        found = score(arguments.set)
        baseline = RESULTS / "baseline.json"
        if arguments.check and found and baseline.exists():
            least = json.loads(baseline.read_text()).get(arguments.set, 0)
            if found.get("full", 0) < least:
                sys.exit(f"full found {found.get('full', 0)} cases, the baseline is {least}")


if __name__ == "__main__":
    main()
