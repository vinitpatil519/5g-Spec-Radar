// The recorded run of the agent. The visitor scrolls through its steps and then is the reviewer.
import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

import run from "./data/run.json";
import { calm } from "./facts";

type Finding = (typeof run.findings)[number];
type Step = "read" | "quote" | "drop" | "challenge" | "history" | "review";

const ORDER: Step[] = ["read", "quote", "drop", "challenge", "history", "review"];
const page = document.getElementById("page")!;
const card = document.getElementById("card")!;
const decisions = new Map<string, "approved" | "rejected">();
let step: Step | "" = "";

const make = (tag: string, name = "", text = "") => {
  const element = document.createElement(tag);
  if (name) element.className = name;
  if (text) element.textContent = text;
  return element;
};

/** The clause as in the specification: the deeper a condition, the further to the right. */
function drawPage(): void {
  page.append(make("h4", "", run.clause));
  for (const line of run.text.split("\n").filter((l) => l.trim() && !/^Subclauses/.test(l))) {
    const row = make("p", "rule");
    row.style.setProperty("--depth", String((line.length - line.trimStart().length) / 2));
    const clean = line.trim();
    const finding = run.findings.find((f) => clean.includes(f.quote));
    if (finding) {
      const at = clean.indexOf(finding.quote);
      const mark = make("mark", "", finding.quote);
      mark.dataset.id = finding.id;
      row.append(clean.slice(0, at), mark, clean.slice(at + finding.quote.length));
    } else row.textContent = clean;
    page.append(row);
  }
  for (const invented of run.dropped) {
    page.append(make("p", "invented", invented.quote));
  }
}

const mark = (finding: Finding) => page.querySelector<HTMLElement>(`mark[data-id="${finding.id}"]`);

function put(...content: Node[]): void {
  card.replaceChildren(...content);
  if (!calm) gsap.from(card.children, { y: 14, autoAlpha: 0, duration: 0.4, stagger: 0.05, ease: "power2.out" });
}

function describe(title: string, text: string, detail = ""): void {
  const parts = [make("h4", "", title), make("p", "", text)];
  if (detail) parts.push(make("p", "detail", detail));
  put(...parts);
}

/** The invented quote finds no place in the clause and falls off the page. */
function slip(now: Step): void {
  const paper = page.querySelector(".invented");
  const quick = calm ? 0 : 1;
  gsap.killTweensOf(paper);
  if (now === "quote") gsap.fromTo(paper, { y: -40, rotation: -4, autoAlpha: 0 }, { y: 0, rotation: 2.5, autoAlpha: 1, duration: 0.45 * quick, ease: "back.out(2)" });
  else if (now === "drop") {
    gsap.set(paper, { y: 0, rotation: 2.5, autoAlpha: 1 });
    gsap.to(paper, { y: innerHeight * 0.75, rotation: 38, autoAlpha: 0, duration: 1.3 * quick, delay: 0.5 * quick, ease: "power2.in" });
  } else gsap.to(paper, { autoAlpha: 0, duration: 0.2 * quick });
}

function show(next: Step): void {
  if (next === step) return;
  step = next;
  const now = ORDER.indexOf(next);
  slip(next);
  const settled = run.findings.find((f) => f.challenge?.answered);
  const fixed = run.findings.find((f) => f.fixed_by);
  for (const finding of run.findings) {
    const element = mark(finding);
    element?.classList.toggle("on", now >= 1);
    element?.classList.toggle("settled", now >= 3 && finding === settled);
    element?.classList.toggle("fixed", now >= 4 && finding === fixed);
    element?.classList.remove("current");
  }
  if (next === "read") describe("Clause 5.1.2, version 19.4.0", "The agent also gets every clause that this one refers to.");
  if (next === "quote") {
    const all = [...run.findings, ...run.dropped];
    const items = make("ul");
    items.append(...all.map((f) => make("li", "", f.problem)));
    put(make("h4", "", `${all.length} possible problems`), items);
  }
  if (next === "drop") describe("1 quote does not exist", "Plain code compares each quote with the clause, word for word. A model never judges its own evidence.");
  if (next === "challenge" && settled) describe(`Clause ${settled.challenge!.clause} already answers it`, settled.challenge!.explanation, "A rebuttal needs a real quote too.");
  if (next === "history" && fixed) describe(`Fixed by correction ${fixed.fixed_by!.correction}`, fixed.fixed_by!.explanation, `Published in version ${fixed.fixed_by!.applied_in}. During the hunt this was hidden.`);
  if (next === "review") review();
}

const LABELS: Record<string, string> = { fixed_later: "fixed later", still_open: "still open", false_alarm: "false alarm" };

function review(): void {
  const finding = run.findings.find((f) => !decisions.has(f.id));
  for (const other of run.findings) mark(other)?.classList.toggle("current", other === finding);
  if (!finding) return report();
  const line = mark(finding)!.closest<HTMLElement>(".rule")!;
  page.scrollTo({ top: line.offsetTop - page.clientHeight / 3, behavior: calm ? "auto" : "smooth" });
  const actions = make("div", "actions");
  const decide = (name: string, decision: "approved" | "rejected", style: string) => {
    const button = make("button", `button ${style}`, name) as HTMLButtonElement;
    button.type = "button";
    button.onclick = () => {
      decisions.set(finding.id, decision);
      review();
      card.querySelector<HTMLElement>("button")?.focus({ preventScroll: true });
    };
    return button;
  };
  actions.append(decide("Approve", "approved", ""), decide("Reject", "rejected", "quiet"));
  const ways = make("ul");
  finding.behaviours.forEach((behaviour) => ways.append(make("li", "", behaviour)));
  put(
    make("p", `tag ${finding.label}`, `Finding ${decisions.size + 1} of ${run.findings.length}, ${LABELS[finding.label]}`),
    make("h4", "", finding.situation),
    make("p", "", "Both of these follow the text:"),
    ways,
    actions,
  );
}

function report(): void {
  const approved = run.findings.filter((f) => decisions.get(f.id) === "approved");
  const open = approved.filter((f) => f.label === "still_open").length;
  const again = make("button", "button quiet", "Review again") as HTMLButtonElement;
  again.type = "button";
  again.onclick = () => {
    decisions.clear();
    review();
  };
  const items = make("ul");
  for (const f of run.findings) items.append(make("li", decisions.get(f.id), `${f.problem} (${decisions.get(f.id)})`));
  put(
    make("h4", "", `Report ready: ${approved.length} approved`),
    items,
    make("p", "detail", open ? "The open one gets a draft test: bring two products into this situation and compare what they do." : "A stopped review can continue later, even after a restart."),
    again,
  );
}

export function startAgent(): void {
  drawPage();
  const items = [...document.querySelectorAll<HTMLElement>("#steps > li")];
  const now = document.getElementById("now")!; // on narrow screens the text of the step stands on the desk too
  items.forEach((item, i) => {
    const activate = () => {
      items.forEach((other) => other.classList.toggle("on", other === item));
      now.replaceChildren(...[...item.children].map((child) => child.cloneNode(true)));
      show(item.dataset.step as Step);
    };
    ScrollTrigger.create({ trigger: item, start: "top 58%", end: "bottom 58%", onEnter: activate, onEnterBack: activate });
    if (i === 0) activate();
  });
}
