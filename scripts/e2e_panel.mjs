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
state_dir = "state"
[panel]
panel_port = ${PORT}
`);
const env = { ...process.env, PYTHONPATH: join(dir, "src") };
const seeded = spawnSync(python, ["-c", `
import sys
from datetime import datetime, timedelta
from ai_workbench.router import usage
from ai_workbench.secretary import outside
from ai_workbench.secretary.config import load_config
from ai_workbench.secretary.prep import DecisionStore
c, n = load_config(sys.argv[1]), datetime.now().astimezone()
DecisionStore(c.decisions_file).add("<b>MARK</b>", ["<img src=x onerror=alert(1)>", "no"], 2, n)
for w in ("5h", "weekly"):
    usage.record_quota(c.quota_file, n, "claude", w, 38, (n + timedelta(days=1)).isoformat())
outside.write(c, [], n)
`, join(dir, "secretary.toml")], { env, encoding: "utf-8" });
assert.equal(seeded.status, 0, seeded.stderr);

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(ok) {
  for (let i = 0; i < 100; i++) {
    if (await ok()) return;
    await wait(50);
  }
  throw new Error(`never: ${ok}`);
}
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
  "with no laptop: said, and new things wait on the phone, also when it is closed": async (p) => {
    const put = async (words) => {
      await p.click("#add-task");
      await p.fill("#task-text", words);
      await p.click("#sheet >> text=加進去");
    };
    const row = (words) => p.locator(".task", { hasText: words });
    await put("先記著");
    await row("先記著").locator(".ring[id]").waitFor();
    await down();
    await row("先記著").locator(".ring").click();
    await p.waitForSelector("text=連不到筆電，可能沒有改到");
    assert.equal(await row("先記著").count(), 1);
    await put("第二件");
    await put("不要了");
    await row("第二件").getByText("連上筆電就加進去").waitFor();
    await row("不要了").getByText("不加了").click();
    await p.reload();
    await row("第二件").getByText("連上筆電就加進去").waitFor();
    assert.equal(await row("不要了").count(), 0);
    await up();
    await p.click("#refresh");
    await row("第二件").locator(".ring[id]").waitFor();
    assert.equal(await row("第二件").count(), 1);
  },
  "answers that are lost: every thing once, with its own words; what was done counts": async (p) => {
    const texts = () => p.evaluate(() => fetch("api/state").then((r) => r.json()).then((s) => s.promises.items.map((t) => t.text)));
    const old = await texts();
    let lost = 0;
    await p.route("**/api/task", async (r) => {
      await r.fetch().catch(() => {}); // the page may be gone while this waits
      lost++;
      await r.abort().catch(() => {});
    });
    for (const words of ["買牛奶", "買蛋"]) {
      await p.click("#add-task");
      await p.fill("#task-text", words);
      await p.click("#sheet >> text=加進去");
    }
    await until(() => lost >= 2);
    assert.equal(await p.locator(".task", { hasText: "買牛奶" }).count(), 1);
    await p.unroute("**/api/task");
    await p.click("#refresh");
    await until(async () => (await p.locator(".waits").count()) === 0);
    assert.deepEqual((await texts()).slice().sort(), [...old, "買牛奶", "買蛋"].sort());
    await p.route("**/api/task", async (r) => { await r.fetch(); await r.abort(); }, { times: 1 });
    await p.locator(".task", { hasText: "買蛋" }).locator(".ring").click();
    await until(async () => !(await texts()).includes("買蛋"));
    assert.match(await p.innerText("#undo-line"), /做完了：買蛋/);
  },
  "new things: Enter, a full phone, dropped while another is sent, refused by the laptop": async (p) => {
    const put = async (words, how = () => p.keyboard.press("Enter")) => {
      await p.click("#add-task");
      await p.fill("#task-text", words);
      await how();
    };
    const row = (words) => p.locator(".task", { hasText: words });
    await put("用 Enter 加");
    await row("用 Enter 加").locator(".ring[id]").waitFor();
    assert.ok(!(await p.isVisible("#sheet")));
    await p.route("**/api/task", (r) => r.abort());
    await put("甲一");
    await p.evaluate(() => { const set = Storage.prototype.setItem; window.free = () => (Storage.prototype.setItem = set); Storage.prototype.setItem = () => { throw new Error("full"); }; });
    await put("甲二");
    await wait(300);
    assert.equal(await row("甲二").count(), 1);
    await p.evaluate(() => window.free());
    await p.unroute("**/api/task");
    await p.click("#refresh");
    for (const words of ["甲一", "甲二"]) await row(words).locator(".ring[id]").waitFor();
    let sent = [];
    await p.route("**/api/task", async (r) => { sent.push(r.request().postDataJSON().text); await wait(500); await r.continue(); });
    await put("乙一");
    await put("乙二");
    await row("乙二").getByText("不加了").click();
    await row("乙一").locator(".ring[id]").waitFor();
    await wait(700);
    assert.deepEqual(sent, ["乙一"]);
    await p.unroute("**/api/task");
    await p.route("**/api/task", (r) => r.fulfill({ status: 409, body: '{"why":"bad"}' }), { times: 1 });
    await put("看不懂的");
    await row("看不懂的").getByText("筆電看不懂").waitFor();
    sent = 0;
    await p.route("**/api/task", (r) => { sent++; return r.fulfill({ status: 403, body: '{"why":"owner"}' }); });
    await put("被拒的");
    await wait(800);
    assert.ok(sent <= 2, `${sent} requests`);
    assert.equal(await row("被拒的").count(), 1);
    await p.evaluate(() => localStorage.removeItem("panel-adds"));
  },
  "the preview works without a laptop": async (p) => {
    const file = join(dir, "preview.html");
    assert.equal(spawnSync(python, ["-m", "ai_workbench.panel", "--preview", file], { env }).status, 0);
    await p.goto(`file://${file}`);
    await p.waitForSelector(".task");
    const n = await p.locator(".task").count();
    await p.locator(".task .ring").first().click();
    assert.equal(await p.locator(".task").count(), n - 1);
    await p.click("#undo-task");
    await p.click("#add-task");
    await p.fill("#task-text", "新的");
    await p.click("#sheet >> text=加進去");
    assert.equal(await p.locator(".task").count(), n + 1);
  },
  "what is outside (#157): opened, put on the list, seen, brought back, and seen stays seen": async (p) => {
    const found = (items) => writeFileSync(join(dir, "state", "outside.json"), JSON.stringify({ at: new Date().toISOString(), items }));
    const row = { url: "", when: "", urgency: 0 };
    found([{ ...row, id: "a", source: "github", text: "[等你審查] <i>x</i>", urgency: 1, url: "https://example.com/1" }, { ...row, id: "b", source: "calendar", text: "[行程] 牙醫" }]);
    await down(); // the panel keeps an answer for some seconds; a new one asks again
    await up();
    await p.reload();
    const rows = p.locator("[aria-label='外面的事'] .task");
    await rows.first().waitFor();
    assert.equal(await rows.count(), 2);
    assert.match(await p.innerText("#headline"), /2 件事等你/); // the decision and the review, not the dentist
    await rows.first().locator(".what").click();
    assert.equal(await p.getAttribute("#sheet a.main", "href"), "https://example.com/1");
    await p.click("#outside-add");
    assert.match(await p.inputValue("#task-text"), /等你審查/);
    await p.click("#sheet >> text=加進去");
    await until(async () => (await rows.count()) === 1);
    await p.locator(".task", { hasText: "等你審查" }).locator(".ring[id^=done]").waitFor();
    await rows.first().locator(".ring").click();
    assert.equal(await rows.count(), 0);
    await p.click("#undo-task");
    assert.equal(await rows.count(), 1);
    await rows.first().locator(".ring").click();
    await p.reload();
    await p.waitForSelector("article");
    assert.equal(await rows.count(), 0);
    found(Array.from({ length: 34 }, (_, n) => ({ ...row, id: `m${n}`, source: "github", text: `[指派給你] ${n}` })));
    await down();
    await up();
    await p.reload();
    await rows.first().waitFor();
    assert.equal(await rows.count(), 5);
    assert.equal(await p.innerText("#all-outside"), "還有 29 件");
    await p.click("#all-outside");
    assert.equal(await rows.count(), 30);
    assert.match(await text(p), /還有 4 件，看過上面的就會出現/);
    // All of them ask for the owner: nothing is folded, and the rest is still named.
    found(Array.from({ length: 34 }, (_, n) => ({ ...row, id: `u${n}`, source: "github", text: `[急件] ${n}`, urgency: 2 })));
    await down();
    await up();
    await p.reload();
    await rows.first().waitFor();
    assert.equal(await rows.count(), 30);
    assert.match(await text(p), /還有 4 件，看過上面的就會出現/);
    found([]);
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
    await p.locator(".task", { hasText: "秘密" }).locator(".ring[id]").waitFor();
    await p.route("**/api/**", (r) => r.fulfill({ status: 403, body: '{"why":"owner"}' }));
    await p.locator(".task", { hasText: "秘密" }).locator(".ring").click();
    await p.waitForSelector("text=只給主人看");
    assert.doesNotMatch(await text(p), /秘密/);
    assert.doesNotMatch(await p.evaluate(() => JSON.stringify(localStorage)), /秘密/);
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
