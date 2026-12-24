# SpecRadar

[![SpecRadar: a radar beam points at mistakes in the 5G standard](docs/radar.webp)](https://vinitpatil519.github.io/5g-Spec-Radar/)

**SpecRadar reads a 5G specification, flags rules that are wrong or unclear, and checks whether 3GPP later fixed them.**

[Open the live page](https://vinitpatil519.github.io/5g-Spec-Radar/) and point at a mistake, or paste your own text. The engine runs in your browser.
Not an engineer? Read [the one-page explanation](docs/for-everyone.md).

[![checks](https://github.com/vinitpatil519/5g-Spec-Radar/actions/workflows/checks.yml/badge.svg)](https://github.com/vinitpatil519/5g-Spec-Radar/actions/workflows/checks.yml)
[![site](https://github.com/vinitpatil519/5g-Spec-Radar/actions/workflows/site.yml/badge.svg)](https://github.com/vinitpatil519/5g-Spec-Radar/actions/workflows/site.yml)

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

## The problem

3GPP specifications tell phones and networks how to behave. Some rules give no answer for a case (a **gap**). Others give two (a **fork**): one sentence that can be read in two ways, or two rules that contradict each other. Then two products can both follow the text and still not work together.

3GPP repairs such rules with **Change Requests**. Each one says what was wrong, why it matters and which clause it changes. That is an answer key written by experts, and SpecRadar uses it in two ways: as evidence for a finding, and as the test for the whole system.

## How it works

```mermaid
flowchart TB
  subgraph data [Data]
    direction LR
    W[3GPP Word files] --> P[Parser that keeps<br/>the nesting of conditions]
    P --> S[(Search index<br/>BM25 + Chroma)]
    P --> G[(Knowledge graph<br/>RDF, SPARQL, SHACL)]
  end
  subgraph tools [MCP server with an as_of date]
    direction LR
    T1[get_clause] ~~~ T2[diff_versions] ~~~ T3[find_crs] ~~~ T4[trace_references]
  end
  data --> tools
  tools <--> A
  subgraph A [LangGraph agent]
    direction LR
    L[load] --> H[hunt]
    H --> Q[check quotes]
    Q --> C[challenge]
    C --> Y[check history]
    Y --> R[human review]
    R --> O[report]
  end
```

Three rules are enforced by code, not by a prompt:

1. **No quote, no finding.** Every finding must quote the clause. Code compares the quote with the text word for word and drops the finding if it is not there.
2. **No view of the future.** The program that starts the tools sets an `as_of` date. The model cannot see it or change it. While the agent hunts, every tool refuses later versions and later corrections. The search for a fix starts only after the findings are saved.
3. **No report without a person.** The run stops at the review and waits. It is saved at every step, so a stopped run continues later, even after a restart.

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

**Not measured yet.** The test and the prompts are ready, and they were fixed before any run:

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

## Use it from your own agent

```bash
claude mcp add specradar -- uvx --from git+https://github.com/vinitpatil519/5g-Spec-Radar specradar serve
```

| Tool | Returns |
|---|---|
| `get_clause(clause, version)` | The text, with the nesting of its conditions |
| `diff_versions(clause, old, new)` | Added and removed lines |
| `find_crs(clause, after)` | Corrections that changed the clause |
| `trace_references(clause, version)` | Clauses, timers and messages that it mentions |

Errors start with `not_found`, `bad_input` or `source_unavailable`. An empty list always means that nothing is there, never that something failed. Only downloads are tried again.

## Where things are

| Part | File |
|---|---|
| Agent as an explicit LangGraph `StateGraph` | [`agent.py`](src/specradar/agent.py), [`prompts.py`](src/specradar/prompts.py) |
| MCP server and leak guard | [`server.py`](src/specradar/server.py) |
| Parser for specifications and for tracked changes | [`spec.py`](src/specradar/spec.py), [`crs.py`](src/specradar/crs.py) |
| Search and its comparison | [`search.py`](src/specradar/search.py) |
| Knowledge graph, SPARQL questions and SHACL rules | [`graph.py`](src/specradar/graph.py), [`ontology/`](src/specradar/ontology) |
| Checks without a model | [`lint.py`](src/specradar/lint.py) |
| Evaluation with ranges and paired tests | [`evaluate.py`](src/specradar/evaluate.py), [`evals/`](evals) |
| Which fact lives in the graph, the index or the prompt | [`knowledge-placement.md`](docs/knowledge-placement.md) |
| Website | [`site/`](site) |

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
```

## Licence

[MIT](LICENSE) for everything in this repository. 3GPP specifications belong to 3GPP. The website also hands out parts made by others, such as Pyodide, three.js, GSAP and the fonts. Each keeps [its own licence](https://vinitpatil519.github.io/5g-Spec-Radar/licenses.txt).

SpecRadar is a personal project and is not connected to 3GPP.
