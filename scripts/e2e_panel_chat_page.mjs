// The chat page of the phone panel in a real browser (docs/panel.md). Run by hand, not in CI:
//   node scripts/e2e_panel_chat_page.mjs
// The laptop side is a small stand-in here, so that every way of failing can be played;
// scripts/e2e_panel_chat.py checks the real one against a real OpenClaw.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import http from "node:http";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");
const root = fileURLToPath(new URL("..", import.meta.url));
const read = spawnSync(process.env.PYTHON ?? "python3", ["-c", `
import json
from datetime import datetime
from ai_workbench.panel import preview, server
now = datetime.now().astimezone()
print(json.dumps([preview.sample(now), preview.sample_talk(now), server.CSP, preview.page(now)]))
`], { env: { ...process.env, PYTHONPATH: `${root}src` }, encoding: "utf-8" });
assert.equal(read.status, 0, read.stderr);
const [STATE, TALK, CSP, PREVIEW] = JSON.parse(read.stdout);
const TYPES = { css: "text/css", js: "text/javascript", html: "text/html; charset=utf-8", svg: "image/svg+xml", png: "image/png", webmanifest: "application/manifest+json" };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

/** The laptop: one conversation that keeps each id once, as the Gateway does. */
class Laptop {
  constructor() {
    this.talk = structuredClone(TALK);
    this.talk.messages = this.talk.messages.slice(0, 2);
    this.state = structuredClone(STATE);
    this.streams = new Set();
    this.sends = []; // every try
    delete this.talk.others;
    [this.state.cards, this.state.spaces.items] = [false, []];
    this.about = {}; // card -> its conversation
    this.tasks = [];
    this.stops = [];
    this.finds = [];
    this.facts = [];
    this.pins = [];
    this.opened = [];
    this.listed = { items: [], more: false };
    this.heard = [];
    this.words = "改成長條圖";
    this.state.voice = true;
    this.shown = [];
    this.mode = "ok";
    this.server = http.createServer((q, r) => this.serve(q, r));
  }
  say(name, data) {
    for (const s of this.streams) s.write(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`);
  }
  picture(change = {}) {
    Object.assign(this.talk, change);
    this.say("talk", this.talk);
  }
  /** Something is said about one card: its conversation comes into being with it. */
  addTo(card, who, text, sent = "", at = new Date()) {
    const thing = this.state.promises.items.find((t) => t.id === card);
    this.about[card] ??= { ...structuredClone(this.talk), session: `s-${card}`, messages: [], card, title: thing?.text ?? card, space: thing?.space ?? card };
    this.about[card].messages.push({ id: `m${this.about[card].messages.length}`, sent, who, text, photos: 0, files: 0, names: [], at: at.toISOString() });
    this.say("talk", this.about[card]);
  }
  /** With cards: two things of every day, and one in a project. */
  withCards() {
    const none = { due: "", platform: false, decided: [], now: "", next: "", turn: "", key: "" };
    this.state.cards = true;
    this.state.spaces.items = [{ id: "S1", name: "旅行" }];
    this.state.promises.items = [{ ...none, id: "C1226-1", text: "整理發票", space: "" }, { ...none, id: "C1226-2", text: "修好印表機", space: "", decided: ["12-26 先換墨水"], now: "還是卡紙", next: "約師傅", turn: "me" }, { ...none, id: "C1226-3", text: "訂民宿", space: "S1" }];
  }
  add(who, text, sent = "", photos = 0, names = []) {
    this.talk.messages.push({ id: `m${this.talk.messages.length}`, sent, who, text, photos, files: names.length, names, at: new Date().toISOString() });
    this.picture();
  }
  cut() {
    for (const s of this.streams) s.destroy();
    this.streams.clear();
  }
  async serve(q, r) {
    const url = new URL(q.url, "http://x");
    if (!url.pathname.startsWith("/api/")) {
      const name = { "/": "index.html", "/private": "private.html" }[url.pathname] ?? url.pathname.slice(1); // as server.py
      try {
        const body = readFileSync(`${root}src/ai_workbench/panel/static/${name}`);
        if (name === "sw.js") r.setHeader("Cache-Control", "no-cache");
        return r.writeHead(200, { "Content-Type": TYPES[name.split(".").at(-1)], "Content-Security-Policy": CSP }).end(body);
      } catch {
        return r.writeHead(404).end();
      }
    }
    if (this.mode === "gone") return q.socket.destroy();
    if (this.mode === "owner") return r.writeHead(403).end("x");
    if (url.pathname === "/api/state") return r.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify(this.state));
    if (url.pathname === "/api/file") {
      this.opened.push(url.search);
      if (!url.searchParams.get("id").includes("image")) return r.writeHead(200, { "Content-Disposition": "attachment; filename*=UTF-8''a.xlsx" }).end("rows");
      return r.writeHead(200, { "Content-Type": "image/png", "Content-Disposition": "attachment" }).end(readFileSync(`${root}src/ai_workbench/panel/static/icon-192.png`));
    }
    if (url.pathname === "/api/card/spent") return r.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ answers: 4, seconds: 6, tokens: 52000, again: 37000 }));
    if (url.pathname === "/api/card") {
      if (this.noCard) return r.writeHead(500).end();
      const id = url.searchParams.get("id");
      const story = [{ at: new Date(Date.now() - 86400_000).toISOString(), kind: "new", text: "" }, { at: new Date().toISOString(), kind: "now", text: `還是卡紙 ${id}` }];
      return r.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ id, story}));
    }
    if (url.pathname === "/api/chat") {
      this.shown.push(Number(url.searchParams.get("shown")));
      r.writeHead(200, { "Content-Type": "text/event-stream" });
      this.streams.add(r);
      r.on("close", () => this.streams.delete(r));
      const cards = url.searchParams.get("cards") === "1" ? Object.values(this.about) : [];
      for (const t of [{ ...this.talk, ...(this.state.cards && { cards: Object.keys(this.about) }) }, ...cards]) r.write(`event: talk\ndata: ${JSON.stringify(t)}\n\n`);
      return;
    }
    let body = "";
    for await (const c of q) body += c;
    body = JSON.parse(body);
    assert.equal(q.headers["x-panel"], "1");
    const why = (w) => r.writeHead(w ? 409 : 200, { "Content-Type": "application/json" }).end(JSON.stringify({ why: w }));
    if (url.pathname === "/api/task") {
      this.tasks.push(body);
      const id = `C1226-${this.state.promises.items.length + 1}`;
      if (body.op === "add") this.state.promises.items.push({ ...this.state.promises.items[0], id, text: body.text, space: body.space ?? "", key: body.key });
      return r.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ why: "", id }));
    }
    if (url.pathname === "/api/chat/stop") {
      this.stops.push(body);
      if (body.card) {
        this.say("talk", Object.assign(this.about[body.card], { busy: false, run: "", saying: "" }));
        return why("");
      }
      this.picture({ busy: false, run: "", saying: "" });
      return why("");
    }
    if (["/api/chat/find", "/api/chat/around"].includes(url.pathname)) {
      const what = url.pathname.slice(10);
      this.finds.push([what, body]);
      return this.found?.[what] ? r.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ why: "", ...this.found[what] })) : this.quiet || r.socket.destroy();
    }
    if (url.pathname === "/api/pin") {
      this.pins.push(body);
      const { op, ...pin } = body;
      this.state.pins.items = op === "pin" ? [pin, ...this.state.pins.items] : this.state.pins.items.filter((x) => x.id !== body.id);
      return why("");
    }
    if (url.pathname === "/api/files") return r.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ why: "", ...this.listed }));
    if (["/api/facts", "/api/fact"].includes(url.pathname)) {
      this.facts.push(body);
      const got = await this.kept(body);
      return r.writeHead(got.why ? 409 : 200, { "Content-Type": "application/json" }).end(JSON.stringify({ why: "", ...got }));
    }
    if (url.pathname === "/api/chat/ready") {
      this.readied = (this.readied ?? 0) + 1;
      return why("");
    }
    if (url.pathname === "/api/chat/wake") {
      (this.wakes ??= []).push(body);
      return why("");
    }
    if (url.pathname === "/api/chat/aloud") {
      (this.aloud ??= []).push(body);
      return this.sound ? r.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ why: "", sound: this.sound })) : why("mute");
    }
    if (url.pathname === "/api/chat/hear") {
      this.heard.push(Buffer.from(body.sound, "base64"));
      await wait(100);
      if (this.deaf) return why(this.deaf);
      const words = (await this.hear?.()) ?? this.words;
      return words ? r.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ why: "", text: words })) : why("unheard");
    }
    this.sends.push(body);
    const { mode } = this;
    if (body.card && body.card === this.full) return why("later");
    if (body.card && mode === "ok") {
      if (!this.about[body.card]?.messages.some((m) => m.sent === body.id)) this.addTo(body.card, "me", body.text, body.id);
      return why("");
    }
    if (["moved", "refused", "later", "nocard"].includes(mode)) return why(mode);
    if (mode === "dropped") {
      why("");
      this.say("lost", { id: body.id });
      return this.picture();
    }
    if (mode === "hang") await new Promise((r) => (this.free = r));
    if (mode === "silent") return why(""); // taken, never shown
    if (mode === "answers first") {
      why("");
      return setTimeout(() => this.add("me", body.text, body.id), 700); // as the real one does
    }
    if (!this.talk.messages.some((m) => m.sent === body.id)) this.add("me", body.text, body.id, body.photos?.length ?? 0, body.files?.map((f) => f.name));
    if (mode === "no answer") {
      this.mode = "ok";
      return q.socket.destroy(); // arrived, but the phone never hears so
    }
    why("");
  }
}

const browser = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] }); // a microphone that beeps
async function phone(laptop, options = {}) {
  await new Promise((r) => laptop.server.listen(0, "localhost", r));
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block", ...options });
  const page = await context.newPage();
  page.errors = [];
  page.on("pageerror", (e) => page.errors.push(e.message));
  page.home = `http://localhost:${laptop.server.address().port}/`;
  await page.goto(page.home);
  await page.waitForSelector("article");
  return page;
}
const chat = async (p) => {
  await p.click("#switch");
  await p.waitForSelector("#talk .them");
};
const write = async (p, text) => {
  await p.fill("#say", text);
  await p.click("#send");
};
const mine = (l, text) => l.talk.messages.filter((m) => m.who === "me" && m.text === text).length;
const until = async (true_, what, ms = 5000) => {
  for (let i = 0; i < ms / 50; i++) {
    if (await true_()) return;
    await wait(50);
  }
  assert.fail(`never: ${what}`);
};
const talk = (p) => p.innerText("#talk");
const hidden = (p, yes) => p.evaluate((v) => {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => (v ? "hidden" : "visible") });
  document.dispatchEvent(new Event("visibilitychange"));
}, yes);

/** A made-up voice of the phone. Like an iPhone, it stays silent, without a word about it,
 *  until something was spoken within a tap. */
async function reader(p) {
  await p.addInitScript(() => {
    window.read = [];
    let allowed = false;
    let queue = [];
    const next = () => {
      const u = queue[0];
      if (!u) return;
      if (u.text.trim()) window.read.push(u.text);
      setTimeout(() => {
        if (queue[0] !== u) return;
        queue.shift();
        next();
        u.onend?.();
      }, u.text.trim() ? 700 : 0);
    };
    Object.defineProperty(window, "speechSynthesis", { value: {
      getVoices: () => window.voices ?? [{ lang: "zh-TW", localService: true }],
      speak(u) {
        allowed ||= ["click", "change"].includes(window.event?.type);
        if (!allowed || window.mute) return;
        queue.push(u);
        if (queue.length === 1) next();
      },
      cancel() {
        const all = queue;
        queue = [];
        for (const u of all) u.onerror?.({ error: "canceled" });
      },
    } });
    window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
  });
  await p.reload();
  await p.waitForSelector("article");
  await chat(p);
  return {
    /** Exactly this was read since the last look. */
    async is(...words) {
      await until(() => p.evaluate((n) => window.read.length >= n, words.length), `read: ${words}`);
      assert.deepEqual(await p.evaluate(() => window.read.splice(0)), words);
    },
    async choose(what) {
      await p.click("#open-look");
      await p.click(`#sheet label:has-text("${what}")`); // the input lies over its words
      await p.keyboard.press("Escape");
    },
  };
}

/** A tenth of a second of silence, as a sound file. */
const WAV = (() => {
  const b = Buffer.alloc(44 + 1600);
  b.write("RIFF", 0); b.writeUInt32LE(36 + 1600, 4); b.write("WAVEfmt ", 8); b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(8000, 24); b.writeUInt32LE(16000, 28);
  b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write("data", 36); b.writeUInt32LE(1600, 40);
  return b.toString("base64");
})();
/** The microphone is loud for ``ms`` each time it is opened, then silent. */
const speaksFor = (p, ms) => p.evaluate((n) => {
  navigator.mediaDevices.getUserMedia = async () => {
    window.opened = (window.opened ?? 0) + 1;
    const c = new AudioContext();
    const tone = c.createOscillator();
    const gain = c.createGain();
    const out = c.createMediaStreamDestination();
    tone.connect(gain).connect(out);
    gain.gain.value = window.silent ? 0 : 0.4;
    gain.gain.setValueAtTime(0, c.currentTime + n / 1000);
    tone.start();
    return out.stream;
  };
}, ms);

/** Each time the microphone is opened it hears the next of ``times``: [from, to] in ms, loud. */
const mic = (p, ...times) => p.evaluate((all) => {
  window.opened = 0;
  window.lines = [];
  navigator.mediaDevices.getUserMedia = async () => {
    const [from, to] = all[window.opened++] ?? [0, 0];
    const c = new AudioContext();
    const tone = c.createOscillator();
    const gain = c.createGain();
    const out = c.createMediaStreamDestination();
    tone.connect(gain).connect(out);
    gain.gain.value = 0;
    gain.gain.setValueAtTime(0.4, c.currentTime + from / 1000);
    gain.gain.setValueAtTime(0, c.currentTime + to / 1000);
    tone.start();
    window.lines.push(out.stream);
    return out.stream;
  };
}, times);
const openLines = (p) => p.evaluate(() => window.lines.filter((s) => s.getTracks().some((t) => t.readyState === "live")).length);
const LONG = "第一句。第二句。第三句。第四句。第五句。第六句。第七句。";

