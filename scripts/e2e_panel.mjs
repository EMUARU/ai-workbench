// The phone panel in a real browser: sleep, offline, updates, refused sign-in (docs/panel.md).
// Needs Playwright with Chromium, so it is run by hand, not in CI:  node scripts/e2e_panel.mjs
// Uses made-up records in a temporary folder and the port 8797. Set PYTHON if `python` is not it.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");
const PORT = 8797;
const URL_ = `http://localhost:${PORT}/`;
const python = process.env.PYTHON ?? "python";
const root = fileURLToPath(new URL("..", import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "panel-"));
cpSync(join(root, "src"), join(dir, "src"), { recursive: true }); // a copy, to change files in
mkdirSync(join(dir, "incidents"));
writeFileSync(join(dir, "secretary.toml"), `[paths]
commitments_file = "c.jsonl"
decisions_file = "d.jsonl"
work_file = "w.sqlite3"
quota_ledger = "q.csv"
incident_dir = "incidents"
[panel]
panel_port = ${PORT}
`);
const env = { ...process.env, PYTHONPATH: join(dir, "src") };
const seeded = spawnSync(python, ["-c", `
import sys
from datetime import datetime, timedelta
from ai_workbench.router import usage
from ai_workbench.secretary.config import load_config
from ai_workbench.secretary.prep import DecisionStore
c, n = load_config(sys.argv[1]), datetime.now().astimezone()
DecisionStore(c.decisions_file).add("<b>MARK</b>", ["<img src=x onerror=alert(1)>", "no"], 2, n)
for w in ("5h", "weekly"):
    usage.record_quota(c.quota_file, n, "claude", w, 38, (n + timedelta(days=1)).isoformat())
`, join(dir, "secretary.toml")], { env, encoding: "utf-8" });
assert.equal(seeded.status, 0, seeded.stderr);

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let server;
async function up() {
  server = spawn(python, ["-m", "ai_workbench.panel", "--config", join(dir, "secretary.toml")], { env, stdio: ["ignore", "ignore", "inherit"] });
  for (let i = 0; i < 50; i++) {
    if (await fetch(URL_).then((r) => r.ok, () => false)) return;
    await wait(100);
  }
  throw new Error("the panel did not start");
}
async function down() {
  const gone = new Promise((r) => server.once("exit", r));
  server.kill();
  await gone;
}
async function stand_in(status) {
  const s = http.createServer((_, res) => { if (status) res.writeHead(status).end("x"); }); // 0: never answers
  await new Promise((r) => s.listen(PORT, "localhost", r));
  return () => { s.closeAllConnections(); return new Promise((r) => s.close(r)); };
}

const browser = await chromium.launch();
async function phone() {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await context.newPage();
  page.errors = [];
  page.on("pageerror", (e) => page.errors.push(e.message));
  await page.goto(URL_);
  await page.waitForSelector("article");
  await page.evaluate(() => navigator.serviceWorker.ready.then((r) => r.active.state === "activated" || new Promise((ok) => r.active.addEventListener("statechange", ok, { once: true }))));
  return page;
}
const text = (page) => page.innerText("body");

