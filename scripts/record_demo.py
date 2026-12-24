"""Run the demo in a terminal and save what it really prints as a moving picture.

Usage: uv run python scripts/record_demo.py     # writes docs/demo.svg
"""

import fcntl
import io
import os
import pty
import re
import select
import struct
import sys
import termios
from pathlib import Path

from rich.console import Console
from rich.text import Text

WIDTH, HEIGHT = 60, 50  # narrow, so that a phone can show it
ANSWERS = [b"a\n", b"a\n", b"r\n"]  # approve, approve, reject
SCENE = 5.5  # seconds for each part


def run() -> str:
    child, terminal = pty.fork()
    if child == 0:
        os.environ.update(COLUMNS=str(WIDTH), TERM="xterm-256color", COLORTERM="truecolor")
        os.execv(sys.executable, [sys.executable, "-m", "specradar", "demo"])
    fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack("HHHH", HEIGHT, WIDTH, 0, 0))
    printed, answers = b"", list(ANSWERS)
    while True:
        if select.select([terminal], [], [], 30)[0]:
            try:
                printed += os.read(terminal, 65536)
            except OSError:  # the program has ended
                break
            if answers and printed.endswith(b"eject? "):
                os.write(terminal, answers.pop(0))
        else:
            raise SystemExit("The demo printed nothing for 30 seconds.")
    os.waitpid(child, 0)
    return printed.decode().replace("\r\n", "\n")


def lines(printed: str) -> list[str]:
    """What stays on the screen. A spinner writes the same line again and again."""
    kept = []
    for line in printed.split("\n"):
        last = re.split(r"\r|\x1b\[2K", line)[-1]
        plain = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", last)
        if not re.match("[\u2800-\u28ff]", plain) and not (plain == "" and kept and kept[-1] == ""):
            kept.append(re.sub(r"\x1b\[[0-9;?]*[A-HJKhl]", "", last) if plain.strip() else "")
    return kept


def scenes(kept: list[str]) -> list[list[str]]:
    """A new part after every answer, so that nobody has to scroll."""
    parts: list[list[str]] = [[]]
    for line in kept:
        parts[-1].append(line)
        if "eject?" in line:
            parts.append([])
    return [part for part in parts if "".join(part).strip()]


def picture(parts: list[list[str]]) -> str:
    rows = max(len(part) for part in parts[:-1])
    parts = [part[:rows] for part in parts]  # of the report, only the first lines
    drawings = []
    for number, part in enumerate(parts):
        console = Console(record=True, width=WIDTH, file=io.StringIO(), force_terminal=True)
        for line in part + [""] * (rows - len(part)):
            console.print(Text.from_ansi(line), soft_wrap=True)
        svg = console.export_svg(title="specradar demo", unique_id=f"part{number}")
        # The fonts that Rich links to would be loaded from another server.
        drawings.append(re.sub(r"@font-face \{.*?\}", "", svg, flags=re.DOTALL))
    size = re.search(r'viewBox="0 0 (\S+) [^"]+"', drawings[0])
    assert size
    total, share = SCENE * len(parts), 100 / len(parts)
    style = (
        f".part {{ opacity: 0; animation: part {total}s infinite steps(1); }}"
        f"@keyframes part {{ 0% {{ opacity: 1 }} {share:.3f}% {{ opacity: 0 }} }}"
        "@media (prefers-reduced-motion: reduce) { .part { animation: none }"
        " .part:first-of-type { opacity: 1 } }"
    )
    groups = "".join(
        f'<g class="part" style="animation-delay: {number * SCENE}s">{drawing}</g>'
        for number, drawing in enumerate(drawings)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" {size[0]} width="{size[1]}">'
        f"<title>A recorded run of specradar demo</title><style>{style}</style>{groups}</svg>\n"
    )


if __name__ == "__main__":
    parts = scenes(lines(run()))
    Path("docs/demo.svg").write_text(picture(parts))
    print(f"docs/demo.svg: {len(parts)} parts, {[len(part) for part in parts]} lines")
