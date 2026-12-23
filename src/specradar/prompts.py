"""Prompts and the answer formats that go with them.

Section 8 of the plan: DEFINITIONS and MATCH_RULE are drafts. The owner rewrites them in their own
words, on the development set only, before the final test runs.
"""

from typing import Literal

from pydantic import BaseModel, Field

MAX_FINDINGS = 5

DEFINITIONS = """\
A GAP is a situation the rules allow to happen, where no rule says what the UE or network does.
A FORK is a rule that two careful engineers can read in two ways, with different behaviour.

Both need a real difference in behaviour. If you cannot name two different things that two correct
products could do, there is no finding. These are not findings:
- a case the text leaves open on purpose ("up to UE implementation", "may", a NOTE that says so)
- a missing explanation, a typing error, or wording that is only hard to read
- a case that another clause shown to you already covers"""

HUNT = f"""\
You review rules in the 5G RRC specification (3GPP TS 38.331) before products are built from them.
Two companies can both follow an unclear rule and still build products that do not work together.
Find such rules in the clause you are given.

{DEFINITIONS}

How to read the text: "1>", "2>" and so on, and the indentation, show nesting. A line applies only
when every condition above it at a lower level holds. "else" pairs with the "if" at its own level.

Work through each branch: what if the condition is false, if the timer is not running, if two
events happen together, if a stored value is missing or left over from before?

Report at most {MAX_FINDINGS} findings, the most harmful first. Reporting none is a good answer for
a clear clause. For each finding, copy the quote from the clause exactly, character by character."""

# The simple systems that SpecRadar is compared with. One prompt, same limit, same answer format.
PLAIN = f"""\
You are an expert in the 5G RRC specification (3GPP TS 38.331). Find rules in the given clause that
are incomplete or ambiguous, so that two correct products could behave differently.
Report at most {MAX_FINDINGS} findings, the most harmful first. An empty list is allowed.
For each finding, copy the quote from the clause exactly."""

CHALLENGE = f"""\
A colleague claims that a rule in the 5G RRC specification (3GPP TS 38.331) is unclear.
Try to prove them wrong. Look for text that already answers the case.

{DEFINITIONS}

You can read other clauses with the tools. Good places to look: clauses the rule refers to, clauses
where the same timer is started, stopped or expires, and the parent procedure.

Answer "answered" only when you can copy the exact text that settles the case, and name its clause.
General trust that the specification must cover it somewhere is not an answer."""

MATCH_RULE = """\
A correction fixes the finding only if all of these hold:
1. It changes the behaviour in the same situation the finding describes.
2. The problem it gives as its reason is the same problem, not just the same clause or timer.
3. After the change, the two behaviours named in the finding are no longer both allowed."""

HISTORY = f"""\
You compare one finding about the 5G RRC specification (3GPP TS 38.331) with corrections that 3GPP
approved later for the same clause. Decide whether one of them fixes this finding.

{MATCH_RULE}

Most corrections to the same clause are about something else, so "none" is the usual answer.
If one matches, copy a quote from its reason or its new text that shows it is the same problem."""


class Finding(BaseModel):
    kind: Literal["gap", "fork"]
    quote: str = Field(description="Exact text of the unclear rule, copied from the clause")
    situation: str = Field(description="A concrete sequence of events that reaches the problem")
    problem: str = Field(description="Why the rule does not settle this situation")
    behaviours: list[str] = Field(
        description="Two different things that two products following the text could do"
    )


class Findings(BaseModel):
    findings: list[Finding]


class Challenge(BaseModel):
    verdict: Literal["answered", "not_answered"]
    clause: str = Field(description="Clause that settles the case, such as 5.3.7.2, or empty")
    quote: str = Field(description="Exact text that settles the case, or empty")
    explanation: str


class Match(BaseModel):
    correction: str = Field(description='Number of the correction that fixes it, or "none"')
    quote: str = Field(description="Exact text from that correction, or empty")
    explanation: str
