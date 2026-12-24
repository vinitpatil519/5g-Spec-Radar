"""The SpecRadar agent: an explicit LangGraph workflow that hunts, challenges and checks history.

Usage:
    specradar hunt 5.3.7.2 19.4.0             start a run; it stops for a person to review
    specradar hunt --resume 5.3.7.2@19.4.0    continue a stopped run
    specradar demo                            no API key: the made-up example. The answers of the
                                              model are written by hand, everything else is real.
"""

import argparse
import asyncio
import json
import operator
import os
import sys
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from dotenv import dotenv_values
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langchain_mcp_adapters.sessions import create_session
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, RetryPolicy, Send, interrupt
from pydantic import BaseModel, SecretStr, ValidationError
from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel

from specradar import prompts, spec
from specradar.crs import squash
from specradar.scripted import ScriptedModel

MODEL = "claude-haiku-5-5"
MAX_TOOL_ROUNDS = 3
MAX_CONTEXT_CHARS = 40_000
MIN_QUOTE_CHARS = 20  # "the UE shall:" is in every clause and proves nothing
Label = Literal["fixed_later", "still_open", "false_alarm"]


class State(TypedDict, total=False):
    clause: str
    version: str
    text: str
    context: str
    proposed: list[dict[str, Any]]
    findings: list[dict[str, Any]]  # quote checked; one "id" each
    dropped: list[dict[str, Any]]  # quote not in the clause
    challenges: Annotated[list[dict[str, Any]], operator.add]
    matches: list[dict[str, Any]]
    reviewed: list[dict[str, Any]]
    report: str
    usage: Annotated[list[dict[str, Any]], operator.add]


class ModelFailed(Exception):
    """The model gave no usable answer: cut off, or not in the requested format."""


class ModelRefused(Exception):
    """The model declined. Asking again would give the same result."""


# Rules in plain code


def normal(text: str) -> str:
    for fancy, plain in {"“": '"', "”": '"', "’": "'", "‘": "'", "–": "-", "‑": "-"}.items():
        text = text.replace(fancy, plain)
    return squash(text)


def is_quoted(quote: str, source: str) -> bool:
    """True if the quote is in the source word for word. Only spacing and quote marks may differ."""
    return len(normal(quote)) >= MIN_QUOTE_CHARS and normal(quote) in normal(source)


def label(answered: bool, fixed_by: str | None) -> Label:
    """The label rule: what 3GPP did counts most, then what the text says.

    A later correction outranks our own challenge step: if 3GPP fixed it, it was a real problem.
    "No correction" alone never makes a false alarm. That needs text that settles the case.
    """
    if fixed_by:
        return "fixed_later"
    return "false_alarm" if answered else "still_open"


# Model and tools


def chat_model(name: str = MODEL) -> BaseChatModel:
    # Only this one value is taken from .env: a file in the current folder must not be able to
    # change other settings, such as where requests are sent.
    key = os.environ.get("ANTHROPIC_API_KEY") or dotenv_values(".env").get("ANTHROPIC_API_KEY")
    if not key:
        raise SystemExit(
            "No API key found. Copy .env.example to .env and put your key there.\n"
            "To look around without a key: specradar demo"
        )
    return ChatAnthropic(
        model_name=name,
        api_key=SecretStr(key),
        max_tokens_to_sample=16_000,
        output_config={"effort": "medium"},
        max_retries=4,
        timeout=300,
        stop=None,
    )


@asynccontextmanager
async def open_tools(as_of: str | None) -> AsyncIterator[list[BaseTool]]:
    """Start our MCP server. With as_of, it cannot show anything published after that day."""
    guard = ["--as-of", as_of] if as_of else []
    connection: Any = {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "specradar.server", *guard],
        "env": {"SPECRADAR_DATA": str(spec.DATA)},  # the server never gets the API key
    }
    try:
        async with create_session(connection) as session:
            await session.initialize()
            yield await load_mcp_tools(session)
    except BaseExceptionGroup as group:  # the session wraps every error raised while it is open
        error: BaseException = group
        while isinstance(error, BaseExceptionGroup) and len(error.exceptions) == 1:
            error = error.exceptions[0]
        raise error from None


