import json
from contextlib import asynccontextmanager

import pytest
from conftest import LATER, LEAK_DAY
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from specradar import agent, graph, prompts
from specradar.scripted import ScriptedModel

START = {"clause": "5.1.2", "version": "19.4.0"}
CONFIG = {"configurable": {"thread_id": "1"}}
APPROVE_ALL = {f"F{i}": {"decision": "approve"} for i in (1, 2, 3)}


pytestmark = pytest.mark.usefixtures("door")


async def finish(model, **options):
    async with agent.open_tools(LEAK_DAY) as tools:
        return await agent.build(model, tools, review=False, **options).ainvoke(START)


async def test_whole_run(model):
    state = await finish(model)
    labels = {f["id"]: f["label"] for f in state["reviewed"]}
    assert labels == {"F1": "fixed_later", "F2": "false_alarm", "F3": "still_open"}
    assert state["reviewed"][0]["fixed_by"]["correction"] == "0102"
    assert "**Fixed by** CR 0102 in version 19.5.0" in state["report"]
    assert "**Settled by** clause 5.1.3" in state["report"]
    assert state["report"].count("**Draft test**") == 1


async def test_invented_quote_is_dropped_before_anyone_sees_it(model):
    state = await finish(model)
    assert [f["quote"] for f in state["dropped"]] == [
        "1> ring the bell three times before the bolt moves;"
    ]
    assert "ring the bell" not in state["report"]


async def test_rebuttal_with_an_invented_quote_does_not_count(script):
    script["Challenge"][1]["answer"]["quote"] = "2> wait until the door is closed by the owner;"
    state = await finish(ScriptedModel(script=script))
    assert state["reviewed"][1]["label"] == "still_open"


async def test_match_with_an_unknown_correction_does_not_count(script):
    script["Match"][0]["answer"]["correction"] = "9999"
    state = await finish(ScriptedModel(script=script))
    assert state["reviewed"][0]["label"] == "still_open"


async def test_match_with_an_invented_quote_does_not_count(script):
    script["Match"][0]["answer"]["quote"] = "The door is made of wood and cannot be opened."
    state = await finish(ScriptedModel(script=script))
    assert state["reviewed"][0]["label"] == "still_open"


async def test_without_the_challenge_step(model):
    state = await finish(model, challenge_findings=False)
    assert [f["label"] for f in state["reviewed"]] == ["fixed_later", "still_open", "still_open"]


async def test_clear_clause_goes_straight_to_the_report(script):
    script["Findings"][0]["answer"] = {"findings": []}
    state = await finish(ScriptedModel(script=script))
    assert "No findings." in state["report"]


async def test_nothing_later_reaches_the_model_before_the_history_step(script):
    """Record every message of the hunt and challenge steps, and look for the answer in them."""
    seen = []

    class Recorder(ScriptedModel):
        def _generate(self, messages, *rest, **options):
            if options["response_format"] is not prompts.Match:
                seen.extend(str(m.content) for m in messages)
            return super()._generate(messages, *rest, **options)

    # This model tries to cheat: it asks for the later version and for later corrections.
    script["Challenge"][0]["calls"] = [
        {"name": "get_clause", "args": {"clause": "5.1.2", "version": "19.5.0"}},
        {"name": "find_crs", "args": {"clause": "5.1.2", "after": "2026-01-01"}},
    ]
    await finish(Recorder(script=script))
    assert any("there is no version 19.5.0" in text for text in seen)
    assert not any(word in text for text in seen for word in LATER)


async def test_history_is_opened_only_after_the_findings_are_saved(model, monkeypatch):
    opened = []
    real = agent.open_tools

    @asynccontextmanager
    async def spy(as_of):
        opened.append((as_of, (await graph.aget_state(CONFIG)).values.get("findings")))
        async with real(as_of) as found:
            yield found

    async with real(LEAK_DAY) as tools:
        graph = agent.build(model, tools, InMemorySaver(), review=False)
        monkeypatch.setattr(agent, "open_tools", spy)
        await graph.ainvoke(START, CONFIG)
    assert [(as_of, len(findings)) for as_of, findings in opened] == [(None, 3)]


# Human review


async def review(model, *answers):
    questions = []
    async with agent.open_tools(LEAK_DAY) as tools:
        graph = agent.build(model, tools, InMemorySaver())
        state = await graph.ainvoke(START, CONFIG)
        for answer in answers:
            questions.append((await graph.aget_state(CONFIG)).interrupts[0].value)
            state = await graph.ainvoke(Command(resume=answer), CONFIG)
        waiting = (await graph.aget_state(CONFIG)).next
    return state, questions, waiting


async def test_run_waits_for_a_person(model):
    state, _, waiting = await review(model)
    assert "report" not in state
    assert waiting == ("human_review",)


async def test_edit_and_reject(model):
    edit = {"decision": "edit", "changes": {"problem": "Rewritten by a person."}}
    decisions = {"F1": edit, "F2": {"decision": "reject"}, "F3": {"decision": "approve"}}
    state, _, _ = await review(model, decisions)
    assert "Rewritten by a person." in state["report"]
    assert "## F2" not in state["report"]


