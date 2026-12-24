# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools[woff]==4.63.0"]
# ///
"""Draw the whiteboards of the README: one wide and one tall picture each, for screens and phones.

Usage: uv run scripts/draw_boards.py     # writes docs/boards/*.svg

GitHub blocks fonts inside pictures, so every letter becomes an outline.
"""

import hashlib
import io
import itertools
import math
import random
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from xml.sax.saxutils import escape

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

OUT = Path("docs/boards")
FONT = "https://cdn.jsdelivr.net/npm/@fontsource-variable/shantell-sans@5.3.1/files/shantell-sans-latin-full-normal.woff2"
FONT_HASH = "3c8f5f8843fad1b93117872386ac9393832bb4700ca8df25e60de17517234864"

# The colours of the website. On every board and in every diagram they mean the same.
CODE, MODEL, PERSON, DATA, STOP = "#cdd7ff", "#dcc8ff", "#8ff0d0", "#ffd894", "#ffb8ac"
INK, SOFT, BLUE, GREEN, RED = "#0b1238", "#4b5688", "#3451ee", "#0b7a55", "#d63a24"
PAPER, WHITE, DOTS, ROAD = "#f1f4fd", "#ffffff", "#c3cdf5", "#e3e9ff"
Point = tuple[float, float]


def load_font() -> dict[bool, TTFont]:
    data = urllib.request.urlopen(FONT, timeout=30).read()
    if hashlib.sha256(data).hexdigest() != FONT_HASH:
        raise SystemExit("The font is not the expected file.")
    look = {"INFM": 30, "BNCE": 0, "SPAC": 0}
    return {
        bold: instantiateVariableFont(TTFont(io.BytesIO(data)), {"wght": weight, **look})
        for bold, weight in ((False, 480), (True, 800))
    }