async def use(tools: Sequence[BaseTool], name: str, **arguments: str) -> str:
    """Call one tool from code. Raises RuntimeError if it fails."""
    tool = next(tool for tool in tools if tool.name == name)
    message = await tool.ainvoke({"name": name, "args": arguments, "id": name, "type": "tool_call"})
    if message.status == "error":
        raise RuntimeError(f"{name}({arguments}): {message.text}")
    return str(message.text)


async def ask[Answer: BaseModel](
    model: BaseChatModel,
    step: str,
    answer: type[Answer],
    system: str,
    question: str,
    tools: Sequence[BaseTool] = (),
) -> tuple[Answer, list[dict[str, Any]]]:
    """Ask for an answer in a fixed format. The model may call tools for a few rounds first."""
    messages: list[BaseMessage] = [SystemMessage(system), HumanMessage(question)]
    usage = []
    for tool_round in range(MAX_TOOL_ROUNDS + 1):
        options: dict[str, Any] = {"response_format": answer}
        if tools and tool_round == MAX_TOOL_ROUNDS:
            options["tool_choice"] = {"type": "none"}
        bound = model.bind_tools(tools, **options) if tools else model.bind(**options)
        reply = await bound.ainvoke(messages)
        assert isinstance(reply, AIMessage)
        counted = reply.usage_metadata or {"input_tokens": 0, "output_tokens": 0}
        usage.append(
            {"step": step, "input": counted["input_tokens"], "output": counted["output_tokens"]}
        )
        reason = reply.response_metadata.get("stop_reason")
        if reason == "refusal":
            raise ModelRefused(f"{step}: {reply.response_metadata.get('stop_details')}")
        if reason in ("max_tokens", "schema_enforcement_failed"):
            raise ModelFailed(f"{step}: stopped because of {reason}")
        messages.append(reply)
        if not reply.tool_calls:
            try:
                return answer.model_validate_json(str(reply.text)), usage
            except ValidationError as error:
                raise ModelFailed(f"{step}: {error}") from error
        by_name = {tool.name: tool for tool in tools}
        messages += [await by_name[call["name"]].ainvoke(call) for call in reply.tool_calls]
    raise ModelFailed(f"{step}: no answer after {MAX_TOOL_ROUNDS} tool rounds")


