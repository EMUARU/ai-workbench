// The private chat: a page of its own (docs/panel.md 「私密模式」, panel/private.py).
// Nothing said here is stored on the phone: the pass, the words and what is not sent yet
// live in this page's memory, and closing it is leaving.
import { applyPalette, h, makeRich } from "./draw.js";
import { MAX_SEND, WHY, afterTry, again, ago, cleanLook, delivered, missing, nextToSend } from "./model.js";

const $ = (id) => document.getElementById(id);
const darkPhone = matchMedia("(prefers-color-scheme: dark)");
const { rich } = makeRich(h);
const NO_FINGER = "panel-private-no-finger"; // the only thing this page stores: "do not ask"
const TOUCH_MS = 60_000; // how often the laptop hears that the owner is still here
const QUIET_MS = 40_000; // as in chat.js
const SAY = {
  wrong: "不對，再試一次。", short: "至少要 6 個字。", away: "連不到筆電，它可能睡著了。",
  owner: "這個小窗只給主人看。請確認手機的 Tailscale 登入。", broken: "筆電上的鎖讀不到。在筆電執行 secretary private reset-pin。",
  locked: "已經離開了。", going: "還有一句正在送，等一下再按。",
  refused: "OpenClaw 沒有答應，等一下再試。", gone: "這段已經不在了。", nofinger: "這支手機不能用指紋開，請用 PIN。",
};

let pass = ""; // what the laptop gave for the PIN or the fingerprint
let leaveMs = 0;
let touched = 0; // the last time the owner did something here
let told = 0; // the last time the laptop heard of it
let how = "lock";
let keys = [];
let talk = null;
let outbox = [];
let sending = false;
let moving = false; // to another conversation: nothing goes out until it is there
let stopping = "";
let line = null; // the open connection: { stop, heard }
let fails = 0;
let timer = 0;
let pumpTimer = 0;
let offer = null; // to set up the fingerprint

const look = () => {
  let kept = null;
  try {
    kept = JSON.parse(localStorage.getItem("panel-look"));
  } catch {
    /* the usual colours */
  }
  applyPalette(cleanLook(kept), darkPhone.matches);
};

async function ask(what, body = {}, last = false) {
  try {
    const res = await fetch(`api/private/${what}`, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" }, cache: "no-store",
      body: JSON.stringify(pass ? { token: pass, ...body } : body), keepalive: last, signal: AbortSignal.timeout(65_000),
    });
    if (res.status === 403) return { why: "owner" };
    const got = await res.json();
    const said = typeof got.why === "string" ? got : { why: "away" };
    if (said.why === "locked" && pass) gate("這裡太久沒碰，自動離開了。");
    return said;
  } catch {
    return { why: "away" };
  }
}

// --- the fingerprint ------------------------------------------------------------------------

const bytes = (n) => crypto.getRandomValues(new Uint8Array(n));
const b64 = (buffer) => btoa(String.fromCharCode(...new Uint8Array(buffer)));
const un64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
const url64 = (buffer) => b64(buffer).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unurl = (text) => un64(text.replace(/-/g, "+").replace(/_/g, "/"));

async function canFinger() {
  try {
    return await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable();
  } catch {
    return false;
  }
}

/** The secret that this phone gives out only after a fingerprint. Null: it does not. */
async function secretOf(some) {
  const evalByCredential = Object.fromEntries(some.map((k) => [k.id, { first: un64(k.salt) }]));
  const got = await navigator.credentials.get({ publicKey: {
    challenge: bytes(32), userVerification: "required", timeout: 60_000,
    allowCredentials: some.map((k) => ({ type: "public-key", id: unurl(k.id) })),
    extensions: { prf: { evalByCredential } },
  } });
  const first = got.getClientExtensionResults().prf?.results?.first;
  return first ? b64(first) : null;
}

async function addFinger() {
  const salt = bytes(32);
  const made = await navigator.credentials.create({ publicKey: {
    challenge: bytes(32), rp: { name: "總管小窗" }, user: { id: bytes(16), name: "小窗的私密對話", displayName: "小窗的私密對話" },
    pubKeyCredParams: [{ type: "public-key", alg: -7 }, { type: "public-key", alg: -257 }], timeout: 60_000,
    authenticatorSelection: { authenticatorAttachment: "platform", residentKey: "required", userVerification: "required" },
    extensions: { prf: { eval: { first: salt } } },
  } });
  const prf = made.getClientExtensionResults().prf;
  if (!prf?.enabled && !prf?.results) return "nofinger";
  const key = { id: url64(made.rawId), salt: b64(salt) };
  // Some phones give the secret at once, others only when asked again.
  const secret = prf.results?.first ? b64(prf.results.first) : await secretOf([key]);
  if (!secret) return "nofinger";
  const { why } = await ask("key", { ...key, secret });
  if (!why) keys = [...keys, key];
  return why;
}

