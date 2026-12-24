// Open the built site in a real browser and use it. Fails if the page, the engine or the AI view is broken.
// Usage: npm run smoke [url]     CHROME=/path/to/chrome if it is not "google-chrome"
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { preview } from "vite";

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
async function until(what, attempt, seconds = 45) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await wait(200)) {
    const value = await attempt().catch(() => undefined);
    if (value) return value;
  }
  throw new Error(`Timeout: ${what}`);
}

const server = process.argv[2] ? undefined : await preview({ preview: { port: 4188, strictPort: true } });
const url = process.argv[2] ?? "http://localhost:4188/";
const profile = mkdtempSync(join(tmpdir(), "smoke-"));
const browser = spawn(process.env.CHROME ?? "google-chrome", ["--headless=new", "--remote-debugging-port=9388", `--user-data-dir=${profile}`, "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--window-size=1280,800", "about:blank"], { stdio: "ignore" });
let failed = 0;
try {
  const tab = await until("the browser", async () => (await (await fetch("http://127.0.0.1:9388/json")).json()).find((t) => t.type === "page"));
  const socket = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((done) => (socket.onopen = done));
  const answers = new Map();
  const errors = [];
  const requests = [];
  socket.onmessage = ({ data }) => {
    const { id, method, params, result } = JSON.parse(data);
    // The Python engine runs in a worker, so listen to its requests too.
    if (method === "Target.attachedToTarget") void send("Network.enable", {}, params.sessionId);
    if (method === "Network.requestWillBeSent") requests.push(new URL(params.request.url));
    answers.get(id)?.(result);
    if (method === "Runtime.exceptionThrown") errors.push(params.exceptionDetails.exception?.description);
    if (method === "Network.responseReceived" && params.response.status >= 400) errors.push(`${params.response.status} ${params.response.url}`);
  };
  let last = 0;
  const send = (method, params = {}, sessionId = undefined) => new Promise((done) => {
    answers.set(++last, done);
    socket.send(JSON.stringify({ id: last, method, params, sessionId }));
  });
  const page = async (code) => (await send("Runtime.evaluate", { expression: code, returnByValue: true, awaitPromise: true })).result?.value;
  const check = async (name, code) => {
    const ok = await until(name, () => page(code)).catch(() => false);
    console.log(`${ok ? "ok    " : "FAILED"}  ${name}`);
    if (!ok) failed++;
  };
  await send("Runtime.enable");
  await send("Network.enable");
  await send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: false, flatten: true });
  await send("Page.navigate", { url });
  await check("the radar names a mistake", `document.querySelector("#readout.on strong")?.textContent.length > 3`);
  await page(`document.getElementById("check").scrollIntoView()`);
  await page(`{ const t = document.getElementById("text"); t.value = "5.1 Door\\nThe lock shall start doorTimmer.\\nA ::= SEQUENCE { doorTimer }"; t.dispatchEvent(new Event("input")); }`);
  await check("Python in the browser finds a typing error", `document.getElementById("results").textContent.includes("Did you mean doorTimer?")`);
  await page(`document.querySelector(".fix").click()`);
  await check("the suggestion is written into the text", `document.getElementById("text").value.includes("start doorTimer.") && document.getElementById("count").textContent.startsWith("Nothing")`);
  await page(`document.getElementById("asAi").click()`);
  await check("the AI view shows the text version", `document.getElementById("aitext").textContent.startsWith("# SpecRadar")`);

  // The same page on a small phone
  await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 664, deviceScaleFactor: 2, mobile: true });
  await send("Emulation.setTouchEmulationEnabled", { enabled: true });
  await send("Page.navigate", { url: `${url}?phone` });
  await check("a phone shows a mistake, and nothing is wider than the screen", `document.querySelector("#readout.on") && document.documentElement.scrollWidth <= innerWidth`);
  const tap = async (x, y) => {
    await send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    await send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  };
  for (let i = 0; i < 40 && (await page(`document.getElementById("allon").hidden`)); i++) await tap(160 + (i % 8) * 12, 180 + Math.floor(i / 8) * 14);
  await check("a tap switches an antenna off", `/^63 of 64/.test(document.getElementById("hint").textContent)`);
  await check("every step of the agent fits on the phone", `(async () => {
    for (let i = 0; i < 6; i++) {
      scrollTo({ top: document.querySelector(".story").getBoundingClientRect().top + scrollY + innerHeight * (0.62 * i + 0.06), behavior: "instant" });
      await new Promise((done) => setTimeout(done, 700));
      const [top, bottom] = [document.getElementById("now").getBoundingClientRect().top, document.getElementById("card").getBoundingClientRect().bottom];
      if (top < 0 || bottom > innerHeight) return false;
    }
    return document.querySelector("#now h3").textContent === "You decide";
  })()`);

  const foreign = requests.filter(({ host }) => host && host !== new URL(url).host);
  // Without the Python file in the list, the requests of the worker were missed and this proves nothing.
  const complete = requests.some(({ pathname }) => pathname.endsWith("pyodide.asm.wasm"));
  console.log(`${foreign.length || !complete ? "FAILED" : "ok    "}  none of ${requests.length} requests leaves the site ${foreign.join(" ")}`);
  if (foreign.length || !complete) failed++;
  for (const error of errors) console.log(`FAILED  ${error}`);
  failed += errors.length;
  socket.close();
} finally {
  browser.kill();
  await server?.close();
  await wait(500);
  rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
}
process.exit(failed ? 1 : 0);
