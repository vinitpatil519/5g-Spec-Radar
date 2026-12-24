<h1 align="center">SpecRadar</h1>

<p align="center">
  <a href="https://vinitpatil519.github.io/5g-Spec-Radar/"><img src="docs/radar.webp" alt="SpecRadar: a radar beam points at mistakes in the 5G standard"></a>
</p>

<p align="center">
  <b>SpecRadar reads a 5G specification, flags rules that are wrong or unclear,<br>and checks whether 3GPP later fixed them.</b>
</p>

<p align="center">
  <a href="https://vinitpatil519.github.io/5g-Spec-Radar/"><b>Open the live page</b></a> |
  <a href="#try-it"><b>Try it with one command</b></a> |
  <a href="docs/for-everyone.md"><b>Read it without engineering words</b></a>
</p>

<p align="center">
  <a href="https://github.com/vinitpatil519/5g-Spec-Radar/actions/workflows/checks.yml"><img src="https://github.com/vinitpatil519/5g-Spec-Radar/actions/workflows/checks.yml/badge.svg" alt="checks"></a>
  <a href="https://github.com/vinitpatil519/5g-Spec-Radar/actions/workflows/site.yml"><img src="https://github.com/vinitpatil519/5g-Spec-Radar/actions/workflows/site.yml/badge.svg" alt="site"></a>
</p>

It is a LangGraph agent with its own MCP server, a knowledge graph, a search index and an exam made from 3GPP's own corrections. The checks that need no AI run in your browser.