// --- the door -------------------------------------------------------------------------------

/** Everything said is gone from the page, and the door is shown. */
function gate(note = "") {
  if (pass) ask("lock", {}, true);
  pass = "";
  hush();
  clearTimeout(pumpTimer);
  talk = null;
  outbox = [];
  [sending, moving, stopping, fails] = [false, false, "", 0];
  $("say").value = "";
  $("talk").replaceChildren();
  offer?.remove();
  $("stamp").textContent = "";
  if ($("sheet").open) $("sheet").close();
  $("sheet").replaceChildren();
  $("dock").hidden = $("more").hidden = true;
  $("gate").hidden = false;
  $("gate").replaceChildren(h("p", null, note || "正在看怎麼進去…"));
  door(note);
}

async function door(note) {
  const got = await ask("ask");
  if (pass) return;
  if (got.why) return $("gate").replaceChildren(h("p", { role: "alert" }, SAY[got.why] ?? SAY.away), h("div", { class: "acts" }, h("button", { class: "act main", onclick: () => gate() }, "再試一次")));
  how = got.how;
  keys = got.keys ?? [];
  const say = h("p", { role: "alert" }, note);
  const about = h("p", null, "這裡說的事一般對話讀不到。");
  const tell = (why) => (say.textContent = SAY[why] ?? SAY.refused);
  if (how !== "lock") {
    const go = async () => {
      const { why, ...rest } = await ask("open");
      if (why) tell(why);
      else enter(rest);
    };
    if (how === "open" && !note) go();
    return $("gate").replaceChildren(h("h1", null, "進入私密對話？"), about, say, h("div", { class: "acts" }, h("button", { class: "act main", onclick: go }, "進入")));
  }
  const field = (label, id) => {
    const box = h("input", { id, type: "password", autocomplete: "off", maxLength: 64, required: true });
    return [box, h("label", null, h("span", null, label), box)];
  };
  const [pin, first] = field(got.set ? "PIN" : "選一個 PIN（至少 6 個字）", "pin");
  const [twice, second] = field("再打一次", "pin-again");
  const go = h("button", { class: "act main", type: "submit" }, got.set ? "進入" : "設好並進入");
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault();
    if (!got.set && pin.value !== twice.value) return void (say.textContent = "兩次不一樣。");
    go.disabled = true;
    const { why, ...rest } = await ask("open", got.set ? { pin: pin.value } : { new: pin.value });
    go.disabled = false;
    pin.value = twice.value = "";
    if (why === "wait") return door("試太多次了。");
    if (why) return void (tell(why), pin.focus());
    enter(rest, true);
  } }, first, !got.set && second, h("div", { class: "acts" }, go));
  const finger = keys.length > 0 && (await canFinger()) && h("div", { class: "acts" }, h("button", { class: "act main", onclick: async () => {
    try {
      const secret = await secretOf(keys);
      const { why, ...rest } = secret ? await ask("open", { secret }) : { why: "nofinger" };
      if (why) tell(why);
      else enter(rest);
    } catch {
      say.textContent = "沒有認出指紋。可以再試，或用 PIN。";
    }
  } }, "用指紋進入"));
  if (pass) return;
  if (got.seconds) {
    pin.disabled = go.disabled = true;
    say.textContent = `${note}等 ${Math.ceil(got.seconds / 60)} 分鐘再用 PIN。`;
    setTimeout(() => !pass && form.isConnected && door(""), got.seconds * 1000 + 500);
  }
  $("gate").replaceChildren(h("h1", null, got.set ? "私密對話" : "先設一個 PIN"), about, ...some(!got.set && h("p", null, "忘了的話，要在筆電上重設。"), say, finger, form));
}

/** ``typed``: with the PIN, so this phone may not have the fingerprint yet. */
async function enter({ token, minutes }, typed = false) {
  pass = token;
  leaveMs = minutes * 60_000;
  touched = told = Date.now();
  $("gate").hidden = true;
  $("gate").replaceChildren();
  $("dock").hidden = $("more").hidden = false;
  tellLine("");
  listen();
  draw();
  $("say").focus();
  if (typed && localStorage.getItem(NO_FINGER) !== "1" && (await canFinger()) && pass) offerFinger();
}

