import data from "./data/facts.json";

export interface Mistake {
  name: string;
  kind: string;
  clause: string;
  why: string;
  fix: string; // the name that was probably meant
  seen: string;
  seenIn: string;
  fixed: string; // empty while the mistake is still in the newest version
  fixedIn: string;
}

export const facts = data;
export const mistakes: Mistake[] = data.mistakes;
export const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

export function status(mistake: Mistake): string {
  return `Clause ${mistake.clause}, ${mistake.fixed ? `fixed in ${mistake.fixedIn}` : "still in the rulebook"}`;
}

export function reason(mistake: Mistake): string {
  if (mistake.fix) return `Did you mean ${mistake.fix}?`;
  const [first = "", detail = ""] = mistake.why.split(/: (.*)/);
  const text = detail || first;
  return `${text[0]!.toUpperCase()}${text.slice(1)}.`;
}