- **Understand it:** [the problem](#the-problem), [the idea](#the-idea), [try it](#try-it), [use it from your own agent](#use-it-from-your-own-agent)
- **Look inside:** [how it works](#how-it-works), [knowledge and search](#knowledge-and-search), [website and delivery](#website-and-delivery), [technologies](#technologies)
- **Judge it:** [the exam](#the-exam), [results](#results), [decisions](#decisions), [limits](#limits)

## The problem

3GPP specifications tell phones and networks how to behave. Some rules give no answer for a case (a **gap**). Others give two (a **fork**): one sentence that can be read in two ways, or two rules that contradict each other. Then two products can both follow the text and still not work together.

<picture>
  <source media="(max-width: 700px)" srcset="docs/boards/problem-tall.svg">
  <img src="docs/boards/problem.svg" alt="Whiteboard with three roads. One answer is clear: the door is closed, so release the bolt. No answer is a gap: the door is already open and the rule does not say what to do. Two answers are a fork: the battery is replaced, and the code is deleted now or only after the owner knows.">
</picture>

The door lock is a made-up example. 3GPP text is copyrighted, so this repository does not contain any.

3GPP repairs such rules with **Change Requests**. Each one says what was wrong, why it matters and which clause it changes. That is an answer key written by experts, and SpecRadar uses it in two ways: as evidence for a finding, and as the exam for the whole system.

## The idea

<picture>
  <source media="(max-width: 700px)" srcset="docs/boards/system-tall.svg">
  <img src="docs/boards/system.svg" alt="Whiteboard of the whole system in four frames. Read: Word files and change requests from 3GPP are parsed into clauses and corrections by version. Hunt: the model proposes gaps and forks with a quote, code checks the quote, the model tries to prove each finding wrong. Look it up: the findings are saved, then later corrections are opened and compared. Ask a person: approve, edit or reject, then a report and the knowledge graph. Below, an MCP server with four tools is locked at one date for the hunt and has no date for the look-up.">
</picture>

The colours mean the same in the diagrams below: blue is plain code, violet is the AI model, green is a person, amber is data, and coral is locked or refused.

The pattern is general: *find something, check it against records, ask a person*. It fits contracts, insurance claims and safety manuals too. Only the rulebook changes.

## Try it

```bash
uvx --from git+https://github.com/vinitpatil519/5g-Spec-Radar specradar demo
```

This needs [uv](https://docs.astral.sh/uv/), but no API key and no account. It runs the whole agent on a small made-up specification of a door lock. The model's answers are written by hand for this example. Everything else is the real program.

![A recorded run of the demo](docs/demo.svg)

| Command | What it does | API key |
|---|---|---|
| `specradar demo` | The whole agent on the made-up example | No |
| `specradar check rules.txt` | Wrong names, dead references and an "else" without its "if" in your text or `.docx` | No |
| `specradar check 19.5.0` | The same for one version of TS 38.331, which it downloads | No |
| `specradar search 19.5.0 T304 expiry` | The clauses about a topic | No |
| `specradar serve` | MCP server for Claude Code and other agents | No |
| `specradar hunt 5.3.7.2 19.4.0` | The agent on a real clause | Yes |

`check` prints `file:line: message` like a compiler and returns 1 if it finds something, so it can stop a build.

For `hunt`, put `ANTHROPIC_API_KEY=...` into a `.env` file or into the environment. Every run prints what it cost.

## How it works

### The parts

Every blue box is one file in [`src/specradar`](src/specradar).

<p align="center"><img src="docs/diagrams/parts.svg" width="460" alt="Files from the 3GPP server go through download.py to spec.py and crs.py, then into clauses, corrections and publication days. The MCP server reads them. The LangGraph agent talks to the MCP server, to Claude Haiku 5.5, to you and to SQLite."></p>

The same data feeds the other parts:

<p align="center"><img src="docs/diagrams/uses.svg" width="700" alt="The same data feeds lint.py and the website, graph.py, and search.py. The agent and plain retrieval both go into evaluate.py, the exam. Approved findings go into the graph."></p>

The MCP server is a separate program. The agent starts it and talks to it over standard input and output. The server gets the place of the data folder and nothing else, so it never sees the API key.

### One run, step by step

The order of the steps is fixed. It is an explicit LangGraph `StateGraph`, not a model that picks its own way.

<p align="center"><img src="docs/diagrams/agent.svg" width="680" alt="The steps: load, hunt, check_quotes, one parallel challenge per finding, check_history, human_review, report. A finding without a real quote is dropped."></p>

- **Side by side:** LangGraph sends every finding to its own copy of `challenge` with `Send`. The copies run at the same time and join again before the history.
- **Pause:** `human_review` calls `interrupt()`. The run can wait for minutes or days.
- **Resume:** every step is saved in SQLite. After a stop or a restart, `specradar hunt --resume 5.3.7.2@19.4.0` goes on after the last finished step.

Three rules are enforced by code, not by a prompt:

1. **No quote, no finding.** Every finding must quote the clause. Code compares the quote with the text word for word and drops the finding if it is not there.
2. **No view of the future.** The program that starts the tools sets an `as_of` date. The model cannot see it or change it. While the agent hunts, every tool refuses later versions and later corrections. The search for a fix starts only after the findings are saved.
3. **No report without a person.** The run stops at the review and waits.

### Who talks to whom

<p align="center"><img src="docs/diagrams/conversation.svg" width="620" alt="Messages of one run between you, the agent, the MCP server and Claude, from the hunt command to the report. The second server without a date starts only after the findings are saved."></p>

### Four ideas, four endings

This is what happens in `specradar demo`.

<picture>
  <source media="(max-width: 700px)" srcset="docs/boards/journey-tall.svg">
  <img src="docs/boards/journey.svg" alt="Whiteboard table with four ideas of the model. An open door without a rule: the quote is real, no other clause answers it, correction 0102 adds the missing else, so it is fixed later. A door that stays open until T900 expires: clause 5.1.3 has the answer, so it is a false alarm. A code that is deleted now or later: no clause and no correction answers it, so it is still open and gets a draft test. A broken bell: there is no bell in the text, so it is dropped.">
</picture>

The label is decided by a few lines of code. What 3GPP did counts most, then what the text says. "No correction" alone never makes a false alarm.

<p align="center"><img src="docs/diagrams/label.svg" width="490" alt="How a finding gets its label: dropped without a real quote, fixed_later if a later correction fixes it, false_alarm if another clause answers it, otherwise still_open. Then a person decides."></p>

Both "does it" questions go to the model, but a "yes" counts only with a real quote from the correction or from the other clause. Code checks that too.

### The leak guard

If the model saw the corrections while it hunts, it could copy the answers. So the hunt is an exam with the answers locked away.

<picture>
  <source media="(max-width: 700px)" srcset="docs/boards/guard-tall.svg">
  <img src="docs/boards/guard.svg" alt="Whiteboard with a time line. The agent works at version 19.4.0. It can see the clause, the clauses it points to and older corrections. A wall marks the date. Behind it, version 19.5.0, later versions and later corrections are locked. The program that starts the tools sets the date, and the model never sees it. A question about 19.5.0 gets the answer not_found. The lock opens after the findings are saved.">
</picture>

Every tool reads the specification through one gate:

<p align="center"><img src="docs/diagrams/gate.svg" width="580" alt="How a tool answers: bad_input for a wrong form, source_unavailable if 3GPP does not reply, not_found if the version does not exist or is later than the date, otherwise the clause."></p>

A locked version gives the same answer as a version that does not exist. "Not allowed" would already tell the model that something is there. Tests prove that a hunting run cannot get a later version or a later correction.

### When something fails

| What fails | What happens |
|---|---|
| The 3GPP server is busy or down | Up to 4 attempts with longer and longer pauses, then `source_unavailable` |
| The clause or version does not exist | `not_found` at once, because asking again would not change it |
| A number has the wrong form | `bad_input`, with an example of the right form |
| The model's answer is cut off or does not fit the form | The step runs again, 3 attempts in total |
| The model refuses | The run stops and says so |
| The model invents a quote | The finding is dropped, and the report counts it |
| The challenge invents a quote | The finding stays, because the rebuttal does not count |
| The reviewer's decision is not valid | The question comes again, with the reason |
| The run is stopped | `--resume` goes on after the last finished step |

An empty list always means that nothing is there, never that something failed.

## Knowledge and search

### From Word files to clauses

<p align="center"><img src="docs/diagrams/parser.svg" width="510" alt="Word files are split into clauses with their nesting. Approved change requests are split into the text before and after, and their place is found from the old text."></p>

- **Nesting is meaning.** `2> send the message` under `1> if the door is closed:` is a different rule without its "if". The parser keeps every level, and the tools show it as indentation.
- **Change requests are Word files with tracked changes.** The parser reads the XML directly to get the text before and after each change.
- **Authors often leave out the heading of the clause they change.** So the parser finds the place from the old text. Changes that it cannot place are kept as printed, and files that it cannot read are listed, not skipped in silence.

### The knowledge graph

Exact links belong in a graph: "which clauses start this timer" needs *all* of them, and "none" is an important answer. A search always returns something.

<p align="center"><img src="docs/diagrams/graph.svg" width="680" alt="Findings are about clauses and fixed by change requests. Change requests affect clauses and are applied in versions. Clauses refer to clauses and messages and start, stop or handle timers."></p>

`python -m specradar.graph` builds it from versions 19.1.0 to 19.5.0. That gives 46,012 facts.

- **SHACL** checks the links. A correction must change at least one clause that exists, and it cannot change the version that already contains it. The leak guard depends on that rule.
- **SPARQL** answers four [saved questions](src/specradar/ontology): which clauses start a timer without saying what happens when it expires, which clauses changed most often, which timers sit in the most corrected clauses, and which findings were fixed in which version.

[`knowledge-placement.md`](docs/knowledge-placement.md) explains for each kind of fact why it lives in the graph, the index, the prompt or the code.

### Search

<p align="center"><img src="docs/diagrams/search.svg" width="480" alt="A question goes to BM25 and to embeddings. Rank fusion joins both lists into the 10 best clauses."></p>

Search works for people on the command line. In the exam it feeds plain retrieval, one of the systems that the agent has to beat. The agent itself follows exact links instead.

## Use it from your own agent

```bash
claude mcp add specradar -- uvx --from git+https://github.com/vinitpatil519/5g-Spec-Radar specradar serve
```

| Tool | Returns |
|---|---|
| `get_clause(clause, version)` | The text, with the nesting of its conditions |
| `diff_versions(clause, old, new)` | Added and removed lines |
| `find_crs(clause, after)` | Corrections that changed the clause |
| `trace_references(clause, version)` | Clauses, timers and messages that it mentions, and where each timer starts, stops and expires |

All tools only read. Errors start with `not_found`, `bad_input` or `source_unavailable`. `find_crs` also says how many corrections it searched.

## The exam

The question is simple: does the agent find problems that 3GPP found later? The rules were fixed before any run.

<p align="center"><img src="docs/diagrams/exam.svg" width="580" alt="Of 46 corrections, 9 are left out and 37 are used. A plain prompt, plain retrieval and the full agent answer three times each. Only then the correction is opened and a judge compares."></p>

- **Fair to the model:** 3GPP approved these corrections after the training data of Claude Haiku 5.5 ends, so the model cannot remember them. One correction was left out because 3GPP had discussed it earlier.
- **Fair to the simple systems:** all of them use the same model and may report the same number of findings. A fourth system, the agent without its challenge step, is read from the same runs.
- **False alarms:** a second set has 37 clauses of similar length that no later version changed.
- **Practice is separate:** prompts may be tuned on 49 older corrections, never on the exam.

## Results

Every number below is written by a command in this repository. Ranges are 95% intervals.

### Without a model

`specradar check --history` runs three simple checks on 37 versions of TS 38.331, published from July 2020 to December 2026.

| | Count | Share |
|---|---|---|
| Flagged places | 143 | |
| Judged to be real mistakes | 137 | 96% (91% to 98%) |
| Of those, removed by 3GPP later | 85 | 62% (54% to 70%) |
| Of those, still in the newest version of their release | 52 | |

Claude, an AI model, made these judgements. It judged 144 places twice, the second time without seeing its first verdicts. The two rounds agree on 136. For the other 8, the Word files and later versions decided, and three places came off the list of real mistakes. One of them was our own error: the parser did not read nesting level 10. Now it does, so 143 places are left.

**No person has confirmed the verdicts yet.** Both rounds are in [`evals/lint_labels.csv`](evals/lint_labels.csv), so anybody can check them.

These checks find slips, not unclear rules. They catch only **1 of 37** real corrections in the final test (3%, range 0% to 14%). That gap is the reason for the agent.

### With the agent

**Not measured yet.** The exam and the prompts are ready, and they were fixed before any run:

- The final test has 37 of the 46 corrections of TS 38.331 that 3GPP approved after the model's training data ends. The other 9 are excluded, each [with a reason](evals/final_test.csv).
- It compares one plain prompt, plain retrieval, the full agent, and the agent without the challenge step. Each runs three times.
- `python -m specradar.evaluate plan final_test` puts an upper limit on the cost: about $10 with Claude Haiku 5.5.

If the plain prompt wins, this page will say so.

### Search

40 questions on version 19.4.0. "Hit" means that a right clause is among the first five.

| Search | Questions with a name (15) | Plain questions (25) | All (40) |
|---|---|---|---|
| BM25 | 1.00 | 0.32 | 0.57 |
| Embeddings | 0.80 | 0.40 | 0.55 |
| Both combined | 1.00 | 0.28 | 0.55 |

With 40 questions there is no clear winner. BM25 is better for exact names, and embeddings may be better for plain questions. Details are in [`evals/results/search.txt`](evals/results/search.txt).

### Data and leak guard

- The cover sheets of 20 random change requests agree with the 3GPP database in every field.
- For the final test, 99.1% of the old text in 108 changes is found in the clause that the change names.
- 0 of 261 corrections are visible to a run on the version that they fix.

## Website and delivery

### Python in your browser

The [live page](https://vinitpatil519.github.io/5g-Spec-Radar/) has no server behind it. It runs the project's own `lint.py`, unchanged, inside the browser. Your text never leaves your computer.

<p align="center"><img src="docs/diagrams/website.svg" width="480" alt="Saved results and the Python checks go through site_data.py and Vite to GitHub Pages. In your browser, a Web Worker runs the checks with Pyodide."></p>

### From push to page

<p align="center"><img src="docs/diagrams/delivery.svg" width="580" alt="A push starts two workflows: Ruff, mypy, pytest and saved scores, and for the page the data, the build, a smoke test in a real browser and the release."></p>

No step needs an API key or 3GPP text. A live run with a real model is started by hand only.

## Technologies

<picture>
  <source media="(max-width: 700px)" srcset="docs/boards/stack-tall.svg">
  <img src="docs/boards/stack.svg" alt="Whiteboard with the technologies in six groups: agent, tools, knowledge, reading, website and quality. The table below lists them.">
</picture>

| Job | Technology | Why this one |
|---|---|---|
| Agent | [LangGraph](https://github.com/langchain-ai/langgraph) 1.3 | Fixed steps, parallel branches, a pause for a person, and runs that continue after a stop |
| Model | Claude Haiku 5.5 through [langchain-anthropic](https://pypi.org/project/langchain-anthropic/) 1.9 | Its training data ends before the corrections of the exam, and it is cheap |
| Answers in a fixed form | [Pydantic](https://github.com/pydantic/pydantic) 2.14 | An answer that does not fit the form is an error, not a surprise later |
| Saved runs | SQLite through langgraph-checkpoint-sqlite 3.2 | One file, no server |
| Tools | [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 1.30 with FastMCP | The same four tools serve this agent, Claude Code and any other MCP client |
| Tools for the agent | langchain-mcp-adapters 0.3 | Turns MCP tools into LangChain tools |
| Downloads | HTTPX 0.29 and Tenacity 9.2 | Retries with growing pauses, only for errors that can pass |
| Word files | python-docx 1.2 and lxml 6.2 | Reach the XML, where the tracked changes are |
| Excel list of change requests | python-calamine 0.11 | Reads a very large sheet in seconds |
| Search by words | rank-bm25 0.2 | Best for exact names such as T304 |
| Search by meaning | Chroma 1.5 with its built-in all-MiniLM-L6-v2 model | Runs on a laptop, without PyTorch and without a graphics card |
| Knowledge graph | RDFLib 7.6, Turtle files, SPARQL | Exact links that can be asked, without a database server |
| Rules for the graph | SHACL through pySHACL 0.40 | Finds missing and impossible links |
| Terminal | Rich 15 | Readable findings and reports |
| Python quality | uv, Ruff 0.17, mypy 2.5 in strict mode, pytest 9.2 | Locked versions, typed code, tests without a key |
| Website | TypeScript 7.1 and Vite 8.4 | Typed code, small files |
| 3D antenna | three.js 0.188 | Draws the scene in the browser |
| Movement | GSAP 3.15 with ScrollTrigger, and Lenis 1.3 | Scenes that follow the scroll position |
| Python in the browser | Pyodide 314.0 in a Web Worker | The page and the command line share one engine |
| Delivery | GitHub Actions and GitHub Pages | Free, and every number is rebuilt from the saved results |

## Decisions

| Decision | Instead of | Reason |
|---|---|---|
| A fixed graph of steps | An agent that plans its own steps | Corrections may open only after the findings are saved. Each step can be tested alone. |
| Code checks every quote | A second prompt that judges | A model should not judge its own evidence. |
| The date is a start option of the server | A sentence in the prompt | A model can ignore a sentence. It cannot change an option that it never sees. |
| A small model | The strongest model | Newer models may have read the corrections of the exam during training. |
| Turtle files | A graph database server | The graph fits in memory, and there is nothing to install. |
| A made-up specification for tests | Real 3GPP text | The text is copyrighted, and the tests need no download. |
| Python in the browser | A server for the page | Free, private, and the same code as on the command line. |
| Simple checks first | Only a model | What code can prove needs no model, costs nothing and leaves no doubt. |

## Where things are

| Part | File |
|---|---|
| Agent as an explicit LangGraph `StateGraph` | [`agent.py`](src/specradar/agent.py), [`prompts.py`](src/specradar/prompts.py) |
| MCP server and leak guard | [`server.py`](src/specradar/server.py) |
| Parser for specifications and for tracked changes | [`spec.py`](src/specradar/spec.py), [`crs.py`](src/specradar/crs.py) |
| Downloads and the retry rule | [`download.py`](src/specradar/download.py) |
| Search and its comparison | [`search.py`](src/specradar/search.py) |
| Knowledge graph, SPARQL questions and SHACL rules | [`graph.py`](src/specradar/graph.py), [`ontology/`](src/specradar/ontology) |
| Checks without a model | [`lint.py`](src/specradar/lint.py) |
| Evaluation with ranges and paired tests | [`evaluate.py`](src/specradar/evaluate.py), [`evals/`](evals) |
| Which fact lives in the graph, the index or the prompt | [`knowledge-placement.md`](docs/knowledge-placement.md) |
| Website | [`site/`](site) |
| Pictures on this page | [`draw_boards.py`](scripts/draw_boards.py), and Mermaid sources in [`diagrams/`](docs/diagrams) |

## Limits

- The checks without a model were developed on these same 37 versions. Expect more false alarms on other specifications.
- One specification so far: TS 38.331, the radio protocol between phone and network. `check` also accepts others.
- A clause without a correction can still be unclear. "No correction" does not prove a false alarm.
- Findings about a current version are possible problems, not confirmed ones.
- 3GPP text is copyrighted and is not in this repository. The program downloads it from 3GPP when you need it.

## Related work

This is not a new idea. [CR-Eval](https://arxiv.org/abs/2507.04214) uses change requests as an answer key for security problems. [SpecLens](https://arxiv.org/abs/2609.38752) finds gaps and forks in network-side protocols. [SpecGuard](https://arxiv.org/abs/2611.39386) and [DeepSpecs](https://aclanthology.org/2026.findings-acl.1343/) answer questions about specifications and their changes. A [student project](https://github.com/samuellee77/3gpp-cr-weakness-detection) looks for weaknesses that change requests introduce. SpecRadar starts from the text of the phone-to-network protocol, uses corrections from after the model's training data ends, and puts a person at the end.

## Work on the code

```bash
uv sync
uv run pytest                                        # tests with made-up clauses, no key needed
uv run ruff check . && uv run mypy
uv run python -m specradar.evaluate score --check    # scores of the saved results
uv run python scripts/site_data.py && cd site && npm ci && npm run dev
uv run scripts/draw_boards.py                        # draws the whiteboards of this page
scripts/draw_diagrams.sh                             # draws docs/diagrams/*.mmd, needs Node, Chrome and Poppler
```

## Licence

[MIT](LICENSE) for everything in this repository. 3GPP specifications belong to 3GPP. The website also hands out parts made by others, such as Pyodide, three.js, GSAP and the fonts. Each keeps [its own licence](https://vinitpatil519.github.io/5g-Spec-Radar/licenses.txt).

SpecRadar is a personal project and is not connected to 3GPP.