const cases = {
  "#63 speaking cuts in without a tap: it stops, and what was said is sent": async (p, l) => {
    const r = await reader(p);
    await mic(p, [100, 1000], [1900, 3400], [9000, 9000]);
    await p.click("#talk-on");
    await until(() => l.sends.length === 1, "sent", 8000);
    l.words = "不對，先說第二件";
    l.add("them", LONG);
    await until(async () => /直接開口/.test(await p.innerText("#ear-line")), "says so");
    await until(() => l.sends.length === 2, "cut in", 9000);
    assert.equal(l.sends[1].text, "不對，先說第二件");
    const read = await p.evaluate(() => window.read);
    assert.ok(read.length >= 2 && read.length <= 5, `${read}`); // stopped in the middle
    const n = read.length;
    await wait(1500);
    assert.equal(await p.evaluate(() => window.read.length), n); // and it stays silent
    // It heard their words with a little before them, not the whole answer: mu-law, 8000 a second.
    const seconds = l.heard.at(-1).length / 8000;
    assert.ok(seconds > 2 && seconds < 4.3, `${seconds} s`);
    assert.ok(r);
    await p.click("#ear-off");
    await until(async () => (await openLines(p)) === 0, "the microphone is off");
  },
  "#63 a hum or a noise only stops it for a moment, twice at most; 'wait' stops it and listens": async (p, l) => {
    const r = await reader(p);
    await mic(p, [100, 1000], [1900, 2900], [1900, 2900], [100, 900], [1900, 2900], [9000, 9000]);
    await p.click("#talk-on");
    await until(() => l.sends.length === 1, "sent", 8000);
    l.words = "嗯嗯";
    l.add("them", LONG);
    await until(() => l.heard.length === 2, "a hum", 9000);
    l.words = ""; // heard nothing in it
    await until(() => l.heard.length === 3, "a noise", 12_000);
    await until(async () => /按麥克風/.test(await p.innerText("#ear-line")), "no third time");
    l.words = "第二個問題";
    await until(() => l.sends.length === 2, "read to the end, then listened", 15_000);
    const read = await p.evaluate(() => window.read.splice(0));
    assert.deepEqual([...new Set(read)].join(""), LONG); // nothing is missing
    assert.ok(read.length <= 7 + 2, `${read}`); // the sentence it was at begins again
    assert.equal(l.sends[1].text, "第二個問題");
    l.words = "等一下";
    l.add("them", LONG);
    await until(() => l.heard.length === 5, "wait", 9000);
    await until(() => p.evaluate(() => window.opened === 6), "listens");
    assert.equal(l.sends.length, 2);
    assert.match(await p.innerText("#ear-line"), /^\d/);
    assert.ok(r);
  },
  "#63 hearing itself it goes on; words the laptop did not get are kept, not thrown away": async (p, l) => {
    await reader(p);
    await mic(p, [100, 1000], [1900, 2900], [1900, 2900], [9000, 9000]);
    await p.click("#talk-on");
    await until(() => l.sends.length === 1, "sent", 8000);
    l.hear = () => p.evaluate(() => window.read.slice(-2).join(""));
    l.add("them", LONG);
    await until(() => l.heard.length === 2, "itself", 9000);
    await until(async () => /直接開口/.test(await p.innerText("#ear-line")), "goes on");
    assert.equal(l.sends.length, 1);
    l.hear = null;
    l.deaf = "busy";
    await until(() => l.heard.length === 3, "somebody", 12_000);
    await until(async () => /錄音還在/.test(await p.innerText("#ear-line")), "kept");
    assert.equal(l.sends.length, 1);
    const n = await p.evaluate(() => window.read.length);
    await wait(800);
    assert.equal(await p.evaluate(() => window.read.length), n);
  },
  "#63 without a microphone for it, or switched off, the answer is just read": async (p, l) => {
    const r = await reader(p);
    await p.click("#open-look");
    await p.click('#sheet .line:has-text("直接開口") button, #sheet .line:has-text("直接開口") input');
    await p.keyboard.press("Escape");
    await mic(p, [100, 1000], [9000, 9000]);
    await p.click("#talk-on");
    await until(() => l.sends.length === 1, "sent", 8000);
    l.add("them", "第一句。第二句。");
    await r.is("第一句。", "第二句。");
    await until(() => p.evaluate(() => window.opened === 2), "listens after it");
    await p.click("#ear-off");
    await p.click("#open-look");
    await p.click('#sheet .line:has-text("直接開口") button, #sheet .line:has-text("直接開口") input');
    await p.keyboard.press("Escape");
    await mic(p, [100, 1000]);
    await p.click("#talk-on");
    await until(() => l.sends.length === 2, "sent again", 8000);
    await p.evaluate(() => { window.opened = 0; navigator.mediaDevices.getUserMedia = async () => { window.opened++; throw new Error("busy"); }; });
    l.add("them", "第三句。第四句。");
    await r.is("第三句。", "第四句。");
    assert.ok(await p.evaluate(() => window.opened) <= 2); // once for this, once to listen
  },
  "#63 a conversation by voice: hears the end, sends, reads while it is written, listens again": async (p, l) => {
    const r = await reader(p);
    await speaksFor(p, 900);
    await p.click("#talk-on");
    await until(() => l.sends.length === 1, "sent by itself", 8000);
    assert.equal(l.sends[0].text, "改成長條圖");
    assert.equal(l.readied, 1); // while the owner spoke
    await until(async () => (await p.innerText("#ear-line")).includes("正在想"), "thinks");
    l.picture({ busy: true, run: "r1", saying: "好，改好了。還" });
    await r.is("好，改好了。"); // before the answer is whole
    assert.match(await p.innerText("#ear-line"), /插話/);
    l.say("say", { run: "r1", add: "有一件事。" });
    await r.is("還有一件事。");
    assert.equal(l.heard.length, 1); // it does not take itself for the owner
    Object.assign(l.talk, { busy: false, run: "", saying: "" });
    l.add("them", "好，改好了。還有一件事。要匯出嗎");
    await r.is("要匯出嗎"); // only what is new
    await until(() => l.sends.length === 2, "listened again", 8000);
    await p.click("#ear-off");
    await until(() => p.isHidden("#ear"), "over");
    const opened = await p.evaluate(() => window.opened);
    l.add("them", "這句不唸。");
    await wait(900);
    await r.is();
    assert.equal(await p.evaluate(() => window.opened), opened);
  },
  "#63 a conversation goes on when the laptop answers before the picture; all is read, nothing twice": async (p, l) => {
    const r = await reader(p);
    l.mode = "answers first";
    await speaksFor(p, 900);
    await p.click("#talk-on");
    await until(() => l.sends.length === 1, "sent", 8000);
    await until(() => l.talk.messages.at(-1).sent === l.sends[0].id, "shown");
    l.add("them", "第一句。第二句。第三句。"); // reading aloud is off: that is for typing
    await until(() => p.evaluate(() => window.read.length === 1), "begins");
    await p.evaluate(() => document.querySelector("#refresh").click()); // the page draws itself again
    await r.is("第一句。", "第二句。", "第三句。");
    await until(() => l.sends.length === 2, "listened again", 8000);
    // The owner ends it while the answer is being written: the rest is not read from the start.
    l.mode = "ok";
    await until(() => l.talk.messages.at(-1).sent === l.sends[1].id, "shown");
    l.picture({ busy: true, run: "r2", saying: "開頭。還" });
    await r.is("開頭。");
    await p.click("#ear-off");
    await r.choose("都唸");
    l.add("them", "開頭。還有。");
    await wait(900);
    await r.is();
    Object.assign(l.talk, { busy: false, run: "", saying: "" });
    l.picture();
    l.add("them", "新的一句。");
    await r.is("新的一句。");
  },
  "#63 a call in the middle of a sentence ends the conversation, and sends nothing": async (p, l) => {
    await reader(p);
    await speaksFor(p, 60_000);
    await p.evaluate(() => {
      const open = navigator.mediaDevices.getUserMedia;
      navigator.mediaDevices.getUserMedia = async () => (window.line_ = await open());
    });
    await p.click("#talk-on");
    await wait(1200);
    await p.evaluate(() => window.line_.getAudioTracks()[0].dispatchEvent(new Event("ended")));
    await until(() => p.evaluate(() => document.querySelector("#say").value === "改成長條圖"), "in the box");
    await until(() => p.isHidden("#ear"), "over");
    await wait(300);
    assert.equal(l.sends.length, 0);
  },
  "#63 in a conversation: a tap cuts in, silence and a hidden page end it": async (p, l) => {
    const r = await reader(p);
    await speaksFor(p, 900);
    await p.click("#talk-on");
    await until(() => l.sends.length === 1, "sent", 8000);
    l.picture({ busy: true, run: "r1", saying: "第一句。第二句。第三句。" });
    await until(() => p.evaluate(() => window.read.length > 0), "reads");
    await p.click("#send");
    await until(async () => /^\d/.test(await p.innerText("#ear-line")), "listens");
    assert.equal(l.stops.length, 0); // the work goes on
    await wait(600);
    await hidden(p, true);
    await hidden(p, false);
    await until(() => p.isHidden("#ear"), "over", 8000);
    await wait(500);
    assert.equal(l.sends.length, 1); // what was said is in the box, not sent
    await until(() => p.evaluate(() => document.querySelector("#say").value === "改成長條圖"), "in the box");
    await p.fill("#say", "");
    Object.assign(l.talk, { busy: false, run: "", saying: "" });
    l.add("them", "第一句。第二句。第三句。");
    await p.evaluate(() => { window.silent = true; const now = Date.now; let t = 0; Date.now = () => now() + (t += 40); });
    await wait(700);
    await p.click("#talk-on");
    await until(async () => /沒聽到你說話/.test(await p.innerText("#line")), "ends", 20_000);
    assert.ok(await p.isHidden("#ear"));
    assert.ok(r);
  },
  "#63 the owner's own voice can be chosen, wakes when a message is sent, and may go away": async (p, l) => {
    const r = await reader(p);
    Object.assign(l.state, { speaker: true, microsoft: true, characters: { "own-girl": "美少女", "<img>": "壞" }, voice_credit: "某某<b>" });
    l.sound = WAV;
    const again = async () => {
      await p.click("#refresh");
      await p.evaluate(() => fetch("api/state").then(() => true));
      await wait(300);
    };
    await again();
    await write(p, "還不唸");
    assert.equal(l.wakes, undefined);
    await r.choose("都唸");
    await p.click("#open-look");
    const names = await p.locator('#sheet label:has(input[name="voice"])').allInnerTexts();
    assert.deepEqual(names, ["美少女", "曉伊", "曉臻", "曉雨", "雲哲"]);
    assert.match(await p.innerText("#sheet"), /聲音：某某<b>/);
    await p.click('#sheet label:has-text("美少女")');
    await p.keyboard.press("Escape");
    await write(p, "早安");
    await until(() => l.wakes?.length === 1, "it gets ready");
    assert.deepEqual(l.wakes[0], { voice: "own-girl" });
    l.add("them", "一。");
    await until(() => l.aloud?.length === 1, "asked");
    assert.deepEqual(l.aloud[0], { text: "一。", voice: "own-girl" });
    l.state.characters = {};
    await again();
    l.add("them", "二。");
    await until(() => l.aloud.length === 2, "asked again");
    assert.equal(l.aloud[1].voice, "zh-CN-XiaoyiNeural");
  },
  "#63 the laptop's voice reads, two sentences ahead; when it fails the phone goes on": async (p, l) => {
    const r = await reader(p);
    l.state.speaker = l.state.microsoft = true;
    l.sound = WAV;
    await p.click("#refresh");
    await until(() => p.evaluate(() => fetch("api/state").then(() => true)), "state");
    await wait(300);
    await r.choose("都唸");
    await p.click("#open-look");
    await p.click('#sheet label:has(input[name="voice"]):has-text("雲哲")');
    await p.keyboard.press("Escape");
    l.add("them", "一。二。三。");
    await until(() => l.aloud?.length === 3, "all three");
    assert.deepEqual(l.aloud[0], { text: "一。", voice: "zh-TW-YunJheNeural" });
    await until(() => p.isHidden("#quiet"), "read to the end");
    await r.is();
    l.sound = "";
    l.add("them", "四。五。");
    await r.is("四。", "五。");
  },
  "#63 every layout: kept, nothing past the edge on a narrow phone with large letters": async (p, l) => {
    const choose = (name, label) => p.click(`#sheet label:has(input[name="${name}"]):has-text("${label}")`);
    l.state.quota.items[0].name = "很長很長的廠商名字";
    l.add("them", "|甲|乙|丙|丁|\n|-|-|-|-|\n|一二三四五六|一二三四五六|一二三四五六|一二三四五六|\n\n`averylongwordwithoutanyspaceatallinitanywhere`");
    await p.setViewportSize({ width: 320, height: 640 });
    for (const [layout, shape] of [["圓環", ".hoop"], ["信紙", ".chip"], ["泡泡", ".quota"]]) {
      if (await p.evaluate(() => document.body.dataset.view === "chat")) await p.click("#switch");
      await p.click("#open-look");
      await choose("size", "大");
      await choose("layout", layout);
      const listed = await p.$$eval('#sheet [id^="move-"][id$="--1"]', (all) => all.map((b) => b.id.split("-")[1]));
      assert.equal(listed[0], layout === "圓環" ? "quota" : "needs", "the list in the sheet is the order on the page");
      assert.equal(await p.evaluate(() => document.activeElement.name), "layout");
      await p.keyboard.press("Escape");
      await p.reload();
      await p.waitForSelector(shape);
      for (const view of ["home", "chat"]) {
        if (view === "chat") await p.click("#switch");
        await wait(200);
        const past = await p.evaluate(() => [document.documentElement.scrollWidth, ...[...document.querySelectorAll("header, #parts *, #talk > li, #dock, #foot")].filter((e) => !e.closest(".wide, pre")).map((e) => e.getBoundingClientRect().right)].filter((x) => x > 320.5));
        assert.deepEqual(past, [], `${layout} ${view}`);
      }
    }
  },
  "the empty box is as high as its line, from the start and in every text size": async (p) => {
    const fits = () => p.evaluate(() => {
      const box = document.querySelector("#say");
      return box.clientHeight >= 44 && box.scrollHeight <= box.clientHeight && box.scrollTop === 0;
    });
    await until(() => p.isVisible("#say"), "the box");
    assert.ok(await fits(), "opened");
    await p.reload();
    await p.waitForSelector("#say");
    assert.ok(await fits(), "opened again");
    for (const size of ["大", "小"]) {
      await p.click("#open-look");
      await p.click(`#sheet label:has(input[name="size"]):has-text("${size}")`);
      await p.keyboard.press("Escape");
      await until(fits, size);
    }
    await p.fill("#say", "一行\n".repeat(30));
    await p.fill("#say", "");
    assert.ok(await fits(), "emptied");
  },
  "from the home view: one line typed is one message, and the chat opens": async (p, l) => {
    await write(p, "<b>早</b>");
    await until(() => mine(l, "<b>早</b>") === 1, "sent");
    await until(async () => (await p.locator("#talk .me").count()) === 2, "shown once");
    assert.match(await talk(p), /<b>早<\/b>/);
    assert.equal(l.sends[0].session, "sample");
    assert.equal(await p.inputValue("#say"), "");
    await p.goBack(); // the phone's own back button
    assert.ok(await p.isVisible("#parts"));
  },
  "words appear as they come; stop names the answer; nothing is left over": async (p, l) => {
    await chat(p);
    l.picture({ busy: true, run: "r1", saying: "" });
    await p.waitForSelector(".dots");
    l.say("say", { run: "r1", add: "第一", anew: true });
    l.say("say", { run: "r1", add: "**第二**", anew: false });
    await until(async () => /第一第二/.test(await talk(p)), "words");
    assert.equal(await p.getAttribute("#send", "data-act"), "stop");
    await p.click("#send");
    await until(() => l.stops.length === 1, "stop");
    assert.deepEqual(l.stops, [{ run: "r1" }]);
    await until(async () => !/第一/.test(await talk(p)), "gone");
  },
  "arrived but the phone never heard: sent again with the same id, one copy": async (p, l) => {
    l.mode = "no answer";
    await write(p, "一次就好");
    await until(() => l.sends.length >= 1 && mine(l, "一次就好") === 1, "arrived");
    await wait(1500);
    assert.equal(mine(l, "一次就好"), 1);
    assert.equal(new Set(l.sends.map((s) => s.id)).size, 1);
    assert.equal((await talk(p)).split("一次就好").length, 2);
  },
  "laptop away: words wait, survive closing the page, and go once it is back": async (p, l) => {
    await chat(p);
    l.mode = "gone";
    l.cut();
    await until(async () => /連不到筆電/.test(await p.innerText("#line")), "says so");
    await write(p, "等你醒");
    await write(p, "第二句");
    await p.fill("#say", "寫到一半");
    assert.match(await talk(p), /等你醒[^]*連上筆電就送出/);
    l.mode = "ok";
    await p.goto("about:blank");
    await p.goto(p.home);
    await until(() => mine(l, "等你醒") === 1 && mine(l, "第二句") === 1, "both");
    assert.deepEqual(l.sends.map((s) => s.text), ["等你醒", "第二句"]);
    assert.equal(await p.inputValue("#say"), "寫到一半");
  },
  "an answer on a card: undo in time sends nothing": async (p, l) => {
    await p.click("article .act.main");
    await p.click("#undo-D1-1");
    await wait(4500);
    assert.equal(l.sends.length, 0);
    assert.ok(await p.isVisible("text=附圖表，多一頁（建議）"));
  },
  "an answer on a card goes out by itself, once, and the card says so": async (p, l) => {
    await p.click("article .act.main");
    await until(() => l.sends.length === 1, "sent").catch(() => {});
    await until(async () => /已經告訴總管/.test(await p.innerText("article")), "card");
    assert.deepEqual(l.sends.map((s) => s.text), ["D1-1 選 1（附圖表，多一頁）"]);
    await p.reload();
    await until(async () => /已經告訴總管/.test(await p.innerText("article").catch(() => "")), "after opening again");
    assert.equal(l.sends.length, 1);
  },
  "putting the phone away at once does not lose the answer": async (p, l) => {
    await until(() => l.streams.size === 1, "listening");
    await wait(100);
    await p.click("article .act.main");
    await hidden(p, true);
    await until(() => l.sends.length === 1, "sent on leaving");
    await until(() => l.streams.size === 0, "a hidden page holds no line");
    await hidden(p, false);
    await until(() => l.streams.size === 1, "listens again");
    await wait(4500);
    assert.equal(mine(l, "D1-1 選 1（附圖表，多一頁）"), 1);
  },
  "'not right yet' opens the chat with the exact number, ready to finish": async (p, l) => {
    await p.click("text=還不對");
    assert.equal(await p.inputValue("#say"), "W1-2 還不對，要改：");
    assert.ok(await p.isVisible("#talk"));
    assert.equal(l.sends.length, 0);
  },
  "a dropped message is said, and sending again uses a new id": async (p, l) => {
    l.mode = "dropped";
    await write(p, "掉了的");
    await p.waitForSelector("text=筆電收到後掉了");
    l.mode = "ok";
    await p.click("text=再送一次");
    await until(() => mine(l, "掉了的") === 1, "arrived");
    assert.notEqual(l.sends[0].id, l.sends[1].id);
    await until(async () => (await talk(p)).split("掉了的").length === 2, "shown once");
  },
  "a replaced conversation: nothing goes without a tap, then to the new one": async (p, l) => {
    l.mode = "moved";
    await write(p, "給舊的");
    await p.waitForSelector("text=對話換過了");
    l.mode = "ok";
    l.picture({ session: "next", messages: [] });
    await wait(300);
    assert.equal(l.sends.length, 1);
    await p.click("text=再送一次");
    await until(() => mine(l, "給舊的") === 1, "arrived");
    assert.equal(l.sends[1].session, "next");
  },
  "a brand-new conversation gets one message at a time": async (p, l) => {
    l.picture({ session: "", messages: [] });
    await wait(100);
    l.mode = "silent";
    await write(p, "一");
    await write(p, "二");
    await wait(600);
    assert.deepEqual(l.sends.map((s) => s.text), ["一"]);
    l.mode = "ok";
    l.talk.session = "s";
    l.add("me", "一", l.sends[0].id);
    await until(() => l.sends.length === 2, "the second");
    assert.equal(l.sends[1].session, "s");
  },
  "a changed mind: 'edit' brings the words back and sends nothing": async (p, l) => {
    l.mode = "refused";
    await write(p, "改我");
    await p.click("text=改一改");
    assert.equal(await p.inputValue("#say"), "改我");
    assert.doesNotMatch(await talk(p), /改我/);
  },
  "refused sign-in: nothing said stays on the phone": async (p, l) => {
    await chat(p);
    await p.fill("#say", "草稿祕密");
    await pick(p, [40, 30]);
    await p.waitForSelector("#shots img");
    await p.click("#switch");
    l.add("them", "回話祕密");
    await until(() => p.isVisible("#peek"), "news");
    l.mode = "owner";
    await p.evaluate(() => document.querySelector("#refresh").click());
    await until(async () => /只給主人看/.test(await p.innerText("body")), "says so");
    const left = await p.evaluate(() => JSON.stringify(localStorage) + document.body.textContent + document.querySelector("#say").value);
    assert.equal(await p.locator("#shots img").count(), 0);
    await until(() => p.evaluate(async () => !(await caches.has("panel-photos"))), "photos gone");
    assert.doesNotMatch(left, /草稿祕密|回話祕密|週報|D1-1/);
    assert.equal(l.streams.size, 0);
    assert.ok(!(await p.isVisible("#dock")));
  },
  "news on the home view, gone once read; reading older words keeps the place": async (p, l) => {
    await chat(p);
    await p.click("#switch");
    l.add("them", "**好了**，看一下");
    await until(async () => /總管回你了/.test(await p.innerText("#peek")), "peek");
    assert.match(await p.innerText("#peek"), /好了，看一下/);
    for (let i = 0; i < 30; i++) l.talk.messages.push({ id: `x${i}`, sent: "", who: "them", text: `第 ${i} 段`, files: 0, at: "" });
    l.picture();
    await p.click("#peek");
    await p.evaluate(() => scrollTo(0, 400));
    await wait(100);
    const top = () => p.evaluate(() => [...document.querySelectorAll("#talk > li")].find((x) => x.innerText === "第 5 段").getBoundingClientRect().top);
    const at = await top();
    l.talk.messages.unshift({ id: "old", sent: "", who: "them", text: "更早\n\n更早", files: 0, at: "" });
    l.picture();
    await wait(200);
    assert.ok(Math.abs((await top()) - at) < 2);
    assert.ok(await p.isVisible("#down"));
    await p.click("#down");
    await until(async () => !(await p.isVisible("#down")), "at the end");
    await p.click("#switch");
    assert.ok(!(await p.isVisible("#peek")));
  },
  "older words are asked for": async (p, l) => {
    l.picture({ more: true });
    await chat(p);
    await p.click("text=看更早的");
    await until(() => l.shown.at(-1) === 180, "more");
  },
  "an answer's words never become markup": async (p, l) => {
    await chat(p);
    l.add("them", '<img src=x onerror="document.title=1">\n\n[a](javascript:alert(1)) [銀行 bank.example](https://evil.example/)\n\n```\n<script>1</script>\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |');
    await until(async () => /evil/.test(await talk(p)), "shown");
    assert.equal(await p.locator("#talk img, #talk script").count(), 0);
    assert.deepEqual(await p.locator("#talk a").evaluateAll((all) => all.map((a) => a.protocol)), ["https:"]);
    assert.match(await talk(p), /（evil\.example）/);
    assert.equal(await p.locator("#talk td").count(), 2);
  },
  "wide code and long words never push the page sideways": async (p, l) => {
    await chat(p);
    l.add("them", `${"長".repeat(300)}\n\n\`\`\`\n${"x".repeat(400)}\n\`\`\`\n\nhttps://a.example/${"y".repeat(300)}\n\n|${" 很長的欄位 |".repeat(12)}`);
    l.add("me", "z".repeat(500), "q");
    await wait(300);
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 390);
  },
  "chat switched off: the old way, no row at the bottom": async (p, l) => {
    l.state.chat = false;
    await p.reload();
    await p.waitForSelector("article");
    await until(async () => !(await p.isVisible("#dock")), "no row");
    await p.click("article .act.main");
    assert.match(await p.innerText("#sheet"), /在聊天裡說這句/);
  },
};
Object.assign(cases, {
  "two open copies: neither loses nor repeats what the other did": async (p, l) => {
    await chat(p);
    const other = await p.context().newPage();
    await other.goto(p.home);
    await other.waitForSelector("article");
    await until(() => l.streams.size === 2, "both listen");
    l.mode = "gone";
    l.cut();
    await write(p, "寫在第一個");
    await write(p, "後悔的");
    await p.click("li:has-text('後悔的') >> text=收回來改");
    l.mode = "ok";
    await p.close();
    await until(() => mine(l, "寫在第一個") === 1, "the other one sends it");
    await wait(1500);
    assert.deepEqual(new Set(l.sends.map((s) => s.text)), new Set(["寫在第一個"]));
  },
  "a hidden old copy only watches: no answer undone, nothing claimed": async (p, l) => {
    const needs = l.state.needs.items;
    l.state.needs.items = [];
    const old = await p.context().newPage();
    await old.goto(p.home);
    await until(() => l.streams.size === 2, "both listen");
    await wait(200);
    await hidden(old, true); // it has never seen a card, and knows this conversation only
    l.state.needs.items = needs;
    await p.click("article .act.main");
    await until(() => l.sends.length === 1, "sent");
    await wait(300);
    assert.match(await p.innerText("article"), /已經告訴總管/);
    l.picture({ session: "next" });
    l.mode = "gone";
    l.cut();
    await write(p, "給新的那段");
    await wait(500);
    assert.ok(await p.isVisible("text=收回來改"));
    l.mode = "ok";
    await until(() => mine(l, "給新的那段") === 1, "sent later");
    assert.equal(l.sends.at(-1).session, "next");
  },
  "words from yesterday ask before they go": async (p, l) => {
    await chat(p);
    l.mode = "gone";
    l.cut();
    await write(p, "昨天的");
    await p.evaluate(() => {
      const all = JSON.parse(localStorage.getItem("panel-outbox"));
      all[0].at -= 13 * 3600_000;
      localStorage.setItem("panel-outbox", JSON.stringify(all));
    });
    l.mode = "ok";
    await p.reload(); // the address still says #chat
    await p.waitForSelector("text=寫了超過半天");
    l.picture();
    await wait(300);
    assert.equal(l.sends.length, 0);
    await p.click("text=再送一次");
    await until(() => mine(l, "昨天的") === 1, "sent after the tap");
  },
  "two answers and the phone put away at once: both go": async (p, l) => {
    await until(() => l.streams.size === 1, "listening");
    await wait(100);
    await p.click("article .act.main");
    await p.click("text=接受");
    await hidden(p, true);
    await until(() => l.sends.length === 2, "both");
    assert.deepEqual(l.sends.map((s) => s.text.slice(0, 4)), ["D1-1", "W1-2"]);
  },
  "a double tap on send does not stop the answer": async (p, l) => {
    await chat(p);
    l.picture({ busy: true, run: "r1", saying: "正在說" });
    await wait(100);
    await p.fill("#say", "還有");
    await p.dblclick("#send", { delay: 40 });
    await until(() => l.sends.length === 1, "sent");
    await wait(300);
    assert.deepEqual(l.stops, []);
  },
  "no taking back once it is handed over": async (p, l) => {
    l.mode = "hang";
    await write(p, "前一句");
    await p.click("#switch");
    await p.click("article .act.main");
    await wait(4300);
    assert.ok(await p.isVisible("#undo-D1-1"));
    l.mode = "hang";
    l.free();
    await until(() => l.sends.length === 2, "handed over");
    await until(async () => !(await p.isVisible("#undo-D1-1")), "no undo");
  },
  "a full phone: the offline copy makes room, and if that fails it says so": async (p, l) => {
    await chat(p);
    await p.evaluate(() => { Storage.prototype.setItem = () => { throw new DOMException("full", "QuotaExceededError"); }; });
    l.mode = "gone";
    l.cut();
    await write(p, "存不下");
    await until(async () => /存不下了/.test(await p.innerText("#line")), "says so");
    l.mode = "ok";
    await until(() => mine(l, "存不下") === 1, "still sent from memory");
  },
});
/** Puts pictures into the page's own picker, drawn there: a noisy one is a large file. */
const pick = (p, ...sizes) => p.evaluate(async (all) => {
  const drop = new DataTransfer();
  for (const [w, h_] of all) {
    const c = new OffscreenCanvas(w, h_);
    const pen = c.getContext("2d");
    const px = pen.createImageData(w, h_);
    for (let i = 0; i < px.data.length; i++) px.data[i] = i % 4 === 3 ? 255 : (Math.random() * 256) | 0;
    pen.putImageData(px, 0, 0);
    drop.items.add(new File([await c.convertToBlob({ type: "image/png" })], "a.png", { type: "image/png" }));
  }
  document.querySelector("#pick").files = drop.files;
  document.querySelector("#pick").dispatchEvent(new Event("change"));
}, sizes);
const size = (p, b64) => p.evaluate(async (b) => {
  const blob = new Blob([Uint8Array.from(atob(b), (c) => c.charCodeAt(0))]);
  const i = await createImageBitmap(blob);
  return [i.width, i.height, blob.size];
}, b64);

