# SpecRadar in one page

*For readers who are not engineers.*

## A rulebook with thousands of rules

Your phone works with networks all over the world because all companies follow the same rulebook. An organisation called 3GPP writes it. The part about the radio link between phone and network is one very long document, and it gets a new version every few months.

## What can go wrong

Look at this made-up rule for a door lock:

> When the owner sends an unlock request: if the door is closed, release the bolt and answer "done".

What happens if the door is already open? The rule does not say. One company builds a lock that stays silent. Another builds a lock that answers "done". Both follow the rule, but an app that waits for an answer works with only one of them.

In a phone network, the same kind of hole can mean a dropped call. If somebody finds it while reading, it costs an email. If somebody finds it after the phones are sold, it costs much more.

## What SpecRadar does

1. **It reads one rule** and all the rules that it points to.
2. **It writes down what worries it.** It must quote the exact words. If a quote is not in the text, the program throws the worry away.
3. **It tries to prove itself wrong.** Maybe another page already has the answer.
4. **It looks into the future.** 3GPP publishes corrections. If a later correction fixes the same hole, the worry was right.
5. **It asks a person.** Nobody reads a finding in the report before a person has approved it.

Step 4 has a catch. If the AI saw the corrections too early, it could simply copy the answers. So the program hides everything that was published later until the worries are saved. It is an exam with the answer book locked away.

## What we know so far

- Simple checks without AI found 137 mistakes in six years of the document, mostly misspelled names. 3GPP has removed 85 of them. An AI model judged twice which places are real mistakes, and no person has confirmed that yet.
- These simple checks find almost none of the unclear rules: 1 of 37. For those you have to understand the text, and that is the job of the AI agent.
- How well the agent does that is **not measured yet**. The exam is ready: 37 corrections that 3GPP approved after the AI model finished learning, so it cannot know them.

## The same pattern elsewhere

*Find something, check it against records, ask a person.* This works for contracts, insurance claims, safety manuals and invoices too. Only the rulebook changes.

[Try it in your browser](https://vinitpatil519.github.io/5g-Spec-Radar/)