class Board:
    fonts: dict[bool, TTFont]

    def __init__(self, name: str, tall: bool, height: int, title: str, about: str) -> None:
        self.name, self.about = f"{name}-tall" if tall else name, about
        self.width, self.height = 800 if tall else 1600, height
        self.parts: list[str] = []
        self.letters: dict[str, str] = {}
        self.random = random.Random(self.name)  # the same board every time
        self.text(48, 82, title, 46, self.width - 96, bold=True)

    # Text

    def length(self, words: str, size: float, bold: bool = False) -> float:
        font = self.fonts[bold]
        names = font.getBestCmap()
        return sum(font["hmtx"][names[ord(c)]][0] for c in words) * size / 1000

    def wrap(self, words: str, size: float, width: float) -> list[tuple[str, bool]]:
        """Lines that fit. A line of the source that starts with "# " is bold."""
        lines = []
        for part in words.split("\n"):
            bold, line = part.startswith("# "), ""
            for word in part.removeprefix("# ").split():
                if line and self.length(f"{line} {word}", size, bold) > width:
                    lines.append((line, bold))
                    line = word
                else:
                    line = f"{line} {word}".strip()
            lines.append((line, bold))
        return lines if words else []

    def print(self, x: float, y: float, line: str, size: float, bold: bool, color: str) -> None:
        assert x + self.length(line, size, bold) < self.width - 16, f"{self.name}: too long: {line}"
        font, names = self.fonts[bold], self.fonts[bold].getBestCmap()
        at, used = 0, []
        for char in line:
            key, glyph = f"{'b' if bold else 'a'}{ord(char)}", names[ord(char)]
            if key not in self.letters:
                pen = SVGPathPen(font.getGlyphSet(), ntos=lambda n: str(round(n)))
                font.getGlyphSet()[glyph].draw(pen)
                self.letters[key] = pen.getCommands()
            if self.letters[key]:
                used.append(f'<use href="#{key}" x="{at}"/>')
            at += font["hmtx"][glyph][0]
        scale = size / 1000
        self.parts.append(
            f'<g fill="{color}" transform="translate({x:.1f} {y:.1f}) scale({scale} -{scale})">'
            f"{''.join(used)}</g>"
        )

    def text(
        self,
        x: float,
        y: float,
        words: str,
        size: float = 28,
        width: float = 9999,
        bold: bool = False,
        color: str = INK,
    ) -> float:
        """Print from the baseline y down. Returns the baseline after the last line."""
        for line, heavy in self.wrap(f"# {words}" if bold else words, size, width):
            self.print(x, y, line, size, heavy, color)
            y += size * 1.25
        return y

    # Shapes that look drawn by hand

    def shake(self, amount: float = 2) -> float:
        return self.random.uniform(-amount, amount)

    def line(self, points: Sequence[Point], color: str = INK, width: float = 2.5) -> None:
        for _ in range(2):
            path = ""
            near = [(x + self.shake(1.5), y + self.shake(1.5)) for x, y in points]
            for (x1, y1), (x2, y2) in itertools.pairwise(near):
                off = min(5, math.dist((x1, y1), (x2, y2)) / 90)
                bends = [
                    f"{x1 + (x2 - x1) * t + self.shake(off):.1f} "
                    f"{y1 + (y2 - y1) * t + self.shake(off):.1f}"
                    for t in (0.33, 0.66)
                ]
                path += f"M{x1:.1f} {y1:.1f}C{bends[0]} {bends[1]} {x2:.1f} {y2:.1f}"
            self.stroke(path, color, width)

    def stroke(self, path: str, color: str, width: float, more: str = "") -> None:
        self.parts.append(
            f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}" '
            f'stroke-linecap="round" stroke-linejoin="round" {more}/>'
        )

    def arrow(self, start: Point, end: Point, bend: float = 0, color: str = INK) -> None:
        (x1, y1), (x2, y2) = start, end
        middle = ((x1 + x2) / 2 - (y2 - y1) * bend, (y1 + y2) / 2 + (x2 - x1) * bend)
        for _ in range(2):
            x, y = middle[0] + self.shake(3), middle[1] + self.shake(3)
            self.stroke(f"M{x1} {y1}Q{x:.1f} {y:.1f} {x2} {y2}", color, 3)
        way = math.atan2(y2 - middle[1], x2 - middle[0])
        for turn in (2.6, -2.6):
            tip = (x2 + 19 * math.cos(way + turn), y2 + 19 * math.sin(way + turn))
            self.line([(x2, y2), tip], color, 3)

    def box(self, x: float, y: float, w: float, h: float, fill: str, extra: str = "") -> None:
        self.parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w}" height="{h}" fill="{fill}" {extra}/>'
        )

    def frame(self, x: float, y: float, w: float, h: float, title: str) -> None:
        self.box(x, y, w, h, WHITE, 'rx="6"')
        self.line([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], SOFT, 1.6)
        self.text(x + 24, y + 50, title, 34, bold=True)

    def note(
        self, x: float, y: float, w: float, h: float, color: str, words: str, size: float = 28
    ) -> None:
        """A sticky note. The text shrinks a little if it must, but it always fits."""
        lines = self.wrap(words, size, w - 32)
        while len(lines) * size * 1.2 > h - 20 and size > 23:
            size -= 1
            lines = self.wrap(words, size, w - 32)
        assert len(lines) * size * 1.2 <= h - 20, f"{self.name}: too much text: {words}"
        for line, bold in lines:
            assert self.length(line, size, bold) <= w - 16, f"{self.name}: too wide: {line}"
        turn = self.shake(min(1.4, 340 / w))
        self.parts.append(f'<g transform="rotate({turn:.2f} {x + w / 2} {y + h / 2})">')
        for down, thin in ((9, 8), (5, 3)):
            self.box(x + thin, y + down, w - 2 * thin, h, INK, 'rx="4" opacity=".1"')
        self.box(x, y, w, h, color, 'rx="3"')
        at = y + h / 2 - len(lines) * size * 0.6 + size * 0.95
        for line, bold in lines:
            self.print(x + (w - self.length(line, size, bold)) / 2, at, line, size, bold, INK)
            at += size * 1.2
        self.parts.append("</g>")

    def tick(self, x: float, y: float, good: bool | None) -> None:
        """Speaks for the finding, against it, or says nothing."""
        if good:
            self.line([(x, y), (x + 9, y + 11), (x + 27, y - 14)], GREEN, 4.5)
        elif good is None:
            self.line([(x + 2, y), (x + 24, y)], SOFT, 4.5)
        else:
            self.line([(x + 2, y - 12), (x + 24, y + 10)], RED, 4.5)
            self.line([(x + 24, y - 12), (x + 2, y + 10)], RED, 4.5)

    def lock(self, x: float, y: float, is_open: bool = False, color: str = INK) -> None:
        side = 34 if is_open else 0
        self.stroke(
            f"M{x + 10 + side} {y + 26}v-12a14 14 0 0 1 28 0v{4 if is_open else 12}", color, 5
        )
        self.box(x, y + 26, 48, 36, color, 'rx="6"')
        self.box(x + 21, y + 38, 6, 13, PAPER, 'rx="3"')

    def pointer(self, x: float, y: float, name: str, color: str) -> None:
        """The mouse pointer of somebody who works on the board."""
        self.parts.append(
            f'<path d="M{x} {y}l2 34 9 -8 15 2z" fill="{color}" stroke="{WHITE}" '
            f'stroke-width="2.5" stroke-linejoin="round"/>'
        )
        wide = self.length(name, 24, True) + 26
        self.box(x + 24, y + 28, round(wide), 38, color, 'rx="9"')
        self.print(x + 37, y + 55, name, 24, True, WHITE)

    def save(self) -> None:
        defs = "".join(f'<path id="{key}" d="{d}"/>' for key, d in self.letters.items() if d)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{self.name}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{self.height}" '
            f'viewBox="0 0 {self.width} {self.height}" role="img"><title>{escape(self.about)}'
            f'</title><defs><pattern id="dots" width="32" height="32" '
            f'patternUnits="userSpaceOnUse"><circle cx="16" cy="16" r="1.7" fill="{DOTS}"/>'
            f'</pattern>{defs}</defs><rect width="100%" height="100%" rx="26" fill="{PAPER}"/>'
            f'<rect width="100%" height="100%" rx="26" fill="url(#dots)"/>'
            f"{''.join(self.parts)}</svg>\n"
        )
        print(f"{self.name}: {(OUT / f'{self.name}.svg').stat().st_size // 1024} KB")