Object.assign(cases, {
  "photos: smaller, with words, shown once, and to look at": async (p, l) => {
    await pick(p, [2600, 1300], [300, 200]);
    await until(async () => (await p.locator("#shots img").count()) === 2, "chosen");
    await write(p, "看這兩張");
    await until(() => l.sends.length === 1, "sent");
    const [big, small] = await Promise.all(l.sends[0].photos.map((b) => size(p, b)));
    assert.ok(Math.max(big[0], big[1]) <= 2000 && big[2] <= 1_500_000 && Math.abs(big[0] / big[1] - 2) < 0.02, String(big));
    assert.deepEqual(small.slice(0, 2), [300, 200]);
    for (const b of l.sends[0].photos) assert.ok(b.startsWith("/9j/"));
    await until(async () => (await p.locator("#talk .bubble img").count()) === 2, "in the talk");
    assert.ok(!(await p.isVisible("#shots")));
    await p.click("#talk .shots button");
    await p.waitForSelector("#sheet img.photo");
    assert.ok(await p.evaluate(() => document.querySelector("#sheet img").naturalWidth > 0));
  },
  "a photo without words waits for the laptop, also when the page was closed": async (p, l) => {
    await chat(p);
    l.mode = "gone";
    l.cut();
    await pick(p, [400, 300]);
    await p.waitForSelector("#shots img");
    await p.click("#send");
    await p.waitForSelector("#talk .bubble img");
    l.mode = "ok";
    await p.reload();
    await until(() => l.sends.length === 1, "sent");
    assert.equal(l.sends[0].photos.length, 1);
    assert.deepEqual((await size(p, l.sends[0].photos[0])).slice(0, 2), [400, 300]);
    await until(async () => (await p.locator("#talk .bubble img").count()) === 1, "once");
  },
  "a photo that was chosen and not sent is still there; a dropped one comes back to edit": async (p, l) => {
    await chat(p);
    await pick(p, [40, 30]);
    await p.waitForSelector("#shots img");
    await wait(200);
    await p.reload();
    await p.waitForSelector("#shots img");
    l.mode = "refused";
    await p.click("#send");
    await p.click("text=改一改");
    await p.waitForSelector("#shots img");
    assert.equal(await p.locator("#talk .bubble img").count(), 0);
    l.mode = "ok";
    await p.click("#shots button");
    assert.ok(!(await p.isVisible("#shots")));
    assert.equal(await p.getAttribute("#send", "data-act"), "talk"); // nothing to send: the button is the microphone
  },
  "a photo waits for the end of the answer, and what is written after it too": async (p, l) => {
    await chat(p);
    l.picture({ busy: true, run: "r1", saying: "還在說" });
    await pick(p, [40, 30]);
    await p.waitForSelector("#shots img");
    await write(p, "看照片");
    await write(p, "後面這句");
    await p.waitForSelector("text=總管回完這句，附件就送出");
    await wait(700);
    assert.equal(l.sends.length, 0);
    l.picture({ busy: false, run: "", saying: "" });
    await until(() => l.sends.length === 2, "both");
    assert.deepEqual(l.sends.map((s) => s.text), ["看照片", "後面這句"]);
  },
  "sent again under a new id, the photo goes along": async (p, l) => {
    l.mode = "moved";
    await pick(p, [40, 30]);
    await p.waitForSelector("#shots img");
    await p.click("#send");
    await p.waitForSelector("text=再送一次");
    l.mode = "ok";
    await p.click("text=再送一次");
    await until(() => l.sends.length === 2, "again");
    assert.notEqual(l.sends[0].id, l.sends[1].id);
    assert.equal(l.sends[1].photos[0], l.sends[0].photos[0]);
  },
  "too many, or not a picture: said, and the rest stays": async (p) => {
    await pick(p, ...Array(6).fill([20, 20]));
    await until(async () => (await p.locator("#shots img").count()) === 4, "four");
    await until(async () => /最多 4 張/.test(await p.innerText("#line")), "said");
    await p.click("#shots button");
    await p.evaluate(() => {
      const drop = new DataTransfer();
      drop.items.add(new File(["<script>1</script>"], "x.png", { type: "image/png" }));
      document.querySelector("#say").dispatchEvent(new ClipboardEvent("paste", { clipboardData: drop, bubbles: true, cancelable: true }));
    });
    await until(async () => /1 張打不開/.test(await p.innerText("#line")), "said");
    assert.equal(await p.locator("#shots img").count(), 3);
  },
  "files: chosen, kept while closed, sent whole with their names, gone from the phone after": async (p, l) => {
    const put = (...files) => p.setInputFiles("#pick", files.map(([name, buffer, mimeType = "application/pdf"]) => ({ name, mimeType, buffer })));
    const chips = (where) => p.locator(`${where} .file`).allInnerTexts();
    await p.click("#add");
    const [picker] = await Promise.all([p.waitForEvent("filechooser"), p.click("#add-file")]);
    assert.equal(await p.getAttribute("#pick", "accept"), "");
    assert.ok(!(await p.isVisible("#adds")));
    const data = Buffer.from(Array.from({ length: 70_000 }, (_, i) => i % 256));
    await picker.setFiles([{ name: "週報 12%.pdf", mimeType: "application/pdf", buffer: data }]);
    await until(async () => (await chips("#shots")).length === 1, "chosen");
    await pick(p, [40, 30]);
    await shots(p, 1);
    await put(["空的.txt", Buffer.alloc(0), "text/plain"], ["太大.zip", Buffer.alloc(10_000_001)]);
    await until(async () => /1 個打不開.*1 個太大/.test(await p.innerText("#line")), "said");
    l.mode = "gone";
    l.cut();
    await write(p, "看這份");
    await p.waitForSelector("#talk .file");
    await p.reload(); // closed while the laptop was away
    await p.waitForSelector("#talk .file");
    assert.deepEqual(await chips("#talk"), ["週報 12%.pdf"]);
    l.mode = "ok";
    await until(() => l.sends.length === 1, "sent", 20_000);
    const [sent] = l.sends;
    assert.deepEqual([sent.text, sent.photos.length, sent.files.map((f) => f.name)], ["看這份", 1, ["週報 12%.pdf"]]);
    assert.ok(Buffer.from(sent.files[0].data, "base64").equals(data));
    await until(async () => (await p.locator("#talk .me .file").count()) === 1 && !(await talk(p)).includes("正在送"), "shown");
    assert.deepEqual(await chips("#talk"), ["週報 12%.pdf"]);
    assert.equal(await p.locator("#talk .shots img").count(), 1);
    await until(async () => (await kept(p)) === 1, "only the photo stays on the phone");
  },
  "files: chosen twice at once, or taken back, never more than fits": async (p, l) => {
    const names = () => p.locator("#shots .file").allInnerTexts();
    const pickTwice = () => p.evaluate(() => {
      for (const name of ["a.zip", "b.zip"]) {
        const drop = new DataTransfer();
        drop.items.add(new File([new Uint8Array(9_500_000)], name));
        document.querySelector("#say").dispatchEvent(new ClipboardEvent("paste", { clipboardData: drop, bubbles: true, cancelable: true }));
      }
    });
    await pickTwice();
    await until(async () => /1 個太大/.test(await p.innerText("#line")), "said");
    assert.equal((await names()).length, 1);
    await chat(p);
    l.picture({ busy: true, run: "r1", saying: "還在說" });
    await write(p, "等著的");
    await p.waitForSelector("#talk .file");
    await p.setInputFiles("#pick", { name: "c.zip", mimeType: "application/zip", buffer: Buffer.alloc(9_500_000) });
    await until(async () => (await names()).length === 1, "another");
    await p.click("text=收回來改");
    await until(async () => /超過 18 MB/.test(await p.innerText("#line")), "said too");
    assert.deepEqual(await names(), ["c.zip"]);
    assert.equal(await p.locator("#talk .file").count(), 1);
  },
  "files: a photo without a type is made smaller, one that cannot be drawn goes as it is, names do not pretend": async (p) => {
    await p.evaluate(async () => {
      const c = new OffscreenCanvas(3000, 1000);
      c.getContext("2d").fillRect(0, 0, 9, 9);
      const photo = await c.convertToBlob({ type: "image/jpeg" });
      const drop = new DataTransfer();
      for (const f of [new File([photo], "IMG_1.jpg"), new File([photo], "IMG.1234", { type: "binary/octet-stream" }), new File(["II*"], "a.tiff", { type: "image/tiff" }), new File(["x"], "\u202egpj.exe")]) drop.items.add(f);
      drop.setData("text/plain", "IMG_1.jpg\nIMG.1234\na.tiff\n\u202egpj.exe"); // as some file managers copy
      document.querySelector("#say").dispatchEvent(new ClipboardEvent("paste", { clipboardData: drop, bubbles: true, cancelable: true }));
    });
    await until(async () => (await p.locator("#shots li").count()) === 4, "all");
    assert.equal(await p.locator("#shots img").count(), 2);
    assert.deepEqual(await p.locator("#shots .file").allInnerTexts(), ["a.tiff", "_gpj.exe"]);
    await p.waitForSelector("#line:has-text('原樣送，連同拍攝時間和位置')"); // said once all are in
  },
  "files: the menu works from a keyboard": async (p) => {
    const at = () => p.evaluate(() => document.activeElement.id);
    await p.focus("#add");
    await p.keyboard.press("Enter");
    assert.equal(await at(), "add-photo");
    await p.keyboard.press("Escape");
    assert.equal(await at(), "add");
    assert.ok(!(await p.isVisible("#adds")));
  },
  "files: too much together is said, a chief's file is named": async (p, l) => {
    const file = (name, size) => ({ name, mimeType: "application/zip", buffer: Buffer.alloc(size, 1) });
    await p.setInputFiles("#pick", [file("a.zip", 9_500_000), file("b.zip", 9_500_000)]);
    await until(async () => /1 個太大.*一次共 18 MB/.test(await p.innerText("#line")), "said");
    assert.deepEqual(await p.locator("#shots .file").allInnerTexts(), ["a.zip"]);
    await p.click('[aria-label="拿掉 a.zip"]');
    assert.ok(!(await p.isVisible("#shots")));
    await chat(p);
    l.add("them", "做好了", "", 0, ["報告.docx"]);
    await p.waitForSelector("#talk .them .file");
    assert.match(await talk(p), /報告\.docx[^]*這裡打不開/);
  },
  "photos that the browser threw away are asked for, never sent as half a message": async (p, l) => {
    await chat(p);
    l.mode = "gone";
    l.cut();
    await pick(p, [40, 30]);
    await p.waitForSelector("#shots img");
    await write(p, "少一張");
    await p.waitForSelector("#talk .bubble img");
    await p.evaluate(() => caches.delete("panel-photos"));
    l.mode = "ok";
    await p.reload();
    await p.waitForSelector("text=附件已經不在這支手機上");
    assert.equal(l.sends.length, 0);
  },
});
/** Leaves in the phone's storage what sw.js leaves there. */
const share = (p, text, sizes, broken = 0) => p.evaluate(async ([text, sizes, broken]) => {
  const form = new FormData();
  form.append("text", text);
  for (const [w, h_] of sizes) {
    const c = new OffscreenCanvas(w, h_);
    c.getContext("2d").fillRect(0, 0, 9, 9);
    form.append("photos", new File([await c.convertToBlob()], "a.png", { type: "image/png" }));
  }
  for (let i = 0; i < broken; i++) form.append("photos", new File(["x"], "b.png", { type: "image/png" }));
  await (await caches.open("panel-shared")).put(`shared/${Math.random()}`, new Response(form));
}, [text, sizes, broken]);
const kept = (p) => p.evaluate(async () => ((await caches.has("panel-photos")) ? (await (await caches.open("panel-photos")).keys()).length : 0));
const shots = (p, n) => until(async () => (await p.locator("#shots img").count()) === n, `${n} chosen`);