async def find_fix(
    model: BaseChatModel, finding: dict[str, Any], corrections: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """The correction that fixes this finding, if any. A match without a real quote is ignored."""
    if not corrections:
        return None, []
    shown = {key: finding[key] for key in prompts.Finding.model_fields}
    result, usage = await ask(
        model,
        "history",
        prompts.Match,
        prompts.HISTORY,
        f"The finding:\n{json.dumps(shown, indent=1, ensure_ascii=False)}\n\n"
        f"Later corrections:\n{json.dumps(corrections, indent=1, ensure_ascii=False)}",
    )
    correction = next((c for c in corrections if c["number"] == result.correction), None)
    if not correction:
        return None, usage
    source = [correction["reason"], *(change["new"] for change in correction["changes"])]
    if not is_quoted(result.quote, "\n".join(source)):
        return None, usage
    return {
        "correction": correction["number"],
        "applied_in": correction["applied_in"],
        "explanation": result.explanation,
    }, usage


# The workflow


def build(
    model: BaseChatModel,
    hunting_tools: Sequence[BaseTool],
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    challenge_findings: bool = True,
    review: bool = True,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Wire the steps. The last two switches are for the evaluation, which has no reviewer."""

    async def load(state: State) -> State:
        clause, version = state["clause"], state["version"]
        text = await use(hunting_tools, "get_clause", clause=clause, version=version)
        traced = json.loads(
            await use(hunting_tools, "trace_references", clause=clause, version=version)
        )
        context, left_out = "", []
        for number in traced["clauses"]:
            other = await use(hunting_tools, "get_clause", clause=number, version=version)
            if len(context) + len(other) > MAX_CONTEXT_CHARS:
                left_out.append(number)
            else:
                context += f"\n<clause>\n{other}\n</clause>"
        if left_out:
            context += f"\nAlso mentioned, but too long to show: {', '.join(left_out)}"
        return {"text": text, "context": context}

    async def hunt(state: State) -> State:
        found, usage = await ask(
            model,
            "hunt",
            prompts.Findings,
            prompts.HUNT,
            f"Clauses this clause refers to:{state['context'] or ' none'}\n\n"
            f"The clause to review:\n<clause>\n{state['text']}\n</clause>",
        )
        proposed = [f.model_dump() for f in found.findings[: prompts.MAX_FINDINGS]]
        return {"proposed": proposed, "usage": usage}

    def check_quotes(state: State) -> State:
        numbered = [{"id": f"F{i}", **f} for i, f in enumerate(state["proposed"], 1)]
        kept = [f for f in numbered if is_quoted(f["quote"], state["text"])]
        return {"findings": kept, "dropped": [f for f in numbered if f not in kept]}

    def after_quotes(state: State) -> list[Send] | str:
        if not state["findings"]:
            return "report"
        if not challenge_findings:
            return "check_history"
        return [Send("challenge", {**state, "findings": [f]}) for f in state["findings"]]

    async def challenge(state: State) -> State:
        """Try to disprove one finding. LangGraph runs one copy of this step per finding."""
        finding = state["findings"][0]
        claim = {key: value for key, value in finding.items() if key != "id"}
        result, usage = await ask(
            model,
            "challenge",
            prompts.Challenge,
            prompts.CHALLENGE,
            f"Version: {state['version']}\n\n<clause>\n{state['text']}\n</clause>\n\n"
            f"The claim:\n{json.dumps(claim, indent=1, ensure_ascii=False)}",
            hunting_tools,
        )
        # The challenge must prove its case too: a rebuttal without a real quote does not count.
        answered = result.verdict == "answered"
        if answered:
            try:
                source = await use(
                    hunting_tools, "get_clause", clause=result.clause, version=state["version"]
                )
            except RuntimeError:
                source = ""
            answered = is_quoted(result.quote, source)
        outcome = {**result.model_dump(), "id": finding["id"], "answered": answered}
        return {"challenges": [outcome], "usage": usage}

    async def check_history(state: State) -> State:
        """The only step that may see later corrections. The findings are already saved."""
        day = spec.published(spec.version_code(state["version"]))
        async with open_tools(as_of=None) as tools:
            found = json.loads(await use(tools, "find_crs", clause=state["clause"], after=day))
        matches, usage = [], []
        for finding in state["findings"]:
            match, used = await find_fix(model, finding, found["found"])
            usage += used
            if match:
                matches.append({"id": finding["id"], **match})
        return {"matches": matches, "usage": usage}

    def labelled(state: State) -> list[dict[str, Any]]:
        challenges = {c["id"]: c for c in state.get("challenges", [])}
        matches = {m["id"]: m for m in state.get("matches", [])}
        return [
            {
                **finding,
                "challenge": challenges.get(finding["id"]),
                "fixed_by": matches.get(finding["id"]),
                "label": label(
                    challenges.get(finding["id"], {}).get("answered", False),
                    matches.get(finding["id"], {}).get("correction"),
                ),
            }
            for finding in state["findings"]
        ]

    def human_review(state: State) -> State:
        """Pause until a person has decided on every finding."""
        findings = labelled(state)
        if not review:
            return {"reviewed": [{**f, "decision": "not_reviewed"} for f in findings]}
        problem = ""
        while True:
            decisions = interrupt({"findings": findings, "problem": problem})
            problem = check_decisions(decisions, [f["id"] for f in findings])
            if not problem:
                break
        return {
            "reviewed": [
                {**f, **decisions[f["id"]].get("changes", {}), **decisions[f["id"]]}
                for f in findings
            ]
        }

    def report(state: State) -> State:
        return {"report": write_report(state)}

    retry = RetryPolicy(max_attempts=3, retry_on=ModelFailed)
    graph = StateGraph(State)
    graph.add_node("load", load)
    graph.add_node("hunt", hunt, retry_policy=retry)
    graph.add_node("check_quotes", check_quotes)
    graph.add_node("challenge", challenge, retry_policy=retry)
    graph.add_node("check_history", check_history, retry_policy=retry)
    graph.add_node("human_review", human_review)
    graph.add_node("report", report)
    graph.add_edge(START, "load")
    graph.add_edge("load", "hunt")
    graph.add_edge("hunt", "check_quotes")
    graph.add_conditional_edges(
        "check_quotes", after_quotes, ["challenge", "check_history", "report"]
    )
    graph.add_edge("challenge", "check_history")
    graph.add_edge("check_history", "human_review")
    graph.add_edge("human_review", "report")
    graph.add_edge("report", END)
    return graph.compile(checkpointer=checkpointer)


def check_decisions(decisions: Any, ids: list[str]) -> str:
    """Return what is wrong with a reviewer's answer, or an empty string."""
    if not isinstance(decisions, dict) or set(decisions) != set(ids):
        return f"give one decision for each of {', '.join(ids)}"
    for number, decision in decisions.items():
        if decision.get("decision") not in ("approve", "edit", "reject"):
            return f"{number}: the decision must be approve, edit or reject"
        changes = decision.get("changes", {})
        if not set(changes) <= {"situation", "problem", "behaviours", "label"}:
            return f"{number}: only situation, problem, behaviours and label can be edited"
        if changes.get("label", "still_open") not in ("still_open", "false_alarm"):
            return f"{number}: fixed_later needs a correction, so it cannot be set by hand"
        if decision["decision"] == "edit" and not changes:
            return f"{number}: an edit needs changes"
    return ""


def write_report(state: State) -> str:
    lines = [f"# Clause {state['clause']}, version {state['version']}", ""]
    kept = [f for f in state.get("reviewed", []) if f["decision"] != "reject"]
    if not kept:
        lines += ["No findings.", ""]
    for finding in kept:
        lines += [
            f"## {finding['id']}: {finding['kind']}, {finding['label'].replace('_', ' ')}",
            "",
            f"> {squash(finding['quote'])}",
            "",
            f"**Situation:** {finding['situation']}",
            "",
            f"**Problem:** {finding['problem']}",
            "",
            *(
                f"- Product {name}: {b}"
                for name, b in zip("AB", finding["behaviours"], strict=False)
            ),
            "",
        ]
        if fix := finding["fixed_by"]:
            source = f"CR {fix['correction']} in version {fix['applied_in']}"
            lines += [f"**Fixed by** {source}: {fix['explanation']}", ""]
        if (rebuttal := finding["challenge"]) and rebuttal["answered"]:
            lines += [f"**Settled by** clause {rebuttal['clause']}: {rebuttal['explanation']}", ""]
        if finding["label"] == "still_open":
            lines += [
                "**Draft test**",
                "",
                f"1. Bring the device under test to this situation: {finding['situation']}",
                "2. Record what it does next, with timers and messages.",
                "3. Repeat with a second product. Different behaviour confirms the finding:",
                *(f"   - {behaviour}" for behaviour in finding["behaviours"]),
                "",
            ]
        lines += [f"Review: {finding['decision'].replace('_', ' ')}", ""]
    if state.get("dropped"):
        lines += [f"Dropped before review, quote not in the clause: {len(state['dropped'])}", ""]
    total = cost(state.get("usage", []))
    lines += [f"Cost: ${total:.4f} for {len(state.get('usage', []))} model calls", ""]
    return "\n".join(lines)


def cost(usage: list[dict[str, Any]]) -> float:
    """Dollars at claude-haiku-5-5 prices. A prompt above 100,000 tokens costs five times more."""
    return sum(
        (u["input"] * 0.10 + u["output"] * 0.50) * (5 if u["input"] > 100_000 else 1) / 1e6
        for u in usage
    )


# Command line


console = Console(highlight=False)
CHOICES = {word[:n]: word for word in ("approve", "edit", "reject") for n in (1, len(word))}
COLOURS = {"fixed_later": "green", "still_open": "red", "false_alarm": "yellow"}


def describe(step: str, update: State) -> str:
    """One line about a finished step, for the person who is waiting."""
    if step == "load":
        return "Read the clause and the clauses it refers to"
    if step == "hunt":
        return f"Found {len(update['proposed'])} possible problems"
    if step == "check_quotes":
        dropped = len(update["dropped"])
        return "Checked every quote against the text" + (
            f": {dropped} was invented, dropped" if dropped else ""
        )
    if step == "challenge":
        outcome = update["challenges"][0]
        return f"Tried to disprove {outcome['id']}: " + (
            f"clause {outcome['clause']} already answers it"
            if outcome["answered"]
            else "it still stands"
        )
    if step == "check_history":
        fixes = [f"{m['id']} was fixed by CR {m['correction']}" for m in update["matches"]]
        return "Looked for later corrections: " + (", ".join(fixes) or "none fits")
    return ""


def ask_reviewer(question: dict[str, Any]) -> dict[str, Any]:
    if question["problem"]:
        console.print(f"\nPlease fix: {escape(question['problem'])}")
    decisions = {}
    for finding in question["findings"]:
        parts = {
            "The text says": finding["quote"],
            "When this happens": finding["situation"],
            "The problem": finding["problem"],
            "So two products can differ": "\n".join(f"- {b}" for b in finding["behaviours"]),
        }
        console.print(
            Panel(
                "\n\n".join(f"[dim]{name}[/]\n{escape(text)}" for name, text in parts.items()),
                title=f"{finding['id']}  {finding['kind']}, {finding['label'].replace('_', ' ')}",
                title_align="left",
                border_style=COLOURS[finding["label"]],
            )
        )
        choice = ""
        while choice not in CHOICES:
            choice = input("(a)pprove, (e)dit or (r)eject? ").strip().lower()
        decision: dict[str, Any] = {"decision": CHOICES[choice]}
        if decision["decision"] == "edit":
            problem = ""
            while not problem:
                problem = input("New problem text: ").strip()
            decision["changes"] = {"problem": problem}
        decisions[finding["id"]] = decision
    return decisions


async def run(model: BaseChatModel, clause: str, version: str, resume: bool = False) -> str:
    """Run one clause to its report, asking the reviewer on the way. Progress is saved on disk."""
    thread = f"{clause}@{version}"
    config: Any = {"configurable": {"thread_id": thread}}
    as_of = spec.published(spec.version_code(version))
    database = spec.DATA / "interim/runs.sqlite"
    async with (
        AsyncSqliteSaver.from_conn_string(str(database)) as saver,
        open_tools(as_of) as tools,
    ):
        await saver.setup()
        graph = build(model, tools, saver)
        if not resume:
            await saver.adelete_thread(thread)
        elif not (await graph.aget_state(config)).next:
            raise SystemExit(f"nothing to resume for {thread}")
        step: Any = None if resume else {"clause": clause, "version": version}
        while True:
            with console.status("Working"):
                async for updates in graph.astream(step, config, stream_mode="updates"):
                    for name, update in updates.items():
                        if line := describe(name, update):
                            console.print(f"[green]✓[/] {escape(line)}")
            snapshot = await graph.aget_state(config)
            if not snapshot.interrupts:
                state = snapshot.values
                break
            try:
                step = Command(resume=ask_reviewer(snapshot.interrupts[0].value))
            except (EOFError, KeyboardInterrupt):
                raise SystemExit(f"\nSaved. Continue with --resume {thread}") from None
    folder = spec.DATA / "reports"
    folder.mkdir(exist_ok=True)
    name = thread.replace("/", "_")
    (folder / f"{name}.json").write_text(json.dumps(state, indent=1, ensure_ascii=False))
    path: Path = folder / f"{name}.md"
    path.write_text(state["report"])
    console.print("", Markdown(state["report"]), f"\nSaved to {escape(str(path))}")
    return str(state["report"])


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("clause", nargs="?")
    parser.add_argument("version", nargs="?")
    parser.add_argument("--resume", metavar="CLAUSE@VERSION")
    parser.add_argument("--scripted", metavar="FILE", help="replay written answers, no API key")
    arguments = parser.parse_args()
    if arguments.resume:
        clause, version = arguments.resume.split("@")
    elif arguments.clause and arguments.version:
        clause, version = arguments.clause, arguments.version
    else:
        parser.error("give a clause and a version, or --resume")
    model: BaseChatModel = (
        ScriptedModel(script=json.loads(Path(arguments.scripted).read_text()))
        if arguments.scripted
        else chat_model()
    )
    asyncio.run(run(model, clause, version, resume=bool(arguments.resume)))


if __name__ == "__main__":
    main()