# The boards


def problem(tall: bool) -> Board:
    title = "Take one situation. Count the answers in the text."
    about = "One answer is clear, no answer is a gap, two answers are a fork."
    board = Board("problem", tall, 1440 if tall else 640, title, about)
    fork = "Delete the code now, or only after the owner knows?"
    kinds = [
        (PERSON, "One answer: clear", "The door is closed.", "Release the bolt."),
        (STOP, "No answer: a gap", "The door is already open.", "The rule does not say."),
        (DATA, "Two answers: a fork", "The battery is replaced.", fork),
    ]
    for number, (color, name, situation, answer) in enumerate(kinds):
        x, y = (40, 160 + number * 418) if tall else (40 + number * 515, 130)
        wide = 720 if tall else 490
        board.frame(x, y, wide, 390 if tall else 456, "")
        board.note(x + 24, y + 22, 340, 62, color, f"# {name}", 30)
        left, middle, right = x + 50, y + 176, x + wide - 50
        third = (right - left) * 0.3
        roads = [
            [f"M{left} {middle}c{third} -70 {2 * third} 70 {right - left} 0"],
            [f"M{left} {middle}h{third}", f"M{right} {middle}h{-third}"],
            [
                f"M{left} {middle}h50c{third} 0 {third} {way} {right - left - 100} {way}"
                for way in (-52, 52)
            ],
        ][number]
        for shade, thick in ((INK, 54), (ROAD, 47)):
            for road in roads:
                board.stroke(road, shade, thick, 'style="stroke-linecap:butt"')
        for road in roads:
            board.stroke(road, BLUE, 3, 'stroke-dasharray="13 14"')
        board.parts.append(f'<circle cx="{left + 14}" cy="{middle}" r="15" fill="{BLUE}"/>')
        if number == 1:
            board.text((left + right) / 2 - 24, middle + 32, "?", 96, bold=True, color=RED)
        if number == 2:
            board.text(right - 36, middle - 40, "A", 36, bold=True)
            board.text(right - 36, middle + 64, "B", 36, bold=True)
        below = board.text(x + 28, y + 296, situation, 30, wide - 56, bold=True)
        board.text(x + 28, below + 2, answer, 30, wide - 56)
    return board


STEPS = {
    "1  Read": [
        (DATA, "Word files and change requests from 3GPP"),
        (CODE, "Parser keeps the nesting of every “if”"),
        (DATA, "Every clause and every correction, by version"),
    ],
    "2  Hunt": [
        (MODEL, "Propose gaps and forks, each with a quote"),
        (CODE, "Is the quote in the text, word for word?"),
        (MODEL, "Try to prove each finding wrong"),
    ],
    "3  Look it up": [
        (CODE, "Save the findings first"),
        (CODE, "Get the later corrections of this clause"),
        (MODEL, "Does one of them fix this problem?"),
    ],
    "4  Ask a person": [
        (PERSON, "Approve, edit or reject every finding"),
        (DATA, "Report: quote, evidence and a draft test"),
        (DATA, "What you approve goes into the knowledge graph"),
    ],
}
LEGEND = {
    CODE: "plain code",
    MODEL: "AI model",
    PERSON: "person",
    DATA: "data",
    STOP: "locked or refused",
}


