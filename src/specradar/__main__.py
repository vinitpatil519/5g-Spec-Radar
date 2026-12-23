"""SpecRadar reads a 5G specification, flags rules that are unclear, and checks if 3GPP fixed them.

  specradar demo                          the whole agent on a small made-up spec, no key needed
  specradar check rules.txt               mistakes in your own text, or in a .docx specification
  specradar check 19.5.0                  mistakes in one version of TS 38.331
  specradar search 19.5.0 T304 expiry     the clauses about a topic
  specradar hunt 5.3.7.2 19.4.0           the agent on a real clause (needs an API key)
  specradar serve                         MCP server for Claude Code and other agents

Add --help to a command for its options. Missing versions are downloaded from 3GPP.
"""

import os
import shutil
import sys
import tempfile
from importlib import import_module
from pathlib import Path

COMMANDS = {"check": "lint", "search": "search", "hunt": "agent", "serve": "server"}


def demo_folder() -> Path:
    """A fresh copy of the made-up specification, so that a demo never changes the original."""
    here = Path(__file__).parent
    installed = here / "example"
    folder = Path(tempfile.mkdtemp(prefix="specradar-demo-"))
    source = installed if installed.exists() else here.parents[1] / "examples/door"
    shutil.copytree(source, folder, dirs_exist_ok=True)
    return folder


def main() -> None:
    command, *rest = sys.argv[1:] or ["--help"]
    if command == "demo":
        folder = demo_folder()
        os.environ["SPECRADAR_DATA"] = str(folder)  # read when the modules below are imported
        command, rest = "hunt", ["5.1.2", "19.4.0", "--scripted", str(folder / "script.json")]
    if command not in COMMANDS:
        print(__doc__.strip())
        sys.exit(command not in ("--help", "-h", "help"))
    sys.argv = [f"specradar {command}", *rest]
    try:
        import_module(f"specradar.{COMMANDS[command]}").main()
    except Exception as error:
        from mcp.server.fastmcp.exceptions import ToolError

        if isinstance(error, ToolError | RuntimeError):  # already says what is wrong
            sys.exit(str(error))
        raise


if __name__ == "__main__":
    main()