function offerFinger() {
  offer?.remove();
  offer = h("div", { class: "card need spaced" }, h("p", null, "下次要用指紋進來嗎？"), h("p", { class: "small" }, "知道這支手機螢幕鎖密碼的人，也能用它進來。"), h("div", { class: "acts" },
    h("button", { class: "act main", onclick: async () => {
      let why = "";
      try {
        why = await addFinger();
      } catch {
        why = "nofinger";
      }
      if (offer.isConnected) offer.replaceChildren(why ? SAY[why] ?? SAY.refused : "設好了，下次用指紋就能進來。");
    } }, "用指紋"), h("button", { class: "act", onclick: () => {
      offer.remove();
      localStorage.setItem(NO_FINGER, "1");
    } }, "不用")));
  $("talk").before(offer); // not part of the conversation, which is drawn anew each time
}

// --- listening ------------------------------------------------------------------------------

function hush() {
  line?.stop.abort();
  line = null;
  clearTimeout(timer);
}

async function listen() {
  hush();
  if (!pass || document.visibilityState !== "visible") return;
  const mine = (line = { stop: new AbortController(), heard: Date.now() });
  const said = (name, data) => {
    if (mine !== line) return;
    mine.heard = Date.now();
    if (name === "talk") {
      fails = 0;
      mine.live = true;
      talk = data;
      outbox = missing(delivered(outbox, talk), talk.busy, new Set(), Date.now());
      if (talk.run !== stopping) stopping = "";
      pump();
    } else if (name === "say" && talk) {
      talk.saying = (data.anew ? "" : talk.saying) + data.add;
      [talk.run, talk.busy] = [data.run, true];
    } else if (name === "lost") {
      outbox = missing(outbox, false, new Set([data.id]), Date.now());
    } else if (name === "locked") {
      return gate("這裡太久沒碰，自動離開了。");
    } else if (name === "away") throw new Error("away");
    draw();
  };
  try {
    const res = await fetch("api/private/follow", { method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" }, body: JSON.stringify({ token: pass, shown: 100 }), signal: mine.stop.signal, cache: "no-store" });
    if (!res.ok) throw new Error("away");
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    for (let rest = ""; ; ) {
      const { value, done } = await reader.read();
      if (done || mine !== line) break;
      const parts = (rest + value).split("\n\n");
      rest = parts.pop();
      for (const p of parts) {
        const [, name, data] = /^event: (\w+)\ndata: (.*)$/s.exec(p) ?? [];
        if (name) said(name, JSON.parse(data));
      }
    }
  } catch {
    /* below */
  }
  if (mine !== line) return;
  hush();
  fails++;
  timer = setTimeout(listen, Math.min(30_000, 500 * 2 ** fails));
  draw();
}

// --- saying ---------------------------------------------------------------------------------

const newId = () => [...bytes(16)].map((b) => b.toString(16).padStart(2, "0")).join("");

function submit() {
  const text = $("say").value.trim();
  if (!text) return;
  if (text.length > MAX_SEND) return tellLine("太長了，分成幾段送。");
  outbox = [...outbox, { id: newId(), text, at: Date.now(), state: "wait", hold: 0, why: "", session: null, tried: 0, taken: 0, later: 0, photos: 0, twice: false, card: "" }];
  $("say").value = "";
  pump();
  draw(true);
}

async function pump() {
  clearTimeout(pumpTimer);
  if (sending || moving || !line?.live || !talk) return;
  const open = () => outbox.some((m) => m.state === "sent");
  if (open()) pumpTimer = setTimeout(() => {
    outbox = missing(outbox, talk?.busy, new Set(), Date.now());
    draw();
    pump();
  }, 5000);
  const m = nextToSend(outbox, Date.now(), () => !talk.session && open()); // see chat.js
  if (!m) return;
  sending = true;
  const mine = pass;
  const session = m.session ?? talk.session;
  outbox = outbox.map((x) => (x.id === m.id ? { ...x, session, tried: Date.now() } : x));
  const { why } = await ask("send", { id: m.id, text: m.text, session });
  if (mine !== pass) return; // left meanwhile
  sending = false;
  outbox = outbox.map((x) => (x.id === m.id ? afterTry(x, why, Date.now()) : x));
  if (["away", "later", "busy"].includes(why)) pumpTimer = setTimeout(pump, 2000);
  else pump();
  draw();
}

async function stop() {
  if (!talk?.busy || stopping) return;
  stopping = talk.run || "?";
  draw();
  const { why } = await ask("stop", talk.run ? { run: talk.run } : {});
  if (why) stopping = "";
  tellLine(why ? "沒停下來，再按一次試試。" : "");
  draw();
}

// --- the screen -----------------------------------------------------------------------------

function tellLine(text) {
  $("line").textContent = text;
  $("line").hidden = !text;
}

const some = (...parts) => parts.filter(Boolean);
const atEnd = () => innerHeight + scrollY > document.documentElement.scrollHeight - 80;

function draw(down = false) {
  if (!pass) return;
  const end = down || atEnd();
  const bubble = (who, ...what) => h("li", { class: who }, h("div", { class: "bubble" }, ...what));
  const small = (text) => h("p", { class: "small" }, text);
  const rows = (talk?.messages ?? []).filter((m) => ["me", "them"].includes(m.who)).map((m) =>
    bubble(m.who, m.who === "me" ? h("p", null, m.text) : rich(m.text), m.files + m.photos > 0 && small("有檔案在筆電上，這裡打不開"), m.cut && small("後面太長，沒有顯示"), m.failed && small("這次回覆中途出錯了")));
  if (talk?.more) rows.unshift(h("li", { class: "break" }, "更早的沒有顯示"));
  if (talk?.busy) rows.push(bubble("them", talk.saying ? rich(talk.saying) : small("正在想…")));
  for (const m of [...(talk?.waiting ?? []), ...outbox]) {
    const row = bubble("me", h("p", null, m.text));
    row.append(small(m.state === "ask" ? WHY[m.why] ?? WHY.refused : m.state ? (line?.live ? "正在送…" : "連上筆電就送出") : "排隊中"));
    if (m.state === "ask") row.append(h("div", { class: "acts" },
      h("button", { class: "act", onclick: () => { outbox = outbox.map((x) => (x.id === m.id ? again(x, Date.now(), newId()) : x)); pump(); draw(); } }, "再送一次"),
      h("button", { class: "act plain", onclick: () => { outbox = outbox.filter((x) => x.id !== m.id); draw(); } }, "刪掉")));
    rows.push(row);
  }
  if (!rows.length && talk) rows.push(h("li", { class: "break" }, "新的私密對話。離開後要再進來，按「以前的」就找得到。"));
  $("talk").replaceChildren(...rows);
  $("stamp").textContent = line?.live ? "" : "正在連筆電…";
  const act = talk?.busy && !$("say").value.trim() ? "stop" : "send";
  $("send").dataset.act = act;
  $("send").setAttribute("aria-label", act === "stop" ? "停止" : "送出");
  $("send").disabled = act === "stop" ? Boolean(stopping) : !$("say").value.trim();
  document.documentElement.style.setProperty("--dock", `${$("dock").offsetHeight}px`);
  if (end) scrollTo(0, document.documentElement.scrollHeight);
}

function openSheet(title, ...body) {
  const sheet = $("sheet");
  sheet.replaceChildren(h("div", { class: "top" }, h("h2", { id: "sheet-title" }, title), h("button", { class: "round", "aria-label": "關閉", onclick: () => sheet.close() }, "×")), ...some(...body));
  if (!sheet.open) sheet.showModal();
}

/** To another conversation. What did not go out yet comes along, back in the box. */
async function move(what, body) {
  if (sending || outbox.some((m) => m.state === "sent")) return "going";
  moving = true;
  const mine = pass;
  const { why } = await ask(what, body);
  if (mine !== pass) return "locked";
  moving = false;
  if (why) {
    pump();
    return why;
  }
  $("say").value = [...outbox.map((m) => m.text), $("say").value].filter(Boolean).join("\n");
  hush();
  [talk, outbox] = [null, []];
  draw(true);
  listen();
  return "";
}

async function past() {
  openSheet("以前的私密對話", h("p", null, "正在找…"));
  const [{ why, items = [], more }, finger] = await Promise.all([ask("past"), canFinger()]);
  if (!pass || !$("sheet").open) return;
  const say = h("p", { role: "status" }, why ? SAY[why] ?? SAY.refused : "");
  const go = async (id) => {
    const why = await move("go", id ? { id } : {});
    if (why) return void (say.textContent = SAY[why] ?? SAY.refused);
    $("sheet").close();
  };
  // Asked twice: it cannot be taken back.
  const drop = (id, name) => {
    const really = h("button", { class: "act main", onclick: async () => {
      really.disabled = true;
      const why = id ? (await ask("forget", { id })).why : await move("forget", {});
      if (!pass) return;
      if (why) return openSheet("沒有刪掉", h("p", null, SAY[why] ?? SAY.refused));
      past();
    } }, "刪掉");
    openSheet("刪了不能復原", h("p", null, `「${name}」會從筆電上刪掉。已經記在私密記憶裡的事不會。`), h("div", { class: "acts" }, really, h("button", { class: "act", onclick: past }, "不刪")));
  };
  openSheet("以前的私密對話", say,
    h("div", { class: "acts" }, h("button", { class: "act", onclick: () => go("") }, "開新的一段"), talk?.messages.length > 0 && h("button", { class: "act", onclick: () => drop("", "現在這段") }, "刪掉現在這段")),
    !why && !items.length && h("p", { class: "empty" }, "沒有更早的。"),
    items.length > 0 && h("ul", { class: "card rows spaced" }, items.map((x) => {
      const name = x.title || "沒有標題";
      return h("li", { class: "pinned" }, h("button", { class: "what", onclick: () => go(x.id) }, h("span", null, name), x.at && h("span", { class: "small" }, ago(x.at, Date.now()))), h("button", { class: "act plain down", "aria-label": `刪掉「${name}」`, onclick: () => drop(x.id, name) }, "刪"));
    })), more && h("p", { class: "small" }, "只列出最近的 50 段。"),
    how === "lock" && h("div", { class: "acts" }, finger && h("button", { class: "act plain", onclick: () => ($("sheet").close(), offerFinger(), scrollTo(0, 0)) }, "在這支手機設指紋"), h("button", { class: "act plain", onclick: changePin }, "換 PIN")));
}

function changePin() {
  const box = (label) => h("input", { type: "password", autocomplete: "off", maxLength: 64, required: true, "aria-label": label, placeholder: label, class: "secret" });
  const [was, next, twice] = [box("現在的 PIN"), box("新的 PIN（至少 6 個字）"), box("新的再打一次")];
  const say = h("p", { role: "alert" });
  openSheet("換 PIN", h("form", { onsubmit: async (e) => {
    e.preventDefault();
    if (next.value !== twice.value) return void (say.textContent = "兩次不一樣。");
    const { why } = await ask("pin", { pin: was.value, new: next.value });
    was.value = next.value = twice.value = "";
    if (why) return void (say.textContent = why === "wait" ? "試太多次了，等一下再試。" : SAY[why] ?? SAY.refused);
    keys = [];
    openSheet("換好了", h("p", null, "指紋要重新設定：下次用 PIN 進來時會再問。"));
  } }, was, next, twice, say, h("div", { class: "acts" }, h("button", { class: "act main", type: "submit" }, "換"))));
}

// --- leaving --------------------------------------------------------------------------------

function touch() {
  if (!pass) return;
  touched = Date.now();
  if (touched - told < TOUCH_MS) return;
  told = touched;
  ask("touch");
}

function start() {
  look();
  darkPhone.addEventListener("change", look);
  for (const what of ["pointerdown", "keydown", "input", "wheel", "touchmove"]) addEventListener(what, touch, { passive: true });
  $("leave").addEventListener("click", () => {
    pass && ask("lock", {}, true);
    pass = "";
    location.replace("./");
  });
  $("more").addEventListener("click", past);
  $("sheet").addEventListener("click", (e) => e.target === $("sheet") && $("sheet").close());
  $("send").addEventListener("pointerdown", (e) => e.preventDefault()); // the keyboard stays
  $("send").addEventListener("click", () => ($("send").dataset.act === "stop" ? stop() : submit()));
  $("say").addEventListener("input", () => draw());
  $("say").addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.shiftKey || e.isComposing || matchMedia("(pointer: coarse)").matches) return;
    e.preventDefault();
    submit();
  });
  document.addEventListener("visibilitychange", () => {
    const here = document.visibilityState === "visible";
    // Covered, so that the picture in the phone's list of open apps shows nothing.
    if (here) delete document.body.dataset.covered;
    else document.body.dataset.covered = "";
    if (!pass) return;
    if (!here) return hush();
    if (Date.now() - touched >= leaveMs) gate("這裡太久沒碰，自動離開了。");
    else listen();
  });
  addEventListener("pagehide", () => {
    if (pass) ask("lock", {}, true);
    pass = "";
    hush();
    $("talk").replaceChildren();
  });
  addEventListener("pageshow", (e) => e.persisted && location.reload());
  setInterval(() => {
    if (!pass) return;
    if (Date.now() - touched >= leaveMs) gate("這裡太久沒碰，自動離開了。");
    else if (line && Date.now() - line.heard > QUIET_MS) listen();
  }, 5000);
  gate();
}
start();