def legend(board: Board, left: float, y: float, right: float) -> None:
    x = left
    for color, name in LEGEND.items():
        wide = 76 + board.length(name, 26)
        if x + wide > right:
            x, y = left, y + 48
        board.note(x, y, 34, 34, color, "")
        board.text(x + 48, y + 27, name, 26, color=SOFT)
        x += wide


def system(tall: bool) -> Board:
    about = "Read the specification, hunt for problems, look them up in later corrections, ask."
    board = Board("system", tall, 2270 if tall else 1130, "SpecRadar on one board", about)
    if tall:
        tools = {
            1: (STOP, "4 tools, locked at one date"),
            2: (CODE, "The same 4 tools, now without the date"),
        }
        y = 130
        for number, (name, notes) in enumerate(STEPS.items()):
            if number:
                board.arrow((400, y - 52), (400, y - 8))
            if number in tools:
                notes = [*notes, tools[number]]
            board.frame(40, y, 720, 88 + 104 * len(notes), name)
            if number in tools:
                board.lock(660, y + 4, is_open=number == 2, color=SOFT)
            for row, (color, words) in enumerate(notes):
                board.note(72, y + 78 + row * 104, 656, 84, color, words)
            y += 146 + 104 * len(notes)
        board.pointer(684, 1850, "you", GREEN)
        legend(board, 56, y - 24, 760)
        return board
    for number, (name, notes) in enumerate(STEPS.items()):
        x = 40 + number * 390
        board.frame(x, 130, 350, 640, name)
        for row, (color, words) in enumerate(notes):
            board.note(x + 28, 206 + row * 186, 294, 160, color, words)
        if number:
            board.arrow((x - 36, 450), (x - 6, 450))
    board.frame(430, 860, 740, 232, "MCP server: 4 read-only tools")
    board.note(458, 932, 330, 136, STOP, "# Locked at one date\nLater versions do not exist")
    board.note(812, 932, 330, 136, CODE, "# No date\nLater corrections are open")
    for x, is_open in ((605, False), (995, True)):
        board.arrow((x, 856), (x, 776))
        board.lock(x + 26, 782, is_open, SOFT)
    board.arrow((215, 776), (424, 980), -0.25)
    board.text(84, 980, "the tools read\nfrom here", 28, color=SOFT)
    board.pointer(694, 552, "agent", BLUE)
    board.pointer(1470, 330, "you", GREEN)
    legend(board, 1240, 856, 1480)
    return board


IDEAS = [
    (
        "The door is already open. No rule for that.",
        (True, "The quote is in the text"),
        (True, "Clause 5.1.3 is about a later moment"),
        (True, "Correction 0102 adds the missing “else”"),
        "fixed later",
    ),
    (
        "The door stays open until T900 expires. No rule.",
        (True, "The quote is in the text"),
        (False, "Clause 5.1.3 has the answer"),
        (None, "No correction fits"),
        "false alarm",
    ),
    (
        "The battery is replaced. Delete the code now or later?",
        (True, "The quote is in the text"),
        (True, "No other clause mentions the code"),
        (None, "No correction fits"),
        "still open",
    ),
    ("The bell is broken. No rule for that.", (False, "There is no bell in the text"), "dropped"),
]


def journey(tall: bool) -> Board:
    title, about = "Four ideas, four different endings", "Four ideas of the model and their fate."
    board = Board("journey", tall, 1770 if tall else 1150, title, about)
    small = "Made-up example: a door lock. The model’s answers are written by hand."
    board.text(48, 1722 if tall else 1122, small, 25, 704 if tall else 1500, color=SOFT)
    if not tall:
        steps = {"Hunt": MODEL, "Quote check": CODE, "Challenge": MODEL, "History": MODEL}
        for number, (name, color) in enumerate((steps | {"Label": CODE}).items()):
            board.note(48 + number * 312, 126, 34, 34, color, "")
            board.text(96 + number * 312, 154, name, 32, bold=True)
    for row, (idea, *checks, verdict) in enumerate(IDEAS):
        y = 180 + row * 378 if tall else 190 + row * 225
        board.frame(40, y, 720 if tall else 1520, 346 if tall else 200, "")
        board.note(60, y + 18, 290 if tall else 262, 210 if tall else 164, MODEL, idea)
        at = y + 60
        for number, (good, words) in enumerate(checks):
            if tall:
                board.tick(386, at - 8, good)
                at = board.text(430, at, words, 28, 300) + 16
            else:
                x, lines = 360 + number * 312, len(board.wrap(words, 28, 220))
                board.tick(x, y + 100, good)
                board.text(x + 44, y + 127 - lines * 17.5, words, 28, 220)
        color = STOP if verdict == "dropped" else CODE
        x, below = (60, y + 250) if tall else (1296 if len(checks) == 3 else 672, y + 48)
        board.note(x, below, 290 if tall else 240, 74 if tall else 104, color, f"# {verdict}", 32)
        if verdict == "still open":
            place = (386, y + 298) if tall else (1310, y + 184)
            board.text(*place, "with a draft test", 24, color=SOFT)
    return board


