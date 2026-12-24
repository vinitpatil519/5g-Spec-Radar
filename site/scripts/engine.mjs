// Copy the Python runtime into the site, so that a visitor's browser asks no other server.
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";

const from = "node_modules/pyodide";
const to = "public/pyodide";
mkdirSync(to, { recursive: true });
for (const name of ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"])
  copyFileSync(`${from}/${name}`, `${to}/${name}`);

// lxml reads Word files. It is not in the npm package, so take it from the Pyodide release.
const { version } = JSON.parse(readFileSync(`${from}/package.json`, "utf8"));
const lxml = JSON.parse(readFileSync(`${from}/pyodide-lock.json`, "utf8")).packages.lxml;
const wheel = `${to}/${lxml.file_name}`;
if (!existsSync(wheel)) {
  const answer = await fetch(`https://cdn.jsdelivr.net/pyodide/v${version}/full/${lxml.file_name}`);
  if (!answer.ok) throw new Error(`lxml: ${answer.status}`);
  const bytes = Buffer.from(await answer.arrayBuffer());
  const hash = createHash("sha256").update(bytes).digest("hex");
  if (hash !== lxml.sha256) throw new Error("lxml: the file is not the expected one");
  writeFileSync(wheel, bytes);
}

// The site hands out parts made by others. Each one keeps its licence.
const licence = (name) => `${name}\n\n${readFileSync(`node_modules/${name}/LICENSE`, "utf8")}`;
writeFileSync(
  "public/licenses.txt",
  [
    `SpecRadar\n\n${readFileSync("../LICENSE", "utf8")}`,
    ...["three", "lenis", "@fontsource-variable/anybody", "@fontsource-variable/archivo"].map(licence),
    `gsap\n\nStandard "no charge" licence: https://gsap.com/standard-license`,
    `pyodide ${version}

Mozilla Public License 2.0: https://www.mozilla.org/MPL/2.0/
Source code: https://github.com/pyodide/pyodide/tree/${version}
It contains Python, under the licence at https://docs.python.org/3/license.html`,
    readFileSync("src/data/licenses.txt", "utf8"),
  ].join(`\n\n${"-".repeat(78)}\n\n`),
);
console.log(`Python runtime ${version} is in ${to}`);