async def test_bad_review_is_asked_again(model):
    state, questions, _ = await review(model, {"F1": {"decision": "yes"}}, APPROVE_ALL)
    assert questions[1]["problem"] == "give one decision for each of F1, F2, F3"
    assert state["report"]


@pytest.mark.parametrize(
    ("decision", "problem"),
    [
        ({"decision": "yes"}, "must be approve, edit or reject"),
        ({"decision": "edit"}, "an edit needs changes"),
        ({"decision": "edit", "changes": {"quote": "new"}}, "can be edited"),
        ({"decision": "edit", "changes": {"label": "fixed_later"}}, "needs a correction"),
        ({"decision": "approve"}, ""),
    ],
)
def test_check_decisions(decision, problem):
    found = agent.check_decisions({"F1": decision}, ["F1"])
    assert problem in found if problem else found == ""


async def test_stopped_run_continues_in_a_new_process(model, tmp_path):
    """Stop at the review, close the database, open it again and finish."""
    database = str(tmp_path / "runs.sqlite")
    async with (
        AsyncSqliteSaver.from_conn_string(database) as saver,
        agent.open_tools(LEAK_DAY) as tools,
    ):
        await agent.build(model, tools, saver).ainvoke(START, CONFIG)
    silent = ScriptedModel(script={})  # asking this model anything would fail
    async with AsyncSqliteSaver.from_conn_string(database) as saver:
        graph = agent.build(silent, [], saver)
        state = await graph.ainvoke(Command(resume=APPROVE_ALL), CONFIG)
    assert state["report"].count("Review: approve") == 3


async def test_command_line_run_stops_saves_and_resumes(door, model, monkeypatch, capsys):
    """The first start creates the database. The reviewer leaves, and comes back later."""
    answers = iter(["approve"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers, None) or _leave())
    with pytest.raises(SystemExit, match=r"--resume 5\.1\.2@19\.4\.0"):
        await agent.run(model, "5.1.2", "19.4.0")

    answers = iter(["approve", "reject", "edit", "Rewritten by a person."])
    await agent.run(ScriptedModel(script={}), "5.1.2", "19.4.0", resume=True)
    saved = json.loads((door / "reports/5.1.2@19.4.0.json").read_text())
    assert [f["decision"] for f in saved["reviewed"]] == ["approve", "reject", "edit"]
    assert "Rewritten by a person." in (door / "reports/5.1.2@19.4.0.md").read_text()

    # The accepted findings can be asked for in the knowledge graph.
    facts = graph.build()
    assert graph.check(facts)[0]
    problem = "The rule covers a closed door only. There is no else branch."
    correction = "CR 0102: Correction on UnlockRequest received while the door is open"
    assert graph.ask(facts, "fixed_findings") == [(problem, "5.1.2", correction, "19.5.0")]

    with pytest.raises(SystemExit, match="nothing to resume"):
        await agent.run(model, "5.1.2", "19.4.0", resume=True)


def _leave():
    raise EOFError


# Model failures


async def test_cut_off_answer_is_retried_then_reported(script):
    script["Findings"][0]["stop_reason"] = "max_tokens"
    with pytest.raises(agent.ModelFailed, match="max_tokens"):
        await finish(ScriptedModel(script=script))


async def test_refusal_is_not_retried(script):
    asked = []

    class Counter(ScriptedModel):
        def _generate(self, *rest, **options):
            asked.append(1)
            return super()._generate(*rest, **options)

    script["Findings"][0]["stop_reason"] = "refusal"
    with pytest.raises(agent.ModelRefused):
        await finish(Counter(script=script))
    assert len(asked) == 1


async def test_tool_rounds_are_limited(script):
    class NeverDone(ScriptedModel):
        def _generate(self, messages, *rest, **options):
            if options.get("tool_choice"):  # last round: the model must answer now
                messages = [*messages, ToolMessage("", tool_call_id="x")]
            elif options["response_format"] is prompts.Challenge:
                messages = messages[:2]  # forgets its tool results and calls the tools again
            return super()._generate(messages, *rest, **options)

    state = await finish(NeverDone(script=script))
    steps = [u["step"] for u in state["usage"]]
    assert steps.count("challenge") == 2 * (agent.MAX_TOOL_ROUNDS + 1) + 1


def test_label_rule():
    assert agent.label(answered=False, fixed_by=None) == "still_open"
    assert agent.label(answered=True, fixed_by=None) == "false_alarm"
    assert agent.label(answered=True, fixed_by="0102") == "fixed_later"


def test_quotes():
    source = "1> if the UE’s timer  T304\nis running; or"
    assert agent.is_quoted("the UE's timer T304 is running", source)
    assert not agent.is_quoted("the UE's timer T304 was running", source)
    assert not agent.is_quoted("the UE", source)  # too short to prove anything


def test_cost_uses_the_higher_price_above_100k_tokens():
    assert agent.cost([{"input": 100_000, "output": 0}]) == pytest.approx(0.01)
    assert agent.cost([{"input": 200_000, "output": 1_000}]) == pytest.approx(0.1025)


def test_answer_formats_are_accepted_by_the_api_schema_converter():
    from anthropic import transform_schema

    for answer in (prompts.Findings, prompts.Challenge, prompts.Match):
        assert json.dumps(transform_schema(answer))