QUESTIONS = [
    ("Who sets the date?", "The program that starts the tools. The model never sees the date."),
    ("What if the model asks for 19.5.0?", "It gets “not_found”, as if 19.5.0 did not exist."),
    ("When does the lock open?", "After the findings are saved. Then a second server has no date."),
]


def guard(tall: bool) -> Board:
    about = "While the agent hunts, everything after its date is locked away."
    title = "An exam with the answers locked away"
    board = Board("guard", tall, 1640 if tall else 840, title, about)
    seen = ["The clause", "Clauses it points to", "Older corrections"]
    hidden = ["Later versions", "Later corrections: the answers"]
    locked = f'rx="4" opacity=".3" stroke="{RED}" stroke-width="2" stroke-dasharray="10 12"'
    if tall:
        board.box(40, 660, 720, 330, STOP, locked)
        board.box(40, 640, 720, 20, RED, 'rx="4" opacity=".85"')
        board.lock(150, 566, color=RED)
        board.text(212, 622, "the date", 32, bold=True, color=RED)
        board.arrow((110, 190), (110, 1050))
        board.text(142, 1046, "time", 28, color=SOFT)
    else:
        board.box(818, 150, 742, 390, STOP, locked)
        board.box(800, 150, 18, 390, RED, 'rx="4" opacity=".85"')
        board.lock(840, 158, color=RED)
        board.text(902, 208, "the date", 32, bold=True, color=RED)
        board.arrow((60, 440), (1540, 440))
        board.text(1470, 486, "time", 28, color=SOFT)
    for name, along, down in (("19.3.0", 180, 230), ("19.4.0", 600, 480), ("19.5.0", 1080, 850)):
        x, y = (110, down) if tall else (along, 440)
        board.parts.append(f'<circle cx="{x}" cy="{y}" r="13" fill="{INK}"/>')
        board.text(*((142, y + 12) if tall else (x - 52, 492)), name, 34, bold=True)
    board.pointer(*((196, 506) if tall else (650, 500)), "agent", BLUE)
    for number, words in enumerate(seen):
        x, y = (340, 200 + number * 118) if tall else (60 + number * 236, 230)
        board.note(x, y, 400 if tall else 216, 96 if tall else 150, DATA, words, 30)
    for number, words in enumerate(hidden):
        x, y = (340, 710 + number * 130) if tall else (960 + number * 290, 230)
        board.note(x, y, 400 if tall else 260, 104 if tall else 150, STOP, words, 30)
    for number, (question, answer) in enumerate(QUESTIONS):
        x, y = (40, 1100 + number * 172) if tall else (48 + number * 512, 590)
        wide, high = (720, 148) if tall else (480, 200)
        board.note(x, y, wide, high, WHITE, f"# {question}\n{answer}", 29)
    return board


STACK = {
    "Agent": (MODEL, "LangGraph", "LangChain", "Claude Haiku", "Pydantic", "SQLite"),
    "Tools": (CODE, "MCP", "FastMCP", "MCP adapters", "HTTPX", "Tenacity"),
    "Knowledge": (DATA, "RDF", "SPARQL", "SHACL", "BM25", "Chroma"),
    "Reading": (DATA, "python-docx", "lxml", "Word XML", "calamine", "JSON Lines"),
    "Website": (CODE, "TypeScript", "three.js", "GSAP + Lenis", "Pyodide", "Vite"),
    "Quality": (PERSON, "pytest", "mypy strict", "Ruff", "uv", "GitHub Actions"),
}


def stack(tall: bool) -> Board:
    about = "The technologies, by the job they do."
    board = Board("stack", tall, 1560 if tall else 1030, "What it is built with", about)
    across, wide, high = (2, 350, 446) if tall else (3, 490, 420)
    for number, (name, (color, *parts)) in enumerate(STACK.items()):
        x, y = 40 + number % across * (wide + 22), 130 + number // across * (high + 24)
        board.frame(x, y, wide, high, name)
        for place, part in enumerate(parts):
            board.note(x + 24, y + 74 + place * (high - 88) / 5, wide - 48, 56, color, part)
    return board


if __name__ == "__main__":
    Board.fonts = load_font()
    for draw in (problem, system, journey, guard, stack):
        for tall in (False, True):
            draw(tall).save()
