// The Python checks of the project, unchanged, in the visitor's browser.
import type { PyodideInterface } from "pyodide";

const base = new URL(self.name || "./", self.location.href); // the page tells us where it lives
let python: Promise<PyodideInterface> | undefined;
let word: Promise<unknown> | undefined;

async function start(): Promise<PyodideInterface> {
  const home = new URL("pyodide/", base).href;
  const { loadPyodide } = await import(/* @vite-ignore */ `${home}pyodide.mjs`);
  const engine: PyodideInterface = await loadPyodide({ indexURL: home });
  await unpack(engine, "specradar");
  // Typed text needs no Word support, so start without it. That saves a download.
  engine.runPython(`
import sys, types
for name in ("docx", "docx.oxml", "docx.oxml.ns"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["docx.oxml.ns"].qn = None
import json
from specradar import lint
`);
  return engine;
}

async function unpack(engine: PyodideInterface, name: string): Promise<void> {
  const answer = await fetch(new URL(`engine/${name}.zip`, base));
  if (!answer.ok) throw new Error(`${name} could not be loaded`);
  engine.unpackArchive(await answer.arrayBuffer(), "zip");
}

async function addWord(engine: PyodideInterface): Promise<void> {
  await Promise.all([engine.loadPackage("lxml", { messageCallback: () => {} }), unpack(engine, "docx")]);
  engine.runPython(`
for name in [n for n in sys.modules if n.split(".")[0] in ("docx", "specradar")]:
    del sys.modules[name]
from specradar import lint
import io, zipfile

def check_file(data):
    file = io.BytesIO(data)
    with zipfile.ZipFile(file) as archive:
        inside = [n for n in archive.namelist() if n.endswith(".docx") and not n.startswith("__")]
        if inside:  # a .zip from the 3GPP server holds one .docx
            file = io.BytesIO(archive.read(inside[0]))
    return json.dumps(lint.check_docx(file))
`);
}

self.onmessage = async ({ data }: MessageEvent<{ id: number; text?: string; file?: ArrayBuffer }>) => {
  try {
    const engine = await (python ??= start());
    let found = "[]";
    if (data.file) {
      await (word ??= addWord(engine));
      const check = engine.globals.get("check_file");
      const bytes = engine.toPy(new Uint8Array(data.file));
      found = check(bytes);
      bytes.destroy();
    } else {
      engine.globals.set("typed", data.text ?? "");
      found = engine.runPython("json.dumps(lint.check_text(typed))");
    }
    postMessage({ id: data.id, found: JSON.parse(found) });
  } catch (error) {
    postMessage({ id: data.id, error: String(error).trim().split("\n").at(-1) });
  }
};
