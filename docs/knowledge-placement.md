# Where each fact lives, and why

A language model can get a fact from four places: its prompt, a search index, a knowledge graph or
a tool that runs code. Choosing the wrong one is a common cause of wrong answers. This log records
each choice and the reason.

**The rule:** if a wrong answer can be caught by looking at one exact value, the fact belongs in
code or in the graph. If the answer needs reading and judgement, it belongs in text that the model
sees. Nothing that decides whether a result is correct is left to the model.

| Fact | Place | Reason |
|---|---|---|
| Clause 5.3.5.8.3 handles the expiry of T304 | Knowledge graph | One exact link. Search would return clauses that look similar. |
| Which clauses start, stop or handle a timer | Knowledge graph | The question needs *all* of them, and "none" is an important answer. Search always returns something. |
| Which clause a correction changed, and in which version | Knowledge graph | A chain of exact links: finding, clause, correction, version. SHACL checks that no link is missing. |
| The wording of a rule | Search index, then `get_clause` | Long text that changes by version. Search finds the place, and the tool returns the exact words. |
| The nesting of conditions | Parser output, shown as indentation | Losing it changes the meaning of a rule, so it is never summarised. |
| What "gap" and "fork" mean | Prompt | Short, stable and needed in every call. |
| When a finding matches a correction | Prompt | It needs judgement. The result still has to quote the correction, and code checks the quote. |
| Whether a quote is real | Code | A string comparison. A model must not judge its own evidence. |
| Whether a name or clause exists | Code (`specradar.lint`) | A set lookup. No model needed, no cost, no mistakes of judgement. |
| The date a hunting run may see | Start option of the MCP server | The model must not see it or change it. |
| Findings and the reviewer's decisions | LangGraph checkpoint, then the graph | They must survive a stopped run, and later be linked to corrections. |
| Prices, limits and retries | Code | They are policy, not knowledge. |

## Choices that changed after a measurement

- **Clause titles alone were too short for search.** Many clauses are called "General" or
  "Initiation". Adding the titles of the parent clauses to the indexed text helped the plain
  questions. The numbers are in [`evals/results/search.txt`](../evals/results/search.txt).
- **The document's own table of contents was first used to repair headings.** That hid a mistake:
  a heading that loses its Word style also disappears from the contents. The parser now recognises
  such headings by their form, and the contents list is used only as an independent check.
- **The last heading in a change request was trusted as the place of each change.** Authors often
  leave the heading out. The place is now found from the old text itself, and
  `scripts/check_change_requests.py` measures how often that agrees with the real versions.