Object.assign(cases, {
  "closed right after the tap on send: words and photos are both still there, once": async (p, l) => {
    await chat(p);
    await pick(p, [600, 400], [30, 20]);
    await shots(p, 2);
    await wait(300);
    await p.fill("#say", "重要的話");
    await p.evaluate(() => { document.querySelector("#send").click(); location.reload(); }).catch(() => {});
    await until(() => l.sends.length > 0, "sent");
    await wait(500);
    assert.equal(new Set(l.sends.map((s) => s.id)).size, 1);
    const [first] = l.sends;
    assert.equal(first.text, "重要的話");
    assert.deepEqual(await Promise.all(first.photos.map(async (b) => (await size(p, b))[0])), [600, 30]);
    assert.equal(await p.locator("#shots img").count(), 0);
    assert.equal(await p.inputValue("#say"), "");
  },
  "refused sign-in while photos are prepared or stored: nothing is written afterwards": async (p, l) => {
    await chat(p);
    await p.evaluate(() => {
      const put = Cache.prototype.put;
      Cache.prototype.put = async function (...a) { await new Promise((r) => setTimeout(r, 600)); return put.apply(this, a); };
    });
    await pick(p, [40, 30]);
    await shots(p, 1);
    await write(p, "祕密的話");
    pick(p, [3000, 3000], [3000, 3000]).catch(() => {});
    await p.waitForFunction(() => /準備附件/.test(document.querySelector("#line").textContent), null, { polling: 5 });
    l.mode = "owner";
    await p.evaluate(() => document.querySelector("#refresh").click());
    await until(async () => /只給主人看/.test(await p.innerText("body")), "says so");
    await wait(4000);
    assert.equal(await kept(p), 0);
    assert.doesNotMatch(await p.evaluate(() => JSON.stringify(localStorage)), /祕密的話|panel-shots/);
  },
  "a photo that cannot be read for a moment does not hold up what follows": async (p, l) => {
    await chat(p);
    await pick(p, [40, 30]);
    await shots(p, 1);
    await p.evaluate(() => {
      const read = Blob.prototype.arrayBuffer;
      let n = 0;
      Blob.prototype.arrayBuffer = function () { return n++ ? read.call(this) : Promise.reject(new Error("x")); };
    });
    await write(p, "照片");
    await write(p, "後面的字");
    await until(() => l.sends.length === 2, "both");
    assert.deepEqual(l.sends.map((s) => [s.text, s.photos?.length]), [["照片", 1], ["後面的字", undefined]]);
  },
  "sharing says what was left out": async (p) => {
    await share(p, "看", [[40, 30]], 2);
    await p.reload();
    await until(async () => /2 張打不開.*放好了/.test(await p.innerText("#line")), "said");
    await share(p, "看", Array(5).fill([40, 30]));
    await p.reload();
    await until(async () => /一次最多 4 張照片，2 張沒有加進來/.test(await p.innerText("#line")), "said");
    await shots(p, 4);
  },
  "closed while shared photos are prepared: they are still there": async (p) => {
    await share(p, "看", [[4000, 4000], [4000, 4000]]);
    await p.reload();
    await p.waitForFunction(() => /準備附件/.test(document.querySelector("#line").textContent), null, { polling: 5 });
    await p.reload();
    await shots(p, 2);
    assert.equal(await p.inputValue("#say"), "看"); // not twice
  },
  "'edit' never throws photos away to make room": async (p, l) => {
    await chat(p);
    l.mode = "refused";
    await pick(p, [40, 30], [41, 30], [42, 30]);
    await shots(p, 3);
    await write(p, "一");
    await p.waitForSelector("text=改一改");
    await pick(p, [50, 30], [51, 30]);
    await shots(p, 2);
    await p.click("text=改一改");
    await until(async () => /先送出或拿掉/.test(await p.innerText("#line")), "said");
    assert.equal(await p.locator("#talk .bubble img").count(), 3);
    await p.click("#shots button");
    await p.click("text=改一改");
    await shots(p, 4);
  },
  "photos that never get through stop after a few tries and ask; the next words go": async (p, l) => {
    await chat(p);
    await p.evaluate(() => {
      const real = window.fetch;
      window.fetch = (u, o) => (String(o?.body).includes('"photos"') ? Promise.reject(new Error("slow")) : real(u, o));
    });
    await pick(p, [40, 30]);
    await shots(p, 1);
    await write(p, "照片");
    await write(p, "後面的字");
    await p.waitForSelector("text=附件一直送不過去");
    await until(() => l.sends.length === 1, "the words");
    assert.equal(l.sends[0].text, "後面的字");
  },
  "two open copies: photos sent in one do not change when the other goes on": async (p, l) => {
    await chat(p);
    await pick(p, [40, 30]);
    await shots(p, 1);
    await wait(300);
    const q = await p.context().newPage();
    await q.goto(p.url());
    await shots(q, 1);
    l.mode = "gone";
    l.cut();
    await p.click("#send");
    await pick(q, [50, 30]);
    await shots(q, 2);
    await wait(300);
    l.mode = "ok";
    await q.close();
    await p.reload();
    await until(() => l.sends.length === 1, "sent");
    assert.deepEqual(await Promise.all(l.sends[0].photos.map(async (b) => (await size(p, b))[0])), [40]);
    await shots(p, 2);
  },
});
Object.assign(cases, {
  "two open copies: each sends the photos it shows": async (p, l) => {
    await chat(p);
    await pick(p, [40, 30], [41, 30]);
    await shots(p, 2);
    await wait(300);
    const q = await p.context().newPage();
    await q.goto(p.url());
    await shots(q, 2);
    await p.click("#shots button");
    await shots(p, 1);
    await pick(p, [99, 30]);
    await shots(p, 2);
    await wait(300);
    const wide = (s) => Promise.all(s.photos.map(async (b) => (await size(p, b))[0]));
    await q.evaluate(() => document.querySelector("#send").click());
    await until(() => l.sends.length === 1, "the first");
    assert.deepEqual(await wide(l.sends[0]), [40, 41]);
    await p.evaluate(() => document.querySelector("#send").click());
    // Either copy may hand a message over, also both: the id makes it one.
    const second = () => l.sends.find((s) => s.id !== l.sends[0].id);
    await until(second, "the second");
    assert.deepEqual(await wide(second()), [41, 99]);
    await wait(300);
    assert.equal(l.talk.messages.filter((m) => m.photos).length, 2);
    await q.close();
  },
  "an upload that takes the whole connection down is not repeated for ever": async (p, l) => {
    await chat(p);
    let [tries, asked] = [0, 0];
    p.on("request", (r) => r.url().endsWith("/send") && asked++);
    const serve = l.serve.bind(l);
    l.serve = (q, r) => {
      if (!q.url.endsWith("/send")) return serve(q, r);
      tries++;
      l.cut();
      q.socket.destroy();
    };
    await pick(p, [40, 30]);
    await shots(p, 1);
    await p.click("#send");
    await p.waitForSelector("text=附件一直送不過去");
    await wait(1500);
    assert.equal(asked, 4);
    // The browser itself repeats a request once for each open connection that broke, and
    // how many it holds open depends on how many files the page has.
    assert.ok(tries <= 4 + 6, String(tries));
  },
  "refused sign-in while a message comes back to edit: nothing is written": async (p, l) => {
    await chat(p);
    l.mode = "refused";
    await pick(p, [40, 30]);
    await shots(p, 1);
    await write(p, "祕密的話");
    await p.waitForSelector("text=改一改");
    await p.reload();
    await p.waitForSelector("text=改一改");
    await p.evaluate(() => {
      const keys = Cache.prototype.keys;
      Cache.prototype.keys = async function (...a) { await new Promise((r) => setTimeout(r, 800)); return keys.apply(this, a); };
    });
    await p.click("text=改一改");
    l.mode = "owner";
    await p.evaluate(() => document.querySelector("#refresh").click());
    await until(async () => /只給主人看/.test(await p.innerText("body")), "says so");
    await wait(2500);
    assert.equal(await kept(p), 0);
    assert.doesNotMatch(await p.evaluate(() => JSON.stringify(localStorage)), /祕密的話|panel-shots/);
  },
  "two shares at once: what was left out of the first is still said; an unreadable one too": async (p) => {
    await share(p, "一", Array(5).fill([40, 30]));
    await share(p, "二", []);
    await p.evaluate(async () => (await caches.open("panel-shared")).put("shared/x", new Response("x", { headers: { "Content-Type": "multipart/form-data; boundary=y" } })));
    await p.reload();
    await until(async () => /1 張沒有加進來.*放好了/.test(await p.innerText("#line")) && /讀不出來/.test(await p.innerText("#line")), "all said");
    assert.equal(await p.evaluate(async () => (await (await caches.open("panel-shared")).keys()).length), 0);
  },
  "a second share during the first, and photos added while others are prepared": async (p) => {
    await share(p, "第一", [[3000, 3000]]);
    await p.reload();
    await p.waitForFunction(() => /準備附件/.test(document.querySelector("#line").textContent), null, { polling: 5 });
    await share(p, "第二", [[40, 30]]);
    await shots(p, 2);
    assert.equal(await p.inputValue("#say"), "第一\n第二");
    await Promise.all([pick(p, [2500, 2500], [41, 30]), pick(p, [2500, 2500], [42, 30])]);
    await until(async () => /2 張沒有加進來/.test(await p.innerText("#line")), "said");
    await shots(p, 4);
  },
});
const act = (p, what) => p.waitForSelector(`#send[data-act="${what}"]:not([disabled])`);
Object.assign(cases, {
  "spoken: the words come into the box, to look at before they go": async (p, l) => {
    await chat(p);
    await act(p, "talk");
    await p.click("#send");
    await act(p, "heard");
    assert.ok(!(await p.isVisible("#say")));
    await until(async () => (await p.innerText("#ear-line")) === "0:01", "the time runs");
    await wait(1000);
    await p.click("#send");
    await until(async () => (await p.inputValue("#say")) === "改成長條圖", "the words");
    const [s] = l.heard;
    assert.ok(s.length > 1.5 * 8000 && s.length < 4 * 8000, String(s.length));
    assert.ok(new Set(s).size > 10); // sound, not silence
    assert.equal(l.sends.length, 0);
    assert.ok(await p.isVisible("#say"));
    await p.click("#send");
    await until(() => l.sends[0]?.text === "改成長條圖", "sent by the tap");
  },
  "spoken and sent without a look, only when that is chosen": async (p, l) => {
    await p.click("#open-look");
    await p.click('[role="switch"][aria-label="說完直接送出，不先看文字"]');
    await p.keyboard.press("Escape");
    await p.click("#send");
    await act(p, "heard");
    await wait(1200); // the stand-in microphone beeps once a second
    await p.click("#send");
    await until(() => l.sends[0]?.text === "改成長條圖", "sent");
  },
  "a recording that was not understood can be tried again or thrown away": async (p, l) => {
    l.words = "";
    await p.click("#send");
    await act(p, "heard");
    await wait(1200); // the stand-in microphone beeps once a second
    await p.click("#send");
    await act(p, "again");
    assert.match(await p.innerText("#line"), /沒聽出內容/);
    l.words = "第二次";
    await p.click("#send");
    await until(async () => (await p.inputValue("#say")) === "第二次", "the words");
    assert.deepEqual(l.heard[0], l.heard[1]);
    await p.fill("#say", "");
    await p.click("#send");
    await act(p, "heard");
    await p.click("#ear-off");
    await act(p, "talk");
    await wait(400);
    assert.equal(l.heard.length, 2);
  },
  "the microphone is off after every way to end": async (p) => {
    await p.evaluate(() => {
      const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      window.tracks = [];
      navigator.mediaDevices.getUserMedia = async (c) => { const s = await real(c); window.tracks.push(...s.getTracks()); return s; };
    });
    const open = () => p.evaluate(() => window.tracks.filter((t) => t.readyState === "live").length);
    for (const end of [() => p.click("#send"), () => p.click("#ear-off"), () => hidden(p, true)]) {
      await p.click("#send");
      await act(p, "heard");
      assert.equal(await open(), 1);
      await wait(1200); // the stand-in microphone beeps once a second
      await end();
      await until(async () => (await open()) === 0, "off");
      await until(() => p.isHidden("#ear"), "done");
      await hidden(p, false);
      await p.fill("#say", "");
      await act(p, "talk");
    }
    await p.evaluate(() => { // closed while the phone still asks whether it may
      const real = navigator.mediaDevices.getUserMedia;
      navigator.mediaDevices.getUserMedia = async (c) => { await new Promise((r) => setTimeout(r, 500)); return real(c); };
    });
    await p.click("#send");
    await p.click("#ear-off");
    await wait(1200);
    assert.equal(await open(), 0);
    assert.ok(await p.isHidden("#ear"));
  },
  "no permission, silence, and a refused sign-in while listening": async (p, l) => {
    await p.evaluate(() => {
      window.real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException("no", "NotAllowedError"));
    });
    await p.click("#send");
    await until(async () => /不能用麥克風/.test(await p.innerText("#line")), "said");
    await p.evaluate(() => { navigator.mediaDevices.getUserMedia = async (c) => { const s = await window.real(c); s.getTracks().forEach((t) => (t.enabled = false)); return s; }; });
    await act(p, "talk");
    await p.click("#send");
    await act(p, "heard");
    await wait(1200); // the stand-in microphone beeps once a second
    await p.click("#send");
    await until(async () => /沒聽到聲音/.test(await p.innerText("#line")), "said");
    assert.equal(l.heard.length, 0);
    await p.evaluate(() => { navigator.mediaDevices.getUserMedia = window.real; });
    await p.click("#send");
    await act(p, "heard");
    await wait(1200); // the stand-in microphone beeps once a second
    l.mode = "owner";
    await p.click("#send");
    await until(async () => /只給主人看/.test(await p.innerText("body")), "says so");
    assert.ok(await p.isHidden("#dock"));
  },
  "the laptop goes away while listening: the recording stays, and goes once it is back": async (p, l) => {
    await p.click("#send");
    await act(p, "heard");
    await wait(1200); // the stand-in microphone beeps once a second
    l.mode = "gone";
    l.cut();
    await p.click("#send");
    await act(p, "again");
    l.mode = "ok";
    await p.click("#send");
    await until(async () => (await p.inputValue("#say")) === "改成長條圖", "the words");
  },
  "put away while the phone still opens the microphone: nothing is recorded": async (p) => {
    await p.evaluate(() => {
      const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      window.tracks = [];
      navigator.mediaDevices.getUserMedia = async (c) => { await new Promise((r) => setTimeout(r, 400)); const s = await real(c); window.tracks.push(...s.getTracks()); return s; };
    });
    await act(p, "talk");
    await p.click("#send");
    await hidden(p, true);
    await wait(1000);
    assert.deepEqual(await p.evaluate(() => window.tracks.map((t) => t.readyState)), ["ended"]);
    await hidden(p, false);
    await act(p, "talk");
  },
  "switched off on the laptop while listening: the microphone goes off": async (p, l) => {
    await p.evaluate(() => {
      const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = async (c) => (window.got = await real(c));
    });
    await act(p, "talk");
    await p.click("#send");
    await act(p, "heard");
    l.state.chat = l.state.voice = false;
    l.state.at = new Date().toISOString();
    await p.evaluate(() => document.querySelector("#refresh").click());
    await until(() => p.evaluate(() => window.got.getTracks()[0].readyState === "ended"), "off");
  },
  "a double tap on send does not open the microphone": async (p, l) => {
    await chat(p);
    await p.fill("#say", "嗨");
    await p.evaluate(() => { const b = document.querySelector("#send"); b.click(); b.click(); });
    await wait(300);
    await p.evaluate(() => document.querySelector("#send").click());
    await wait(500);
    assert.ok(await p.isHidden("#ear"));
    assert.equal(l.sends.length, 1);
    await act(p, "talk");
  },
  "without a look goes only what the owner ended, and nothing else with it": async (p, l) => {
    await p.click("#open-look");
    await p.click('[role="switch"][aria-label="說完直接送出，不先看文字"]');
    await p.keyboard.press("Escape");
    await act(p, "talk");
    await p.click("#send");
    await act(p, "heard");
    await wait(1200); // the stand-in microphone beeps once a second
    await hidden(p, true);
    await wait(400);
    await hidden(p, false);
    await until(async () => (await p.inputValue("#say")) === "改成長條圖", "waits in the box");
    await wait(400);
    assert.equal(l.sends.length, 0);
    await p.fill("#say", "");
    await act(p, "talk");
    await p.click("#send");
    await act(p, "heard");
    await wait(1200); // the stand-in microphone beeps once a second
    await p.evaluate(() => { document.querySelector("#say").value = "別的草稿"; });
    await p.click("#send");
    await until(async () => (await p.inputValue("#say")) === "別的草稿\n改成長條圖", "both in the box");
    await wait(300);
    assert.equal(l.sends.length, 0);
  },
  "answers are read aloud: only new ones, only when chosen, and they stop at once": async (p, l) => {
    const r = await reader(p);
    l.add("them", "沒開就不唸。");
    await wait(300);
    await r.choose("都唸");
    l.add("them", "第一句。第二句。");
    await r.is("第一句。", "第二句。");
    await p.click("#quiet");
    assert.ok(await p.isHidden("#quiet"));
    l.picture(); // the same picture again
    l.add("them", "收起來就停。");
    await r.is("收起來就停。");
    await hidden(p, true);
    assert.ok(await p.isHidden("#quiet"));
    l.add("them", "收起時說的不唸。");
    await hidden(p, false);
    await until(async () => /收起時說的/.test(await talk(p)), "shown");
    await wait(300);
    await r.is();
    await r.choose("我用說的才唸");
    await write(p, "打字");
    l.add("them", "打字的不唸。");
    await wait(300);
    await r.is();
    const say = async () => {
      await act(p, "talk");
      await p.click("#send");
      await act(p, "heard");
      await wait(1200);
    };
    await say();
    await p.click("#send");
    await until(async () => (await p.inputValue("#say")) === "改成長條圖", "the words");
    await p.click("#send");
    await until(() => mine(l, "改成長條圖") === 1, "sent");
    l.add("them", "說的才唸。");
    await r.is("說的才唸。");
    await say(); // the phone must not hear itself
    assert.ok(await p.isHidden("#quiet"));
    l.add("them", "等麥克風關了再唸。");
    await wait(300);
    await r.is();
    await p.click("#ear-off");
    await r.is("等麥克風關了再唸。");
    l.picture({ busy: true, run: "r1", saying: "說到一半" });
    await act(p, "stop");
    await wait(700);
    await p.click("#send");
    l.add("them", "說到一半");
    await until(async () => /說到一半/.test(await talk(p)), "shown");
    await wait(300);
    await r.is(); // stopped: the rest is not read
    await p.click("#switch"); // home
    await p.click("article button.act >> nth=0"); // an answer on a card is not spoken
    assert.ok(await p.isHidden("#quiet"));
    l.add("them", "按的不唸。");
    await wait(300);
    await r.is();
  },
  "reading aloud does not get stuck on a phone that says nothing back": async (p, l) => {
    const r = await reader(p);
    await r.choose("都唸");
    await p.reload(); // not tapped yet
    await p.waitForSelector("#say");
    await wait(500); // connected
    l.add("them", "還沒碰過。");
    await until(async () => /開始唸/.test(await p.innerText("#line")), "asked");
    await r.is();
    await p.click('#quiet:has-text("開始唸")');
    await r.is("還沒碰過。");
    await until(async () => (await p.textContent("#quiet")) === "停止唸", "a button to stop");
    await until(() => p.isHidden("#quiet"), "done");
    await wait(14_000); // the time limit of what was read must be gone with it
    assert.ok(!/沒唸出來/.test(await p.innerText("#line")));
    l.add("them", "不用再碰。");
    await r.is("不用再碰。");
    await until(() => p.isHidden("#quiet"), "done");
    await p.evaluate(() => { window.mute = true; }); // neither speaks nor reports
    l.add("them", "卡住。");
    await until(() => p.isVisible("#quiet"), "reading");
    await until(async () => /剛才沒唸出來/.test(await p.innerText("#line")), "noticed", 16_000);
    assert.ok(await p.isHidden("#quiet"));
    await p.evaluate(() => { window.mute = false; });
    await p.mouse.click(5, 5);
    l.add("them", "又好了。");
    await r.is("又好了。");
    await until(() => p.isHidden("#quiet"), "done");
    await p.evaluate(() => { window.voices = []; setTimeout(() => { window.voices = undefined; }, 600); });
    l.add("them", "聲音晚一點才有。");
    await r.is("聲音晚一點才有。");
    await until(() => p.isHidden("#quiet"), "done");
    await p.evaluate(() => { window.voices = [{ lang: "zh-TW", localService: false }]; });
    l.add("them", "這句會離開手機。");
    await until(async () => /沒有自己的中文聲音/.test(await p.innerText("#line")), "said");
    await r.is();
  },
  "no recognizer on the laptop: no microphone button": async (p, l) => {
    l.state.voice = false;
    await p.reload();
    await p.waitForSelector("article");
    await until(async () => (await p.getAttribute("#send", "data-act")) === "send", "no microphone"); // the kept copy may show first
    assert.ok(await p.isDisabled("#send"));
  },
});
const sharing = {
  "a new version that waits for the text box does not cut off a recording": async (p) => {
    await p.evaluate(() => navigator.serviceWorker.ready.then((r) => r.active.state === "activated" || new Promise((ok) => r.active.addEventListener("statechange", ok, { once: true }))));
    await p.reload();
    await p.waitForFunction(() => navigator.serviceWorker.controller);
    await act(p, "talk");
    await p.focus("#say");
    await p.evaluate(() => { window.same = true; navigator.serviceWorker.dispatchEvent(new Event("controllerchange")); });
    await p.evaluate(() => document.querySelector("#send").click());
    await act(p, "heard");
    await wait(1500);
    assert.equal(await p.evaluate(() => window.same), true);
    await p.click("#send");
    await until(async () => (await p.inputValue("#say")) === "改成長條圖" && !(await p.evaluate(() => window.same).catch(() => true)) /* in the middle of it */, "then the new version, with the words");
  },
  "a new version waits until the recording has become words": async (p) => {
    await p.evaluate(() => navigator.serviceWorker.ready.then((r) => r.active.state === "activated" || new Promise((ok) => r.active.addEventListener("statechange", ok, { once: true }))));
    await p.reload();
    await p.waitForFunction(() => navigator.serviceWorker.controller);
    await act(p, "talk");
    await p.click("#send");
    await act(p, "heard");
    await p.evaluate(() => { window.same = true; navigator.serviceWorker.dispatchEvent(new Event("controllerchange")); });
    await wait(1500);
    assert.equal(await p.evaluate(() => window.same), true);
    await p.click("#send");
    await until(async () => (await p.inputValue("#say")) === "改成長條圖" && !(await p.evaluate(() => window.same).catch(() => true)) /* in the middle of it */, "then the new version, with the words");
  },
  "shared from another app: waits in the box, once, and sends nothing": async (p, l) => {
    await p.evaluate(() => navigator.serviceWorker.ready.then((r) => r.active.state === "activated" || new Promise((ok) => r.active.addEventListener("statechange", ok, { once: true }))));
    await p.reload();
    await p.waitForFunction(() => navigator.serviceWorker.controller);
    await p.evaluate(async () => {
      const form = document.createElement("form");
      Object.assign(form, { method: "post", action: "share", enctype: "multipart/form-data" });
      const field = (name, value) => { const i = document.createElement("input"); i.name = name; i.value = value; form.append(i); };
      field("title", "一篇文章");
      field("text", "一篇文章 https://a.example/x");
      field("url", "https://a.example/x");
      const c = new OffscreenCanvas(50, 40);
      c.getContext("2d").fillRect(0, 0, 9, 9);
      const drop = new DataTransfer();
      drop.items.add(new File([await c.convertToBlob({ type: "image/png" })], "a.png", { type: "image/png" }));
      const f = document.createElement("input");
      Object.assign(f, { type: "file", name: "photos", files: drop.files });
      form.append(f);
      document.body.append(form);
      form.submit();
    }).catch(() => {});
    await p.waitForSelector("#shots img");
    assert.ok(await p.isVisible("#talk"));
    assert.equal(await p.inputValue("#say"), "一篇文章 https://a.example/x");
    assert.equal(l.sends.length, 0);
    await wait(300);
    await p.reload();
    await p.waitForSelector("#shots img");
    assert.equal(await p.inputValue("#say"), "一篇文章 https://a.example/x");
    await p.click("#send");
    await until(() => l.sends.length === 1, "sent by the tap");
    assert.equal(l.sends[0].photos.length, 1);
  },
};
const desktop = {
  "a computer: Enter sends, but not the Enter that picks a Chinese word": async (p, l) => {
    await p.fill("#say", "你好");
    await p.evaluate(() => document.querySelector("#say").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", isComposing: true, bubbles: true, cancelable: true })));
    await wait(200);
    assert.equal(l.sends.length, 0);
    await p.press("#say", "Shift+Enter");
    assert.equal(await p.inputValue("#say"), "你好\n");
    await p.press("#say", "Enter");
    await until(() => mine(l, "你好") === 1, "sent");
  },
};

const rows = (p) => p.$$eval("#talk > li:not(.break)", (all) => all.map((x) => x.innerText.trim().replace(/\s+/g, " ")));
const aimed = (p) => p.textContent("#aim-to");
const carded = {
  "where a sentence goes is shown before it goes out, and one tap changes it": async (p, l) => {
    await until(async () => (await aimed(p)) === "歸到：日常", "nothing said: the space");
    await p.fill("#say", "印表機又不動了");
    assert.equal(await aimed(p), "歸到：修好印表機");
    await p.click("#aim-off");
    assert.equal(await aimed(p), "歸到：日常");
    await p.click("#aim-to");
    await p.click('#sheet button:has-text("修好印表機")');
    assert.equal(await aimed(p), "歸到：修好印表機");
    assert.equal(await p.inputValue("#say"), "印表機又不動了");
    await p.click("#send");
    await until(() => l.sends.length === 1, "sent");
    assert.deepEqual([l.sends[0].card, l.sends[0].session], ["C1226-2", ""]);
    await until(async () => (await rows(p)).join("|").endsWith("修好印表機|印表機又不動了"), "under its name");
    assert.equal(await aimed(p), "歸到：修好印表機"); // what follows is about the same
    await write(p, "發票寄到了");
    await until(() => l.sends[1]?.card === "C1226-1", "another thing by its words");
    await p.fill("#say", "嗯");
    l.addTo("C1226-2", "them", "師傅說明天來"); // while the owner writes: it does not move
    await until(async () => (await talk(p)).includes("師傅"), "shown");
    assert.equal(await aimed(p), "歸到：整理發票");
    await p.click("#send");
    await until(() => l.sends[2]?.card === "C1226-1", "and it stays there");
    assert.equal(l.sends[2].session, "s-C1226-1");
    await p.click("#aim-off");
    await write(p, "天氣如何");
    await until(() => mine(l, "天氣如何") === 1, "the everyday chat");
    assert.equal(l.sends[3].card, undefined);
  },
  "one chat: what was said about each thing stands in its place by time": async (p, l) => {
    const min = (n) => new Date(Date.now() - n * 60_000);
    l.addTo("C1226-1", "me", "第二句", "", min(50));
    l.addTo("C1226-2", "me", "第三句", "", min(49));
    l.addTo("C1226-1", "them", "第四句", "", min(48));
    await until(async () => (await rows(p)).length === 8, "all there");
    assert.deepEqual((await rows(p)).slice(2), ["整理發票", "第二句", "修好印表機", "第三句", "整理發票", "第四句"]);
    l.add("them", "第五句");
    await until(async () => (await rows(p)).slice(-2).join() === "日常,第五句", "back to everyday");
    await p.reload(); // all of it from the copy on the phone, with the laptop gone
    l.mode = "gone";
    l.cut();
    await p.reload();
    await p.waitForSelector("#talk .them");
    await until(async () => (await rows(p)).join().includes("第二句,修好印表機,第三句"), "offline");
  },
  "two answers at once: each grows in its own place, and one stops alone": async (p, l) => {
    l.addTo("C1226-1", "me", "甲");
    l.addTo("C1226-2", "me", "乙");
    for (const [card, run, add] of [["C1226-1", "r1", "關於發票"], ["C1226-2", "r2", "關於印表機"], ["C1226-1", "r1", "，好了"]]) l.say("say", { card, run, add, anew: add.startsWith("關於") });
    await until(async () => (await talk(p)).includes("關於發票，好了") && (await talk(p)).includes("關於印表機"), "both");
    await p.click('#talk button:has-text("停止這個回覆")'); // the other than the one being talked about
    await until(() => l.stops.length === 1, "stopped");
    const left = l.stops[0].card === "C1226-1" ? "C1226-2" : "C1226-1";
    assert.equal(await p.getAttribute("#send", "data-act"), "stop");
    await p.click("#send");
    await until(() => l.stops.length === 2, "the other too");
    assert.equal(l.stops[1].card, left);
  },
  "a project has its own chat; something new there is seen from the other side": async (p, l) => {
    assert.equal(await p.locator("#spaces .news").count(), 0);
    l.addTo("C1226-3", "them", "山腳那間還有房");
    await p.waitForSelector("#spaces .news");
    assert.ok(!(await talk(p)).includes("山腳"));
    await p.click("#switch");
    await p.waitForSelector("#peek:has-text('山腳那間還有房')");
    await p.click("#peek"); // right to where it was said
    await until(async () => (await rows(p)).join() === "訂民宿,山腳那間還有房", "only this project");
    await until(async () => (await p.locator("#spaces .news").count()) === 0, "seen");
    assert.equal(await aimed(p), "歸到：訂民宿"); // "yes" would be an answer to that
    await p.click("#aim-off");
    assert.equal(await aimed(p), "歸到：旅行");
    await write(p, "預算三千");
    await until(() => l.sends[0]?.card === "S1", "the project's own");
    await p.reload();
    await p.waitForSelector("#talk .them");
    assert.equal(await p.textContent('#spaces [aria-pressed="true"]'), "旅行"); // where the owner was
    l.state.spaces.items = []; // closed on the laptop: nothing said there is lost
    await p.click("#refresh");
    await until(async () => (await talk(p)).includes("預算三千") && (await talk(p)).includes("好，我會放三塊"), "in everyday");
  },
  "a card opens from its name, and from it the talk": async (p, l) => {
    l.addTo("C1226-2", "them", "換了墨水");
    await p.click('.matter button:has-text("修好印表機")');
    const words = await p.innerText("#sheet");
    for (const x of ["還是卡紙", "約師傅，輪到你", "12-26 先換墨水"]) assert.ok(words.includes(x), x);
    await p.click("#close-sheet");
    await p.click("#switch");
    await p.click("#task-C1226-1");
    await p.click("#talk-about");
    assert.equal(await aimed(p), "歸到：整理發票");
    l.state.promises.items = [l.state.promises.items[0]];
    await p.click("#refresh");
    await wait(300);
    await p.click('.matter button:has-text("修好印表機")');
    await p.waitForSelector("#sheet:has-text('已經不在清單上')");
  },
  "questions about a card come one at a time, and the answer goes to its conversation": async (p, l) => {
    const ask = (id, text) => ({ kind: "decision", id, text, options: ["甲", "乙"], recommend: 1, untrusted: false, card: "C1226-2" });
    l.state.needs.items.push(ask("D7-1", "換哪一台？"), ask("D7-2", "什麼時候送？"));
    await p.click("#refresh");
    l.addTo("C1226-2", "them", "有兩題要你選");
    await p.click('.matter button:has-text("修好印表機")');
    await p.waitForSelector("#card-ask:has-text('換哪一台？')");
    assert.ok(!(await p.innerText("#card-ask")).includes("什麼時候送"));
    assert.ok((await p.innerText("#card-ask")).includes("還有 1 題"));
    await p.focus('#card-ask button:has-text("乙")');
    l.state.needs.items.push(ask("D7-3", "誰去送？"));
    await p.evaluate(() => document.querySelector("#refresh").click());
    await p.waitForSelector("#card-ask:has-text('還有 2 題')");
    assert.equal(await p.evaluate(() => document.activeElement.textContent), "乙"); // not another answer
    await p.click('#card-ask button:has-text("乙")');
    await p.waitForSelector("#card-ask:has-text('什麼時候送？')");
    assert.ok((await p.innerText("#card-ask")).includes("你選了「乙」"));
    await until(() => l.sends.length === 1, "sent after the moment to undo", 8000);
    assert.deepEqual([l.sends[0].card, l.sends[0].text], ["C1226-2", "D7-1 選 2（乙）"]);
    await p.click("#card-story summary");
    const story = await p.innerText("#card-story");
    for (const x of ["還是卡紙 C1226-2", "開始", "回答 4 次", "5.2 萬"]) assert.ok(story.includes(x), x);
  },
  "a finished thing still has its question and its story": async (p, l) => {
    l.addTo("C1226-2", "them", "修好了");
    l.state.promises.items = l.state.promises.items.filter((t) => t.id !== "C1226-2");
    l.state.needs.items.push({ kind: "decision", id: "D7-1", text: "舊的那台要丟嗎？", options: ["丟", "留"], recommend: 1, untrusted: false, card: "C1226-2" });
    l.noCard = true;
    await p.click("#refresh");
    await p.click('.matter button:has-text("修好印表機")');
    await p.waitForSelector("#card-ask:has-text('舊的那台要丟嗎？')");
    await p.waitForSelector("#card-story:has-text('現在讀不到')");
    l.noCard = false;
    await p.evaluate(() => document.querySelector("#refresh").click());
    await p.waitForSelector("#card-story:has-text('回答 4 次')");
    assert.ok((await p.innerText("#sheet")).includes("已經不在清單上"));
  },
  "find: what was decided and talked about is there before anything is asked, and leads back": async (p, l) => {
    l.addTo("C1226-2", "me", "印表機又卡紙", "", new Date(Date.now() - 86400_000));
    for (let i = 0; i < 30; i++) l.addTo("C1226-2", i % 2 ? "me" : "them", `第 ${i} 句`);
    await p.waitForSelector("#talk :text('第 29 句')");
    await p.click("#open-find");
    await p.waitForSelector("#found :text('先換墨水')");
    await p.click('#found button:has-text("印表機又卡紙")');
    await p.waitForSelector("#talk .hit:has-text('印表機又卡紙')");
    assert.equal(await p.locator("#sheet[open]").count(), 0);
    const box = await p.locator("#talk .hit").boundingBox();
    assert.ok(box.y > 0 && box.y < 844, "on the screen");
  },
  "find: what the chief made opens in the chat and from the list, by space": async (p, l) => {
    const sheet = { file: "artifact_managed_media_1", name: "民宿 <b>比較</b>.xlsx", size: 18400, image: false };
    const picture = { file: "artifact_managed_image_1", name: "圖.png", size: 900, image: true };
    l.addTo("C1226-3", "them", "做好了");
    const made = l.about["C1226-3"].messages.at(-1);
    Object.assign(made, { files: 1, photos: 1, given: [sheet, picture, { file: "", name: "頁面.html", size: 0, image: false }], text: "做好了\nMEDIA:/home/x/民宿.xlsx" });
    l.say("talk", l.about["C1226-3"]);
    await p.click('#spaces button:has-text("旅行")');
    await p.waitForSelector("#talk a.file:has-text('打開 民宿 <b>比較</b>.xlsx，19 KB')");
    assert.ok(!(await p.innerText("#talk")).includes("這裡打不開"));
    assert.ok(!(await p.innerText("#talk")).includes("MEDIA"));
    await p.waitForSelector("#talk .file:has-text('頁面.html（送不過來')");
    const [got] = await Promise.all([p.waitForEvent("download"), p.click("#talk a.file")]);
    assert.ok(got.suggestedFilename().endsWith("xlsx"));
    await until(() => l.opened.includes("?card=C1226-3&id=artifact_managed_image_1"), "the picture is asked for");
    await p.click("#talk .picture");
    await p.waitForSelector("#sheet .photo");
    await p.waitForSelector("#sheet a.file:has-text('圖.png')");
    await p.click("#close-sheet");
    const at = made.at;
    const place = { card: "C1226-3", space: "S1", title: "訂民宿", id: made.id, session: "s9", at };
    l.listed = { items: [{ ...place, who: "them", file: sheet }, { ...place, card: "", space: "", title: "", id: "u1", who: "me", file: { name: "合約.pdf" } }], more: false };
    await p.click("#open-find");
    await p.click("#sheet button:text-is('檔案')");
    await p.waitForSelector("#files :text('合約.pdf')");
    await p.click("#files .act:text-is('旅行')");
    assert.equal(await p.locator("#files li").count(), 1);
    assert.equal(await p.locator("#files a.file").count(), 1);
    await p.click("#files .what");
    await p.waitForSelector("#talk .hit:has-text('做好了')");
    l.listed.items = [{ ...place, who: "them", file: picture }, { ...place, id: "", at: "", who: "them", file: { ...sheet, name: "片.mp4" } }];
    await p.click("#open-find");
    await p.click("#sheet button:text-is('檔案')");
    await p.click("#files .picture");
    await p.click("#sheet button:text-is('回到檔案')");
    await p.waitForSelector("#files a.file:has-text('片.mp4')");
  },
  "pin: a tap on one paragraph pins or copies just that; it is found again and taken down": async (p, l) => {
    l.state.pins = { ok: true, more: 0, items: [] };
    l.addTo("C1226-1", "them", "看完了。\n\n- 一共 **14 張**\n- 兩張看不清楚");
    await p.click("#talk .them li:has-text('14 張')");
    await p.waitForSelector("#talk .touch >> text=複製");
    assert.equal(await p.locator("#talk .piece").count(), 1);
    await p.click("#talk .touch button:text-is('釘住')");
    await p.waitForSelector("#talk .touch:has-text('釘住了')");
    const { id, said, session, ...what } = l.pins[0];
    assert.deepEqual(what, { op: "pin", card: "C1226-1", message: l.about["C1226-1"].messages.at(-1).id, who: "them", text: "一共 14 張" });
    assert.match(id, /^[0-9a-f]{32}$/);
    await p.click("#talk .them li:has-text('看不清楚')"); // another piece: the buttons are about that one
    assert.equal(await p.locator("#talk .touch").count(), 1);
    await p.click("#talk .them li:has-text('14 張')");
    await p.waitForSelector("#talk .touch button:text-is('拿下')");
    await p.click("#talk .them li:has-text('14 張')"); // the same again: away
    assert.equal(await p.locator("#talk .touch, #talk .piece").count(), 0);
    await p.click("#open-find");
    await p.click("#found .pinned .what:has-text('一共 14 張')");
    await p.waitForSelector("#talk .hit:has-text('14 張')");
    await p.click("#open-find");
    await p.click("#found .pinned .down");
    await p.waitForSelector("#found .pinned:has-text('拿下了')");
    assert.deepEqual(l.pins.at(-1), { op: "unpin", id });
  },
  "kept: what the chief remembers is looked at by space, moved, removed and brought back": async (p, l) => {
    const topics = ["家裡", "專案：春天的旅行"];
    let all = [
      { name: "路由器", text: "ASUS <b>BE92U</b>", topic: "家裡", date: "2026-12-26", also: ["wifi"] },
      { name: "車站", text: "走路 10 分鐘", topic: "專案：春天的旅行", date: "", also: [] },
    ];
    const first = all;
    l.kept = ({ op, name, topic }) => {
      if (op === "remove") all = all.filter((f) => f.name !== name);
      if (op === "undo") all = first;
      if (op === "move") all = all.map((f) => (f.name === name ? { ...f, topic } : f));
      return { facts: all, topics };
    };
    await p.click("#open-find");
    await p.click("#sheet button:has-text('總管記住的事')");
    await p.waitForSelector("#kept :text('ASUS <b>BE92U</b>')");
    await p.click("#kept .act:text-is('春天的旅行')");
    assert.equal(await p.locator("#kept .what").count(), 1);
    await p.click("#kept .act:text-is('全部')");
    await p.click("#kept .what:has-text('路由器')");
    await p.click("#kept .act:text-is('專案：春天的旅行')");
    await p.waitForSelector("#kept [role=status]:has-text('換到「專案：春天的旅行」了')");
    assert.deepEqual(l.facts.at(-1), { op: "move", name: "路由器", seen: { topic: "家裡", text: "ASUS <b>BE92U</b>" }, topic: "專案：春天的旅行" });
    await p.click("#kept .what:has-text('路由器')");
    await p.click("#kept .act:text-is('刪掉')");
    await p.click("#kept .act:text-is('復原')");
    await p.waitForSelector("#kept .what:has-text('路由器')");
    assert.deepEqual(l.facts.at(-1), { op: "undo", name: "路由器", seen: null });
    // Taking back the first thing it wrote down removes it: said, and one tap brings it back.
    l.kept = () => ({ facts: first.slice(1), topics });
    await p.click("#kept .what:has-text('路由器')");
    await p.click("#kept .act:text-is('回到上一次')");
    await p.waitForSelector("#kept:has-text('刪掉了「路由器」')");
    l.kept = () => ({ facts: first, topics });
    await p.click("#kept .act:text-is('復原')");
    // The chief wrote something else meanwhile: that is shown, and nothing is changed.
    l.kept = ({ op }) => (op ? { why: "changed" } : { facts: [{ ...first[0], text: "新的路由器" }], topics });
    await p.click("#kept .what:has-text('路由器')");
    await p.click("#kept .act:text-is('刪掉')");
    await p.waitForSelector("#kept [role=status]:has-text('剛剛被改過')");
    await p.click("#kept .what:has-text('新的路由器')");
    await p.click("#kept .act:text-is('改內容')");
    assert.equal(await p.locator("#sheet[open]").count(), 0);
    assert.ok((await p.inputValue("#say")).startsWith("把你記住的「路由器」改成"));
    assert.ok((await p.innerText("#aim-to")).includes("日常"), "a project's chat may not change another's");
    // Closed before the laptop answered: it stays closed.
    let free;
    l.kept = () => new Promise((r) => (free = () => r({ facts: first, topics })));
    await p.click("#open-find");
    await p.click("#sheet button:has-text('總管記住的事')");
    await until(() => free, "asked");
    await p.click("#close-sheet");
    free();
    await p.waitForTimeout(300);
    assert.equal(await p.locator("#sheet[open]").count(), 0);
    l.state.facts = false; // no plugin on the laptop
    await p.reload();
    await p.waitForSelector("#talk > li");
    await p.click("#open-find");
    assert.equal(await p.locator("#sheet button:has-text('總管記住的事')").count(), 0);
  },
  "find: the laptop is asked, and a place not on this phone opens with what stood around it": async (p, l) => {
    const at = "2026-11-03T02:00:00Z";
    const say = (id, who, text) => ({ id, who, text, sent: "", photos: 0, files: 0, names: [], at });
    l.found = {
      find: { found: [{ card: "C1226-3", space: "S1", title: "訂民宿", id: "old1", session: "s9", who: "me", at, text: "河邊那間 <b>可以</b>帶貓嗎" }], things: [{ id: "C1226-3", title: "訂民宿", space: "S1", line: "11-03 要能帶貓" }], near: true, when: "上個月", full: false },
      around: { messages: [say("old0", "them", "有兩間"), say("old1", "me", "河邊那間 <b>可以</b>帶貓嗎")], older: "history-page:a", newer: "" },
    };
    await p.click("#open-find");
    await p.fill("#find-words", "上個月河邊民宿帶貓");
    await p.press("#find-words", "Enter");
    await p.waitForSelector("#found :text('河邊那間 <b>可以</b>帶貓嗎')"); // as text, never as a page
    const seen = await p.innerText("#found");
    for (const x of ["只看上個月的", "要能帶貓", "這些最接近", "你說的"]) assert.ok(seen.includes(x), x);
    assert.deepEqual(l.finds[0], ["find", { text: "上個月河邊民宿帶貓" }]);
    await p.click('#found button:has-text("河邊那間")');
    await p.waitForSelector("#sheet .hit:has-text('河邊那間')");
    assert.deepEqual(l.finds[1], ["around", { card: "C1226-3", id: "old1", session: "s9" }]);
    l.found.around = { messages: [say("older", "me", "先找住的")], older: "", newer: "" };
    await p.click('#sheet button:has-text("更早的")');
    await p.waitForSelector("#sheet .talk > li:first-child:has-text('先找住的')");
    assert.deepEqual(l.finds[2][1], { card: "C1226-3", page: "history-page:a" });
    assert.equal(await p.locator('#sheet button:has-text("更早的"):visible').count(), 0);
    await p.click('#sheet button:has-text("回到找到的")');
    await p.waitForSelector("#found :text('要能帶貓')");
    await p.click('#found button:has-text("河邊那間")');
    await p.click('#sheet button:has-text("接著聊這件事")');
    await p.waitForSelector("#aim-to:has-text('訂民宿')");
  },
  "find: an old part opens although the phone does not know its session; nothing stale in the sheet": async (p, l) => {
    l.addTo("C1226-1", "me", "很久以前的發票", "", new Date(Date.now() - 5 * 86400_000));
    for (let i = 0; i < 35; i++) l.addTo("C1226-2", "me", `甲 ${i}`), l.addTo("C1226-1", "them", `乙 ${i}`);
    await p.waitForSelector("#talk :text('乙 34')");
    const at = new Date().toISOString();
    const say = (id, text) => ({ id, who: "me", text, sent: "", photos: 0, files: 0, names: [], at });
    l.found = { around: { messages: [say("m0", "很久以前的發票")], older: "", newer: "" } };
    await p.click("#open-find");
    await p.click('#found button:has-text("很久以前的發票")');
    await p.waitForSelector("#sheet .hit");
    assert.deepEqual(l.finds[0], ["around", { card: "C1226-1", id: "m0", session: "" }]);
    await p.click('#sheet button:has-text("回到找到的")');
    await p.waitForSelector("#found :text('最近聊的')");
    const one = (text) => ({ found: [{ card: "", space: "", title: "", id: "x", session: "s", who: "me", at, text }], things: [], near: false, when: "", full: false });
    l.found.find = one("每天的");
    await p.fill("#find-words", "嗯");
    await p.press("#find-words", "Enter");
    await p.waitForSelector("#found :text('每天的')");
    l.found.find = one("旅行的");
    await p.click('#sheet .acts button:has-text("旅行")'); // the same words, asked again there
    await p.waitForSelector("#found :text('旅行的')");
    assert.equal(l.finds.at(-1)[1].space, "S1");
    await p.fill("#find-words", "");
    await p.click('#sheet .acts button:has-text("全部")');
    await p.waitForSelector("#found :text('最近聊的')");
    assert.ok(!(await p.innerText("#found")).includes("旅行的"));
  },
  "find: without the laptop, what is on the phone": async (p, l) => {
    l.addTo("C1226-2", "them", "師傅星期一來");
    await p.waitForSelector("#talk :text('師傅星期一來')");
    await p.click("#open-find");
    await p.fill("#find-words", "師傅");
    await p.press("#find-words", "Enter");
    await p.waitForSelector("#found :text('師傅星期一來')");
    await p.waitForSelector("#found:has-text('連不到筆電')");
    l.quiet = true; // asleep: no answer at all, but what is here is shown at once
    await p.fill("#find-words", "星期一");
    await p.press("#find-words", "Enter");
    await p.waitForSelector("#found:has-text('正在找')");
    assert.ok((await p.innerText("#found")).includes("師傅星期一來"));
    l.quiet = false;
    await p.fill("#find-words", "火星");
    await p.press("#find-words", "Enter");
    await p.waitForSelector("#found :text('找不到')");
  },
  "a sentence can start a new thing": async (p, l) => {
    await p.fill("#say", "幫我查一下日本的簽證");
    await p.click("#aim-to");
    await p.click("#aim-new");
    await until(async () => (await aimed(p)).includes("簽證"), "a thing of its own");
    await p.click("#send");
    await until(() => l.sends[0]?.card === "C1226-4", "said there");
    assert.equal(l.tasks[0].op, "add");
  },
  "a thing that is gone from the list: the words wait and can go elsewhere": async (p, l) => {
    l.mode = "nocard";
    await write(p, "印表機修好了");
    await p.waitForSelector(".held");
    assert.ok((await talk(p)).includes("已經不在清單上"));
    assert.equal(await p.locator('#talk button:has-text("再送一次")').count(), 0);
    l.mode = "ok";
    l.state.promises.items = [];
    await p.click("#refresh");
    await wait(300);
    await p.click('#talk button:has-text("改一改")');
    assert.equal(await aimed(p), "歸到：日常");
    await p.click("#send");
    await until(() => mine(l, "印表機修好了") === 1, "sent to the everyday chat");
  },
  "the chosen aim stays, whatever the laptop's list looks like meanwhile": async (p, l) => {
    const to = async (card) => {
      await until(() => l.sends.at(-1)?.card === card, `sent to ${card}`);
      await p.waitForFunction(() => !document.querySelector("#say").value);
    };
    const again = async () => { await p.click("#refresh"); await wait(400); };
    const first = structuredClone(l.state.promises.items);
    const pick = async (words, name) => {
      await p.fill("#say", words);
      await p.click("#aim-to");
      await p.click(`#sheet button:has-text("${name}")`);
    };
    await pick("嗯，就這樣", "修好印表機");
    l.state.promises = { ok: false, items: [], more: 0 }; // not readable for a moment
    await again();
    assert.equal(await aimed(p), "歸到：修好印表機");
    await p.click("#send");
    await to("C1226-2");
    l.state.promises = { ok: true, items: structuredClone(first), more: 0 };
    await again();
    l.addTo("C1226-1", "them", "做好了，兩張看不清楚");
    await until(async () => (await talk(p)).includes("兩張看不清楚"), "shown");
    await p.fill("#say", "第二張改一下");
    l.state.promises.items = structuredClone(first.slice(1)); // finished while the owner writes
    await again();
    assert.equal(await aimed(p), "歸到：整理發票");
    await p.click("#send");
    await to("C1226-1");
    await p.click('#spaces button:has-text("旅行")');
    await p.fill("#say", "預算三千");
    l.state.spaces = { ok: false, items: [], more: 0 };
    await again();
    assert.equal(await aimed(p), "歸到：旅行");
    await p.click("#send");
    await to("S1");
  },
  "a new thing beyond what the list shows is still what the words are about": async (p, l) => {
    const first = structuredClone(l.state.promises.items);
    await p.fill("#say", "幫我查一下日本的簽證");
    await p.click("#aim-to");
    Object.defineProperty(l.state.promises, "items", { get: () => structuredClone(first), enumerable: true });
    await p.click("#aim-new");
    await wait(500);
    assert.ok((await aimed(p)).includes("簽證"));
    await p.click("#send");
    await until(() => l.sends[0]?.card === "C1226-4", "said there");
  },
  "a number says which one, also of another project; the choice outlives a reload": async (p, l) => {
    l.addTo("C1226-1", "them", "發票好了");
    await until(async () => (await aimed(p)) === "歸到：整理發票", "an answer to that");
    await p.fill("#say", "C1226-3 改成兩晚");
    assert.equal(await aimed(p), "歸到：訂民宿");
    await p.fill("#say", "就這樣吧");
    await p.click("#aim-to");
    await p.click('#sheet button:has-text("修好印表機")');
    await p.reload();
    await p.waitForSelector("#talk .them");
    assert.deepEqual([await p.inputValue("#say"), await aimed(p)], ["就這樣吧", "歸到：修好印表機"]);
    await p.fill("#say", ""); // emptied by hand: a new start
    await p.fill("#say", "好的"); // the answer about 發票 is the last word
    assert.equal(await aimed(p), "歸到：整理發票");
    l.addTo("C1226-2", "them", "換好墨水了");
    await until(async () => (await talk(p)).includes("換好墨水了"), "shown");
    await p.reload();
    await p.waitForSelector("#talk .them");
    await wait(300);
    assert.equal(await aimed(p), "歸到：整理發票"); // a guess does not move either
    l.state.promises.more = 5;
    await p.click("#refresh");
    await wait(300);
    await p.fill("#say", "C1226-40 改成週五");
    assert.equal(await aimed(p), "歸到：C1226-40");
    l.state.promises = { ok: false, items: [], more: 0 };
    await p.click("#refresh");
    await wait(300);
    assert.equal(await aimed(p), "歸到：C1226-40");
  },
  "a long talk about one thing hides nothing else, and says what is missing": async (p, l) => {
    l.addTo("C1226-1", "them", "查到一半");
    l.say("talk", Object.assign(l.about["C1226-1"], { more: true }));
    await p.waitForSelector('#talk button:has-text("這裡更早的還沒顯示")');
    assert.ok((await talk(p)).includes("好，我會放三塊"));
    await p.click('#talk button:has-text("這裡更早的還沒顯示")');
    await until(() => l.shown.at(-1) > l.shown[0], "asked for more");
  },
  "many things talked about are still one chat of a size the phone can draw": async (p, l) => {
    for (const card of ["C1226-1", "C1226-2"]) {
      l.about[card] = { ...structuredClone(l.talk), card, title: card, space: "", messages: Array.from({ length: 50 }, (_, i) => ({ ...l.talk.messages[1], id: `${i}`, text: `${card} 第 ${i} 句`, at: new Date(Date.now() - (50 - i) * 60_000).toISOString() })) };
      l.say("talk", l.about[card]);
    }
    await until(async () => (await p.locator("#talk .them").count()) === 60, "the newest 60");
    await p.click('#talk button:has-text("看更早的")');
    await until(async () => (await p.locator("#talk .them").count()) === 101, "all");
  },
  "a project that is closed while the owner writes to it": async (p, l) => {
    await p.click('#spaces button:has-text("旅行")');
    await p.fill("#say", "預算三千");
    await p.click("#aim-to");
    await p.click('#sheet button:has-text("不是單一件事")');
    l.state.spaces = { ok: false, items: [], more: 0 };
    await p.click("#refresh");
    await p.reload(); // not readable, and the page new: what it says is where it goes
    await p.waitForSelector("#say");
    await until(async () => (await p.isVisible("#aim")) && (await aimed(p)) !== "歸到：日常", "not everyday");
    l.state.spaces = { ok: true, items: [], more: 0 };
    await p.click("#refresh");
    await until(async () => (await aimed(p)) === "歸到：日常", "closed");
    await p.click("#send");
    await until(() => mine(l, "預算三千") === 1, "said in everyday");
  },
  "on a new phone old words are not news": async (p, l) => {
    l.addTo("C1226-1", "them", "五天前的話", "", new Date(Date.now() - 5 * 86400_000));
    await wait(200);
    await p.click("#switch");
    await p.evaluate(() => { localStorage.removeItem("panel-seen"); localStorage.removeItem("panel-talk"); });
    l.cut();
    await p.goto(p.home);
    await p.reload();
    await p.waitForSelector("article");
    await wait(800);
    assert.ok(!(await p.isVisible("#peek")));
    l.addTo("C1226-1", "them", "剛剛的話");
    await p.waitForSelector("#peek:has-text('剛剛的話')");
  },
  "old words stay old when their card moves to a project": async (p, l) => {
    l.addTo("C1226-1", "them", "說過的舊話");
    await until(async () => (await talk(p)).includes("說過的舊話"), "read");
    await p.click("#switch");
    l.state.promises.items[0].space = "S1";
    await p.click("#refresh");
    await wait(500);
    assert.ok(!(await p.isVisible("#peek")));
  },
  "one conversation that takes nothing now does not hold up the others": async (p, l) => {
    l.full = "C1226-1";
    await write(p, "發票寄了");
    await until(() => l.sends.length > 0, "tried");
    await p.click("#aim-off");
    await write(p, "天氣如何");
    await until(() => mine(l, "天氣如何") === 1, "not held up", 2000);
    l.full = "";
    await until(() => l.about["C1226-1"]?.messages.length === 1, "and the first by itself");
  },
  "stopping one answer does not silence another": async (p, l) => {
    await p.click("#switch");
    const r = await reader(p);
    await r.choose("都唸");
    l.addTo("C1226-1", "me", "甲");
    l.addTo("C1226-2", "me", "乙");
    for (const [card, run] of [["C1226-1", "r1"], ["C1226-2", "r2"]]) l.say("talk", Object.assign(l.about[card], { busy: true, run, saying: "嗯" }));
    await until(async () => (await p.getAttribute("#send", "data-act")) === "stop", "busy");
    await p.click("#send");
    await until(() => l.stops.length === 1, "stopped");
    const other = l.stops[0].card === "C1226-1" ? "C1226-2" : "C1226-1";
    Object.assign(l.about[other], { busy: false, run: "", saying: "" });
    l.addTo(other, "them", "另一件的回答");
    await r.is("另一件的回答");
  },
  "cards switched off while a project was on the screen: the chat is as before": async (p, l) => {
    await p.click('#spaces button:has-text("旅行")');
    l.state.cards = false;
    await p.click("#refresh");
    await until(async () => (await talk(p)).includes("好，我會放三塊"), "the everyday chat");
  },
  "without cards the page asks for nothing and shows nothing of them": async (p, l) => {
    l.state.cards = false;
    await p.click("#refresh");
    await until(async () => !(await p.isVisible("#aim")) && !(await p.isVisible("#spaces")), "gone");
    await write(p, "印表機又不動了");
    await until(() => mine(l, "印表機又不動了") === 1, "sent");
    assert.equal(l.sends[0].card, undefined);
  },
};

const only = process.argv[2];
if (!only || "the preview answers".includes(only)) {
  const p = await browser.newPage();
  await p.setContent(PREVIEW);
  await p.click("#switch");
  await write(p, "發票那兩張我重拍");
  await until(async () => (await talk(p)).includes("我重拍") && (await talk(p)).includes("手機接著說就好"), "both shown", 15_000);
  await p.close();
  console.log("ok   the preview answers");
}
let failed = 0;
async function play([name, run], options) {
  if (only && !name.includes(only)) return;
  const l = new Laptop();
  if (name in carded) l.withCards();
  let p;
  try {
    p = await phone(l, options);
    if (name in carded) await chat(p);
    await run(p, l);
    assert.deepEqual(p.errors, []);
    console.log(`ok   ${name}`);
  } catch (e) {
    failed++;
    console.log(`FAIL ${name}\n     ${String(e.message).split("\n").slice(0, 6).join("\n     ")}${p?.errors.length ? `\n     ${p.errors}` : ""}`);
  }
  await p?.context().close();
  l.cut();
  l.server.closeAllConnections();
  l.server.close();
}
const queue = [...Object.entries(cases).map((c) => [c]), ...Object.entries(carded).map((c) => [c]), ...Object.entries(desktop).map((c) => [c, { hasTouch: false, isMobile: false }]), ...Object.entries(sharing).map((c) => [c, { serviceWorkers: "allow", bypassCSP: true /* the form that plays the other app */ }])];
await Promise.all([1, 2, 3].map(async () => {
  for (let next = queue.shift(); next; next = queue.shift()) await play(...next);
}));
await browser.close();
process.exitCode = failed ? 1 : 0;