const cases = {
  "a thing is added, put off, finished and brought back, and the laptop has it each time": async (p) => {
    const has = async (id, words) => {
      const s = await p.evaluate(() => fetch("api/state").then((r) => r.json()));
      return s.promises.items.some((t) => t.text === words) === id;
    };
    await p.click("#add-task");
    await p.fill("#task-text", "交報告<b>");
    await p.click("#sheet >> text=加進去");
    await p.waitForSelector(".task >> text=交報告<b>");
    assert.ok(await has(true, "交報告<b>"));
    await p.click(".task .what");
    await p.click("#sheet >> text=明天");
    await p.waitForSelector(".task >> text=明天 18:00 前");
    await p.click(".task .ring");
    await p.waitForSelector("#undo-task");
    assert.equal(await p.locator(".task").count(), 0);
    await wait(300);
    assert.ok(await has(false, "交報告<b>"));
    await p.click("#undo-task");
    await p.waitForSelector(".task >> text=明天 18:00 前");
    assert.ok(await has(true, "交報告<b>"));
    await p.click(".task .what");
    await p.click("#sheet >> text=不做了");
    await p.waitForSelector("text=拿掉了：交報告<b>");
  },
  "with no laptop nothing is lost or pretended": async (p) => {
    await p.click("#add-task");
    await p.fill("#task-text", "先記著");
    await p.click("#sheet >> text=加進去");
    await p.waitForSelector(".task >> text=先記著");
    await down();
    await p.click(".task .ring");
    await p.waitForSelector("text=連不到筆電，還不知道有沒有改到");
    assert.equal(await p.locator(".task").count(), 1);
    await p.click("#add-task");
    await p.fill("#task-text", "第二件");
    await p.click("#sheet >> text=加進去");
    await p.waitForSelector("#sheet >> text=連不到筆電");
    assert.equal(await p.inputValue("#task-text"), "第二件");
    await up();
    await p.click("#sheet >> text=加進去");
    await p.waitForSelector(".task >> text=第二件");
  },
  "an answer that is lost: one thing with the newest words, and what was done counts": async (p) => {
    const lose = (yes) => (yes ? p.route("**/api/task", async (r) => { await r.fetch(); await r.abort(); }) : p.unroute("**/api/task"));
    const texts = () => p.evaluate(() => fetch("api/state").then((r) => r.json()).then((s) => s.promises.items.map((t) => t.text)));
    const old = (await texts()).length;
    await p.click("#add-task");
    await p.fill("#task-text", "買牛奶");
    await p.route("**/api/state", (r) => r.abort()); // and the list cannot be asked
    await lose(true);
    await p.click("#sheet >> text=加進去");
    await p.waitForSelector("#sheet >> text=還不知道有沒有改到");
    await p.click("#close-sheet");
    await p.click("#add-task");
    assert.equal(await p.inputValue("#task-text"), "買牛奶");
    await p.fill("#task-text", "買牛奶和蛋");
    await lose(false);
    await p.unroute("**/api/state");
    await p.click("#sheet >> text=明天");
    await p.waitForSelector("text=加進去了：買牛奶和蛋");
    assert.deepEqual([(await texts()).length, (await texts()).includes("買牛奶和蛋")], [old + 1, true]);
    await lose(true);
    await p.locator(".task", { hasText: "買牛奶和蛋" }).locator(".ring").click();
    await wait(500);
    assert.match(await p.innerText("#undo-line"), /做完了：買牛奶和蛋/); // it did arrive
    assert.equal((await texts()).length, old);
  },
  "undo right after done, slow network: the undo wins; a look from before a tap changes nothing": async (p) => {
    await p.click("#add-task");
    await p.fill("#task-text", "慢慢來");
    await p.click("#sheet >> text=加進去");
    const row = p.locator(".task", { hasText: "慢慢來" });
    await row.waitFor();
    let first = true;
    await p.route("**/api/task", async (r) => { if (first) { first = false; await wait(700); } await r.continue(); });
    await row.locator(".ring").click();
    await p.click("#undo-task");
    await wait(1200);
    assert.equal(await row.count(), 1);
    // The old list arrives after the tap.
    await p.route("**/api/state", async (r) => { const res = await r.fetch(); await wait(600); await r.fulfill({ response: res }); }, { times: 1 });
    await p.click("#refresh");
    await wait(200);
    await row.locator(".ring").click();
    await wait(1000);
    assert.equal(await row.count(), 0);
  },
  "not the owner any more: nothing of the list stays on the screen": async (p) => {
    await p.click("#add-task");
    await p.fill("#task-text", "秘密");
    await p.click("#sheet >> text=加進去");
    await p.locator(".task", { hasText: "秘密" }).waitFor();
    await p.route("**/api/**", (r) => r.fulfill({ status: 403, body: '{"why":"owner"}' }));
    await p.locator(".task", { hasText: "秘密" }).locator(".ring").click();
    await p.waitForSelector("text=只給主人看");
    assert.doesNotMatch(await text(p), /秘密/);
  },
  "data is text, never markup": async (p) => {
    assert.match(await text(p), /<b>MARK<\/b>/);
    assert.equal(await p.locator("main b:text('MARK'), main img").count(), 0);
  },
  "waking hours later with no answer: no old number, also in an open sheet": async (p) => {
    await p.click("#quota-claude");
    assert.match(await p.innerText("#sheet"), /剩 62%/);
    await down();
    const stop = await stand_in(0);
    await p.evaluate(() => {
      const real = Date.now;
      Date.now = () => real() + 3 * 3600_000;
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await wait(200);
    assert.match(await p.innerText("#notice"), /正在連筆電/);
    assert.match(await p.innerText("#quota-claude"), /現在不明/);
    assert.match(await p.innerText("#sheet"), /現在不明/);
    await stop();
    await up();
  },
  "waking while an old request still hangs: no old number": async (p) => {
    await down();
    const stop = await stand_in(0);
    await p.click("#refresh");
    await wait(200);
    assert.match(await p.innerText("#quota-claude"), /剩 62%/);
    await p.evaluate(() => {
      const real = Date.now;
      Date.now = () => real() + 3 * 3600_000;
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await wait(200);
    assert.match(await p.innerText("#quota-claude"), /現在不明/);
    await stop();
    await up();
  },
  "laptop asleep: opens at once with the last copy and says so": async (p) => {
    await down();
    const t = Date.now();
    await p.reload();
    await p.waitForFunction(() => /連不到筆電/.test(document.body.innerText));
    assert.ok(Date.now() - t < 3000);
    assert.match(await text(p), /MARK/);
    await up();
  },
  "panel program stopped behind the proxy (502): still opens": async (p) => {
    await down();
    const stop = await stand_in(502);
    await p.reload();
    await p.waitForFunction(() => /沒有回應/.test(document.body.innerText));
    assert.match(await text(p), /MARK/);
    await stop();
    await up();
  },
  "refused sign-in on reopening: the copy is gone, also offline": async (p) => {
    await p.route("**/api/state", (r) => r.fulfill({ status: 403, body: "x" }));
    await p.reload();
    await p.waitForFunction(() => /只給主人看/.test(document.body.innerText));
    assert.doesNotMatch(await text(p), /MARK/);
    assert.equal(await p.evaluate(() => localStorage.getItem("panel-last")), null);
    await p.unroute("**/api/state");
    await down();
    await p.reload();
    await p.waitForFunction(() => /連不到筆電/.test(document.body.innerText));
    assert.doesNotMatch(await text(p), /MARK/);
    await up();
  },
  "a damaged copy is dropped and the page recovers": async (p) => {
    await p.evaluate(() => localStorage.setItem("panel-last", '{"version":1,"quota":{}}'));
    await p.reload();
    await p.waitForSelector("article");
  },
  "an update arrives whole and by itself": async (p) => {
    const at = join(dir, "src/ai_workbench/panel/static");
    const files = { "model.js": '\nexport const EXTRA = "NEW-VERSION";\n', "app.js": '\nimport { EXTRA } from "./model.js";\ndocument.title = EXTRA;\n' };
    for (const [name, more] of Object.entries(files)) writeFileSync(join(at, name), more, { flag: "a" });
    await p.reload();
    await p.waitForFunction(() => document.title === "NEW-VERSION");
    await down();
    await p.reload();
    await p.waitForFunction(() => document.title === "NEW-VERSION");
    await up();
  },
};

let failed = 0;
await up();
try {
  for (const [name, run] of Object.entries(cases).filter(([n]) => n.includes(process.argv[2] ?? ""))) {
    const p = await phone();
    try {
      await run(p);
      assert.deepEqual(p.errors, []);
      console.log(`ok   ${name}`);
    } catch (e) {
      failed++;
      console.log(`FAIL ${name}\n     ${String(e.message).split("\n").slice(0, 6).join("\n     ")}`);
      if (server.exitCode !== null || server.killed) await up().catch(() => {});
    }
    await p.context().close();
  }
} finally {
  await browser.close();
  server.kill();
  rmSync(dir, { recursive: true, force: true });
}
process.exitCode = failed ? 1 : 0;
