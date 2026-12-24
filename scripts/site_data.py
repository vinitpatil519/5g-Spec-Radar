"""Write the data of the website from the saved results. No 3GPP text is read or written.

Usage: uv run python scripts/site_data.py     # before "npm run build" in site/
"""

import asyncio
import csv
import json
import os
import re
import shutil
import zipfile
from collections import defaultdict
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from specradar.__main__ import demo_folder

RESULTS = Path("evals/results")
SITE = Path("site")
RULER = f"\n\n{'-' * 78}\n\n"


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def mistakes() -> list[dict[str, str]]:
    """One entry per real mistake, with its first day and, if 3GPP removed it, the last."""
    labels = {(r["kind"], r["name"] or r["clause"]): r for r in rows(Path("evals/lint_labels.csv"))}
    fates = defaultdict(list)
    for row in rows(RESULTS / "lint_history.csv"):
        fates[row["kind"], row["name"] or row["clause"]].append(row)
    found = []
    for key, seen in fates.items():
        if labels[key]["verdict"] != "real":
            continue
        first = min(seen, key=lambda r: r["seen_on"])
        removed = [r for r in seen if r["removed_on"]]
        last = min(removed, key=lambda r: r["removed_on"]) if removed else None
        found.append(
            {
                "name": first["name"] or "else",
                "kind": first["kind"],
                "clause": first["clause"],
                "why": labels[key]["why"],
                "fix": first["fix"],
                "seen": first["seen_on"],
                "seenIn": first["first_seen"],
                "fixed": last["removed_on"] if last else "",
                "fixedIn": last["removed_in"] if last else "",
            }
        )
    return sorted(found, key=lambda m: (m["seen"], m["name"]))


def example() -> dict[str, Any]:
    """The text that the checker shows first, with its results, so that nobody has to wait."""
    from specradar.lint import check_text

    text = (SITE / "example.txt").read_text().rstrip("\n")
    return {"text": text, "found": check_text(text)}


async def recorded_run() -> dict[str, Any]:
    """The agent on the made-up example, up to the point where it waits for a person."""
    folder = demo_folder()
    os.environ["SPECRADAR_DATA"] = str(folder)
    from langgraph.checkpoint.memory import InMemorySaver

    from specradar import agent, spec
    from specradar.scripted import ScriptedModel

    if folder != spec.DATA:
        raise SystemExit("This would publish text of a real specification.")
    model = ScriptedModel(script=json.loads((folder / "script.json").read_text()))
    config: Any = {"configurable": {"thread_id": "site"}}
    async with agent.open_tools(spec.published("j40")) as tools:
        graph = agent.build(model, tools, InMemorySaver())
        state = await graph.ainvoke({"clause": "5.1.2", "version": "19.4.0"}, config)
        waiting = (await graph.aget_state(config)).interrupts
    return {
        "clause": spec.load("j40")["5.1.2"].heading,
        "text": state["text"].split("\n", 1)[1],
        "findings": waiting[0].value["findings"],
        "dropped": state["dropped"],
    }


def percent(hits: int, total: int) -> str:
    from specradar.evaluate import wilson  # late, because it fixes the data folder

    low, high = wilson(hits, total)
    return f"{hits / total:.0%} ({low:.0%} to {high:.0%})"


def hidden() -> int:
    """How many corrections the leak guard was checked with. Stops if one of them was visible."""
    text = (RESULTS / "change_requests.txt").read_text()
    visible, checked = re.findall(r"(\d+) of (\d+) corrections are visible", text)[0]
    if visible != "0":
        raise SystemExit("The leak guard failed, so the page must not say that it works.")
    return int(checked)


def facts() -> dict[str, Any]:
    found = mistakes()
    labels = rows(Path("evals/lint_labels.csv"))
    flagged = len(
        {(r["kind"], r["name"] or r["clause"]) for r in rows(RESULTS / "lint_history.csv")}
    )
    fixed = sum(m["fixed"] != "" for m in found)
    cases = rows(Path("evals/final_test.csv"))
    versions = rows(RESULTS / "versions.csv")
    return {
        "mistakes": found,
        "flagged": flagged,
        "real": len(found),
        "judged": len(labels),
        "agreed": sum(r["first"] == r["second"] for r in labels),
        "realShare": percent(len(found), flagged),
        "fixed": fixed,
        "fixedShare": percent(fixed, len(found)),
        "hidden": hidden(),
        "versions": len(versions),
        "firstDay": min(v["published"] for v in versions),
        "lastDay": max(v["published"] for v in versions),
        "newest": max(versions, key=lambda v: (v["published"], v["version"]))["version"],
        "corrections": len(cases),
        "cases": sum(c["use"] == "yes" for c in cases),
    }


def pack(target: Path, files: dict[str, Path]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(files.items()):
            archive.write(path, name)


def main() -> None:
    data = SITE / "src/data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "run.json").write_text(json.dumps(asyncio.run(recorded_run()), indent=1))
    (data / "example.json").write_text(json.dumps(example(), indent=1))
    numbers = facts()
    (data / "facts.json").write_text(json.dumps(numbers, indent=1))
    text = (SITE / "llms.template.txt").read_text()
    for key, value in numbers.items():
        text = text.replace("{" + key + "}", str(value))
    text = text.replace("{open}", str(numbers["real"] - numbers["fixed"]))
    (SITE / "public").mkdir(exist_ok=True)
    (SITE / "public/llms.txt").write_text(text)
    # The checks run in the browser. These are the same files that the command line uses.
    source = Path("src/specradar")
    code = {f"specradar/{n}": source / n for n in ("__init__.py", "spec.py", "lint.py")}
    pack(SITE / "public/engine/specradar.zip", code)
    found = find_spec("docx")
    assert found and found.origin
    package = Path(found.origin).parent
    files = {f"docx/{p.relative_to(package)}": p for p in package.rglob("*") if p.is_file()}
    files = {name: path for name, path in files.items() if "__pycache__" not in name}
    typing_extensions = find_spec("typing_extensions")
    assert typing_extensions and typing_extensions.origin
    files["typing_extensions.py"] = Path(typing_extensions.origin)
    pack(SITE / "public/engine/docx.zip", files)
    # Licences of the Python parts. site/scripts/engine.mjs adds the others and publishes them.
    texts = [
        f"{name}\n\n{file.read_text()}"
        for name in ("python-docx", "typing_extensions", "lxml")
        for file in metadata.files(name) or []
        if "licenses" in file.parts
    ]
    (data / "licenses.txt").write_text(RULER.join(texts))
    shutil.copy("evals/results/lint_history.csv", SITE / "public/mistakes.csv")
    print(f"{numbers['real']} mistakes, {numbers['fixed']} fixed, {numbers['versions']} versions")


if __name__ == "__main__":
    main()
