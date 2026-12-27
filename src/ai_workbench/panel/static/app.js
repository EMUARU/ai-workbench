import { makeFiles } from "./files.js";
import { makeFind } from "./find.js";
import { makeKept } from "./kept.js";
import { makeChat } from "./chat.js";
import { applyPalette, h } from "./draw.js";
import { firstOutside, OUTSIDE, askAbout, outsideWaits, stillSeen, withoutSeen, STORY, spentWords, DEFAULT_LOOK, LAYOUTS, PALETTES, QUOTAS, SCHEMES, SECTIONS, SIZES, READS, PAUSES, STARTS, UNCHANGED, VERSION, WINDOWS, WORK_STATES, ago, cleanAdds, cleanLook, clock, dueWords, gist, headline, laterTimes, nextExpiry, quotaView, sayLine, shiftTimes, summary, tasksOf, vendorView, voiceNow, voicesOf, webLink, withAdds, withLayout, withTask } from "./model.js";

const LOOK_KEY = "panel-look";
const COPY_KEY = "panel-last";
const ADDS_KEY = "panel-adds";
const SEEN_KEY = "panel-outside"; // things from outside that the owner has seen
const EVERY_MS = 60_000;
const WAIT_MS = 10_000;
const UNDO_TASK_MS = 8000;
const OLD_MS = 2 * EVERY_MS; // older than this, the page says so while it asks

const $ = (id) => document.getElementById(id);
const sampleNode = $("sample"); // only in the preview file
const darkPhone = matchMedia("(prefers-color-scheme: dark)");

function stored(key) {
  try {
    return JSON.parse(localStorage.getItem(key));
  } catch {
    return null;
  }
}
function store(key, value) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false; // private browsing or full: the page still works, it just forgets
  }
}

let look = cleanLook(stored(LOOK_KEY));
let state = null; // last data shown
let away = ""; // why the data is not live ("" when it is)
let loading = false;
let openVendor = ""; // the vendor whose quota sheet is open
let chat = null; // the conversation, see chat.js
let view = "home";
let expiry = 0; // timer for the next number that stops being current
let changes = 0; // goes up with every change to the list: data asked for before it is old
let undone = null; // { text, t }: what was just finished, for a moment
let undoTimer = 0;
let shownUndone = null;
let real = null; // the laptop's data; ``state`` is this with ``pending`` on top
let pending = []; // changes to the list on their way
let chain = Promise.resolve(""); // the last request about the list
let unsaved = []; // new things that the phone could not store
const gone = new Set(); // keys of new things that need not be sent any more
let askAgain = 0; // when new things may be sent again after a refusal
let adding = false;
let allOutside = false; // the whole list of what is outside is open
let looking = null; // the request for data on its way

// --- look ---------------------------------------------------------------------------

function applyLook() {
  // The preview runs inside a page that may force its own light or dark.
  const host = sampleNode && document.documentElement.dataset.theme;
  applyPalette(look, host ? host === "dark" : darkPhone.matches);
}

function setLook(change) {
  look = cleanLook({ ...look, ...change });
  store(LOOK_KEY, look);
  settle();
  applyLook();
  render();
}

// --- parts --------------------------------------------------------------------------

/** Its button says how many more there are, so no line has to. */
const folded = () => !allOutside && state.outside.items.length > firstOutside(state.outside.items).length;

function part(id, body, note) {
  const p = state[id];
  const missing = !p.ok && h("p", { class: "card empty warn" }, p.items.length ? "有些紀錄讀不到，這裡可能不完整。" : "這部分現在讀不到，不代表沒有。");
  const more = p.more > 0 && !(id === "outside" && folded()) && h("p", { class: "card empty" }, id === "outside" ? `還有 ${p.more} 件，看過上面的就會出現。` : `還有 ${p.more} 件，在聊天裡問就看得到。`);
  return h("section", { "aria-label": SECTIONS[id] }, h("h2", null, SECTIONS[id], note && h("span", null, note)), body, more, missing);
}

/** One thing on the list: the ring finishes it, the words open what else can be done. */
function taskRow(t, now) {
  const due = dueWords(t.due, now);
  if (t.waits) {
    const drop = () => (dropAdd(t.id.slice(1)), settle(), render());
    return h("li", { class: "task waits" }, h("span", { class: "ring", "aria-hidden": "true" }),
      h("div", { class: "what" }, h("span", null, t.text), h("span", { class: t.why ? "small warn" : "small" }, [t.why ? UNCHANGED[t.why] ?? UNCHANGED.bad : "連上筆電就加進去", due.text].filter(Boolean).join(" · "))),
      h("button", { class: "act plain", onclick: drop }, "不加了"));
  }
  return h("li", { class: "task" },
    h("button", { class: "ring", id: `done-${t.id}`, "aria-label": `完成：${t.text}`, onclick: () => changeTask({ op: "done", id: t.id }, t) }),
    h("button", { class: "what", id: `task-${t.id}`, onclick: () => taskSheet(t) }, h("span", null, t.text),
      (due.text || t.platform || t.turn === "me" || spaceOf(t)) && h("span", { class: due.late ? "small warn" : "small" }, [spaceOf(t), t.platform && "團隊答應你", t.turn === "me" && "等你回", due.text].filter(Boolean).join(" · "))));
}
const spaceOf = (t) => t.space && state.spaces?.items.find((s) => s.id === t.space)?.name;
const taskRows = (list, now) => list.length > 0 && h("ul", { class: "card rows" }, list.map((t) => taskRow(t, now)));

const empty = (id, text) => (state[id].ok ? h("p", { class: "card empty" }, text) : null);

function needCard(n) {
  const go = (choice) => () => (state.chat ? chat.answer(n, choice) : sayTo(n, choice));
  const done = state.chat && chat.answered(n);
  if (done) {
    const what = n.kind === "decision" ? `你選了「${n.options[done.choice - 1]}」` : n.kind === "accept" ? "你接受了" : "你問了怎麼回事";
    return h("article", { class: "card need" },
      h("p", null, n.text),
      h("p", { class: done.ask ? "small warn" : "small", role: "status" }, `${what}。${done.text}`),
      done.undo && h("div", { class: "acts" }, h("button", { class: "act", id: `undo-${n.id}`, onclick: done.undo }, "取消")),
      done.ask && h("div", { class: "acts" }, h("button", { class: "act main", onclick: () => goTo("chat") }, "到聊天看看")));
  }
  if (n.kind === "decision") {
    return h("article", { class: "card need" },
      n.untrusted && h("p", { class: "small" }, "內容整理自網路，選之前先看一下"),
      h("p", null, n.text),
      h("div", { class: "acts" }, n.options.map((o, i) =>
        h("button", { class: i + 1 === n.recommend ? "act main" : "act", "data-pick": `${n.id}-${i + 1}`, onclick: go(i + 1) }, i + 1 === n.recommend ? `${o}（建議）` : o))));
  }
  if (n.kind === "accept") {
    const link = webLink(n.where);
    return h("article", { class: "card need" },
      h("p", { class: "small" }, `做好了，${n.checks} 項驗收都過`),
      h("p", null, n.text),
      !link && n.where && h("p", { class: "small" }, `放在 ${n.where}`),
      h("div", { class: "acts" },
        link && h("a", { class: "act main", href: link, target: "_blank", rel: "noopener noreferrer" }, "看成果"),
        h("button", { class: link ? "act" : "act main", onclick: go(1) }, "接受"),
        h("button", { class: "act", onclick: state.chat ? () => { goTo("chat"); chat.write(sayLine(n, 2)); } : go(2) }, "還不對")));
  }
  return h("article", { class: "card need" },
    h("p", { class: "small warn" }, "這件的紀錄有問題，已經先停下"),
    h("p", null, n.text),
    h("div", { class: "acts" }, h("button", { class: "act main", onclick: go(1) }, "去問怎麼了")));
}

const meter = (v) => {
  const fill = h("i");
  fill.style.width = `${v.width}%`;
  return h("span", { class: v.low ? "meter low" : "meter", "aria-hidden": "true" }, fill);
};

const QUOTA_BOX = { bubble: "card rows", ring: "rings", letter: "chips" };

function quotaRow(vendor, now) {
  const v = vendorView(vendor, now, look.quota);
  const props = { id: `quota-${vendor.id}`, onclick: () => quotaSheet(vendor), "aria-label": `${vendor.name} ${v.text} ${v.note}，看明細` };
  if (look.layout === "ring") {
    const hoop = h("span", { class: v.low ? "hoop low" : "hoop" }, v.share ?? "？");
    hoop.style.setProperty("--share", v.share ?? "0%");
    return h("button", { ...props, class: "ringed" }, hoop, h("b", null, vendor.name), h("small", { class: v.low && "warn" }, v.text), v.note && h("small", null, v.note));
  }
  if (look.layout === "letter") return h("button", { ...props, class: "chip" }, vendor.name, h("b", { class: v.low && "warn" }, v.text), v.note && h("small", null, v.note));
  return h("button", { ...props, class: "quota" },
    h("b", null, vendor.name), meter(v),
    h("span", { class: v.low ? "value warn" : v.known ? "value" : "value small" }, v.text, v.note && h("small", null, v.note)));
}

const BUILD = {
  // Nothing from outside: no empty box for it.
  outside: () => {
    const { items, ok, more } = state.outside;
    const shown = allOutside ? items : firstOutside(items);
    const rest = items.length - shown.length + (allOutside ? 0 : more);
    return (items.length || !ok) && part("outside", h("div", null,
      items.length > 0 && h("ul", { class: "card rows" }, shown.map(outsideRow)),
      items.length > firstOutside(items).length && h("button", { class: "act add", id: "all-outside", "aria-expanded": String(allOutside), onclick: () => { allOutside = !allOutside; render(); } }, allOutside ? "收起來" : `還有 ${rest} 件`)));
  },
  // Nothing to decide: the first line of the page says so already.
  needs: (now) => {
    const { now: mine } = tasksOf(state, now);
    const some = state.needs.items.length || mine.length;
    return (some || !state.needs.ok) && part("needs", some ? h("div", null, state.needs.items.map(needCard), taskRows(mine, now)) : empty("needs", ""));
  },
  quota: (now) => part("quota", state.quota.items.length ? h("div", { class: QUOTA_BOX[look.layout] }, state.quota.items.map((v) => quotaRow(v, now))) : empty("quota", "沒有開啟的廠商。"), look.quota === "left" ? "每家最緊的那一格" : "每家用最多的那一格"),
  work: (now) => part("work", state.work.items.length || tasksOf(state, now).team.length ? h("ul", { class: "card rows" }, state.work.items.map((w) => {
    const s = WORK_STATES[w.state];
    return h("li", null, h("div", null, w.text),
      h("div", { class: "steps", "aria-hidden": "true" }, [1, 2, 3].map((n) => h("i", { class: n <= s.step ? "on" : "" }))),
      h("div", { class: "small" }, [s.text, w.who, w.returns > 0 && `退回過 ${w.returns} 次`, w.since && ago(w.since, now)].filter(Boolean).join(" · ")));
  }), tasksOf(state, now).team.map((t) => taskRow(t, now))) : empty("work", `${state.chief}手上現在沒有工作。`)),
  promises: (now) => part("promises", h("div", null,
    taskRows(tasksOf(state, now).later, now) || empty("promises", "之後沒有記著的事。"),
    h("button", { class: "act add", id: "add-task", onclick: () => addSheet(), onkeydown: (e) => e.repeat && e.preventDefault() }, "＋ 加一件事"))),
};

/** A part that could not be read is not an empty one. */
const listed = (part) => (part && (part.ok || part.items.length) ? part.items : null);

function render() {
  const now = Date.now();
  $("headline").textContent = state ? headline(state, now) : away ? "現在看不到筆電" : "正在打開…";
  $("summary").textContent = state ? summary(state, now) : "";
  $("chief").textContent = state?.chief ?? "總管";
  $("stamp").textContent = state ? `${clock(state.at, now)} 更新` : "";
  const why = away || (loading && state && now - new Date(state.at).getTime() > OLD_MS ? "正在連筆電。" : "");
  $("notice").hidden = !why;
  $("notice").textContent = why && state ? `${why}下面是 ${clock(state.at, now)} 的樣子。` : why;
  chat.state({ chat: state?.chat === true, voice: state?.voice === true, undo: look.undo, handsfree: look.handsfree, barge: look.barge, pause: look.pause, speaker: state?.speaker === true, voiceName: voiceNow(state, look.voice), read: look.read, chief: state?.chief ?? "總管", cards: state?.cards === true, things: listed(state?.promises), more: state?.promises.more > 0, spaces: listed(state?.spaces) });
  if (view === "chat" && !state?.chat) show("home");
  $("open-find").hidden = !state?.chat;
  if (!state?.chat && sheet.dataset.kind === "find") sheet.close(); // it shows what was said
  $("parts").setAttribute("aria-busy", String(loading && !state));
  clearTimeout(expiry);
  if (!state) {
    $("peek").hidden = true;
    pending = [];
    sayDone(null);
    undoLine();
    if (["task", "outside"].includes(sheet.dataset.kind)) sheet.close();
    $("peek").replaceChildren();
    if (openVendor || sheet.dataset.kind === "say") sheet.close(); // no data left to talk about
    return $("parts").replaceChildren();
  }
  const next = nextExpiry(state, now);
  if (next) expiry = setTimeout(render, next - now + 50);
  if (openVendor) {
    const vendor = state.quota.items.find((v) => v.id === openVendor);
    if (vendor) quotaSheet(vendor);
    else sheet.close();
  }
  if (sheet.open && sheet.dataset.kind === "task") askCard();
  const focus = document.activeElement?.id;
  const news = state.chat && chat.news();
  $("peek").hidden = !news && !(state.chat && chat.busy());
  $("peek").replaceChildren(h("b", null, news ? `${state.chief}回你了` : `${state.chief}正在回…`), ...(news ? [h("span", null, news.text), h("small", null, news.when)] : []));
  const waits = state.needs.items.length + (state.needs.more ?? 0) + tasksOf(state, now).now.length + outsideWaits(state);
  $("switch").dataset.count = view === "chat" && waits ? String(waits) : "";
  $("switch").classList.toggle("news", view === "home" && Boolean(news));
  undoLine();
  $("parts").replaceChildren(...look.order.filter((id) => !look.hidden.includes(id)).map((id) => BUILD[id](now)).filter(Boolean));
  if (focus && !document.activeElement?.id) $(focus)?.focus({ preventScroll: true });
  const { ok, items } = state.platform;
  $("foot").textContent = sampleNode ? "示範資料，不是你的真實紀錄" : items.length ? `平台：${items.map((i) => i.text).join("；")}${ok ? "" : "；有些紀錄讀不到"}` : ok ? "平台過去一天沒有出狀況" : "平台狀況讀不到";
  if (state.private && !sampleNode) $("foot").append(h("a", { class: "act plain", href: "private" }, "私密對話"));
}

// --- what is outside the platform's own records -----------------------------------------

const seenOutside = () => {
  const seen = stored(SEEN_KEY);
  return Array.isArray(seen) ? seen : [];
};

function outsideRow(o) {
  return h("li", { class: "task" },
    h("button", { class: "ring", id: `seen-${o.id}`, "aria-label": `看過了：${o.text}`, onclick: () => seeOutside(o) }),
    h("button", { class: "what", id: `outside-${o.id}`, onclick: () => outsideSheet(o) }, h("span", null, o.text), h("span", { class: "small" }, OUTSIDE[o.source])));
}

/** Kept on this phone only: the mailbox and GitHub are not changed. */
function seeOutside(o, added = false) {
  store(SEEN_KEY, [...seenOutside().filter((id) => id !== o.id), o.id].slice(-300));
  if (sheet.dataset.kind === "outside") sheet.close();
  // Added: the thing on the list has its own ring, and taking back half of it would mislead.
  sayDone(added ? { text: `放進清單了：${o.text}` } : { text: `看過了：${o.text}`, back: () => {
    store(SEEN_KEY, seenOutside().filter((id) => id !== o.id));
    sayDone(null);
    settle();
    render();
  } });
  settle();
  render();
}

function outsideSheet(o) {
  const link = webLink(o.url);
  openSheet("outside", OUTSIDE[o.source] ?? SECTIONS.outside,
    h("p", { class: "say" }, o.text),
    h("div", { class: "acts" },
      link && h("a", { class: "act main", href: link, target: "_blank", rel: "noopener noreferrer" }, "打開"),
      state.chat && h("button", { class: "act", id: "outside-ask", onclick: () => {
        sheet.close();
        goTo("chat");
        if (state.cards) chat.about("");
        chat.write(askAbout(o));
      } }, `交給${state.chief}`),
      h("button", { class: "act", id: "outside-add", onclick: () => addSheet(o) }, "放進清單"),
      h("button", { class: "act", onclick: () => seeOutside(o) }, "看過了")));
}

// --- the list -------------------------------------------------------------------------

/** What is on the screen: the laptop's list, with the changes that are on their way. */
function settle() {
  state = real && withoutSeen(withAdds(pending.reduce(withTask, real), storedAdds()), look.hidden.includes("outside") ? null : seenOutside());
}

/** One request after another: an undo must not overtake what it undoes. A lost answer is
 *  asked for again with the same words, which changes nothing when it did arrive. */
const inLine = (body) => (chain = chain.then(async () => {
  const first = await handTask(body);
  return first.why === "away" ? handTask(body) : first;
}));

/** Shows a change at once and hands it to the laptop. What was not made is said and goes back. */
async function changeTask(change, t) {
  if (!state) return;
  const mine = { ...change, was: t };
  pending = [...pending, mine];
  sheet.close();
  sayDone(["done", "drop"].includes(change.op) ? { t, text: `${change.op === "done" ? "做完了" : "拿掉了"}：${t.text}` } : null);
  settle();
  render();
  if (document.activeElement === document.body) $("undo-task")?.focus({ preventScroll: true });
  const { why } = await inLine(change);
  if (!why && real) {
    real = withTask(real, mine);
    store(COPY_KEY, real);
  }
  changes++; // data asked for before this is old
  if (!sampleNode) await load();
  pending = pending.filter((x) => x !== mine);
  settle();
  if (why && state) sayDone({ text: `${UNCHANGED[why] ?? UNCHANGED.bad}（${t.text}）`, t: change.op === "reopen" && t });
  render();
}

function undoLine() {
  if (undone === shownUndone) return; // said once
  shownUndone = undone;
  const { t, text, back } = undone ?? {};
  $("undo-line").replaceChildren(...[text && h("span", null, text), (t || back) && h("button", { class: "act", id: "undo-task", onclick: back ?? (() => changeTask({ op: "reopen", id: t.id }, t)) }, "復原")].filter(Boolean));
}

function sayDone(what) {
  clearTimeout(undoTimer);
  undone = what;
  if (what) undoTimer = setTimeout(() => {
    undone = null;
    render();
  }, UNDO_TASK_MS);
}

/** Pins a sentence or takes one down. Gives what to say when it did not work. */
async function handPin(change) {
  if (sampleNode) return "";
  const { why } = await hand("pin", change);
  if (why === "" || why === "owner") load();
  return why && ({ full: "已經釘了 30 句，先拿下幾句", away: "連不到筆電，等一下再按一次" }[why] ?? "現在改不了，等一下再試");
}

async function handTask(change) {
  if (sampleNode) return { why: "" };
  return hand("task", change);
}

async function hand(what, change) {
  try {
    const res = await fetch(`api/${what}`, { method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" }, body: JSON.stringify(change), keepalive: true, signal: AbortSignal.timeout(WAIT_MS) });
    return await res.json();
  } catch {
    return { why: "away" };
  }
}

/** Buttons for a time, and a field for any other. */
function whenButtons(pick) {
  const far = Date.now() + 3 * 365 * 86400_000; // as in tasks.py
  const own = h("input", { type: "datetime-local", id: "task-when", "aria-label": "自己選時間", max: `${new Date(far).getFullYear()}-01-01T00:00` });
  own.addEventListener("change", () => {
    const at = new Date(own.value);
    $("task-own").hidden = Number.isNaN(at.getTime()) || at.getTime() > far;
  });
  return [h("div", { class: "acts" }, laterTimes(Date.now()).map(([word, at]) => h("button", { class: "act", onclick: () => pick(at) }, word))),
    h("div", { class: "acts" }, own, h("button", { class: "act main", id: "task-own", hidden: true, onclick: () => pick(new Date(own.value).toISOString()) }, "就這個時間"))];
}

// What the chief wrote down about a card: its questions, where it stands, how it went.
const cardParts = () => h("div", null, h("div", { id: "card-ask" }), h("div", { id: "card-page" }), h("div", { id: "card-story" }));
let asks = ""; // the card on the sheet
let asked = ""; // what its questions looked like when drawn
let written = ""; // and its page

function showCard(id) {
  asks = id;
  asked = written = "";
  askCard();
}

/** What it waits for the owner to choose, one question at a time, and its page. Called with
 * every look; what did not change is left alone, so a finger or the focus stays where it is. */
function askCard() {
  const box = $("card-ask");
  if (!box) return;
  const all = state.needs.items.filter((n) => n.card === asks);
  const open = all.filter((n) => !chat.answered(n));
  const last = all.findLast((n) => chat.answered(n));
  const looks = JSON.stringify([last?.id, last && chat.answered(last), open]);
  if (looks !== asked) {
    asked = looks;
    const at = box.contains(document.activeElement) && document.activeElement;
    box.replaceChildren(...[last && needCard(last), open[0] && needCard(open[0]), open.length > 1 && h("p", { class: "small" }, `回答後還有 ${open.length - 1} 題`)].filter(Boolean));
    // The same button, else the one to undo; never another answer.
    const buttons = [...box.querySelectorAll("button")];
    if (at) (buttons.find((b) => at.dataset.pick && b.dataset.pick === at.dataset.pick) ?? buttons.find((b) => !b.dataset.pick) ?? sheet.querySelector("button"))?.focus({ preventScroll: true });
  }
  const t = state.promises.items.find((x) => x.id === asks);
  const page = JSON.stringify([t?.now, t?.next, t?.turn, t?.decided, all.map((n) => n.id)]);
  if (page === written) return;
  written = page;
  $("card-page").replaceChildren(...[t && pageOf(t)].filter(Boolean));
  tellCard(asks);
}

/** How it went, then what it used: OpenClaw counts that, and may be slow or away. */
async function tellCard(id) {
  const ask = async (path) => {
    try {
      const res = await fetch(`${path}?id=${id}`, { cache: "no-store", signal: AbortSignal.timeout(WAIT_MS) });
      return res.ok ? await res.json() : null;
    } catch {
      return null;
    }
  };
  const look = written;
  const c = sampleNode ? sampleCard(id) : await ask("api/card");
  const box = $("card-story");
  if (!box || asks !== id || written !== look) return;
  if (!c) {
    written = ""; // the next look asks again
    return void box.replaceChildren(h("p", { class: "small" }, "經過現在讀不到。"));
  }
  const now = Date.now();
  const spent = h("span", { class: "small" });
  box.replaceChildren(h("details", { class: "card page", open: box.querySelector("details")?.open }, h("summary", null, "經過", spent),
    h("ol", { class: "story" }, c.story.toReversed().map((s) => h("li", null, h("span", { class: "small" }, s.at ? clock(s.at, now) : ""), [STORY[s.kind], s.text].filter(Boolean).join("："))))));
  spent.textContent = spentWords(sampleNode ? c.spent : await ask("api/card/spent"));
}

const sampleCard = (id) => {
  const t = state.promises.items.find((x) => x.id === id);
  const at = (h_) => new Date(Date.now() - h_ * 3600_000).toISOString();
  return { story: [{ at: at(50), kind: "new", text: "" }, ...(t?.decided ?? []).map((d, i) => ({ at: at(40 - i), kind: "decided", text: d.slice(6) })), t?.now && { at: at(2), kind: "now", text: t.now }].filter(Boolean), spent: { answers: 4, seconds: 6, tokens: 52_000, again: 37_000 } };
};

function pageOf(t) {
  const who = { me: "輪到你", platform: `輪到${state.chief}` }[t.turn];
  const rows = [["目前", t.now], ["下一步", [t.next, who].filter(Boolean).join("，")]].filter(([, x]) => x);
  if (!rows.length && !t.decided?.length) return null;
  return h("div", { class: "card page" }, rows.map(([name, x]) => h("p", null, h("b", null, name), x)),
    t.decided?.length > 0 && [h("b", null, "已決定"), h("ul", null, t.decided.toReversed().map((d) => h("li", null, d)))]);
}

/** A card from its name in the chat. It may be finished, or too far down the list to be here. */
function openCard(id, title) {
  const t = state.promises.items.find((x) => x.id === id);
  if (t) return taskSheet(t);
  const more = state.promises.more > 0 || !state.promises.ok;
  openSheet("task", "這件事", h("p", { class: "say" }, title), h("p", { class: "small" }, more ? "清單很長，它排在後面。" : "已經不在清單上：做完了，或不做了。"),
    state.cards && cardParts(),
    !more && h("div", { class: "acts" }, h("button", { class: "act", onclick: () => changeTask({ op: "reopen", id }, { id, text: title, due: "", platform: false }) }, "放回清單")));
  if (state.cards) showCard(id);
}

/** What the next words are about, chosen by hand. */
function aimSheet({ now, space, name, things, words, aim }) {
  const pick = (id) => () => {
    sheet.close();
    aim(id);
  };
  const row = (id, text, note) => h("li", null, h("button", { class: "what", "aria-pressed": String(id === now), onclick: pick(id) }, h("span", null, text), note && h("span", { class: "small" }, note)));
  const key = [...crypto.getRandomValues(new Uint8Array(16))].map((x) => x.toString(16).padStart(2, "0")).join(""); // one for all tries
  const wrong = h("p", { class: "small warn", role: "status" });
  const fresh = async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    const text = gist(words, 40);
    const { why, id } = sampleNode ? { why: "", id: "C0101-1" } : await inLine({ op: "add", key, text, due: "", ...(space && { space }) });
    if (why || !id) {
      b.disabled = false;
      return void (wrong.textContent = UNCHANGED[why] ?? UNCHANGED.bad);
    }
    changes++;
    if (real) real = withTask(real, { op: "add", id, key, text, due: "", space });
    settle();
    render();
    sheet.close();
    aim(id);
    load();
  };
  openSheet("aim", "這句話是說哪件事？",
    h("ul", { class: "card rows pick" }, row(space, name, "不是單一件事"), things.map((t) => row(t.id, t.text, t.now))),
    h("div", { class: "acts" }, words && h("button", { class: "act", id: "aim-new", onclick: fresh }, "＋ 開成新的一件事")), state.promises.more > 0 && h("p", { class: "small" }, `清單上還有 ${state.promises.more} 件沒列出來。寫編號也可以。`), wrong);
}

function taskSheet(t) {
  const now = Date.now();
  openSheet("task", "這件事",
    h("p", { class: "say" }, t.text), h("p", { class: "small" }, [spaceOf(t), dueWords(t.due, now).text || "沒有期限"].filter(Boolean).join(" · ")),
    state.cards ? cardParts() : pageOf(t),
    h("div", { class: "acts" }, h("button", { class: "act main", onclick: () => changeTask({ op: "done", id: t.id }, t) }, "完成"),
      state.chat && state.cards ? h("button", { class: "act", id: "talk-about", onclick: () => { sheet.close(); goTo("chat"); chat.about(t.id); } }, "聊這件事")
        : state.chat && !t.platform && h("button", { class: "act", onclick: () => { sheet.close(); goTo("chat"); chat.write(`幫我處理 ${t.id}：${t.text}`); } }, `交給${state.chief}`),
      h("button", { class: "act", onclick: () => changeTask({ op: "drop", id: t.id }, t) }, "不做了")),
    h("h3", null, t.due ? "延到" : "什麼時候前"),
    whenButtons((due) => changeTask({ op: "due", id: t.id, due }, t)),
    t.due && h("div", { class: "acts" }, h("button", { class: "act plain", onclick: () => changeTask({ op: "due", id: t.id, due: "" }, t) }, "不要期限")));
  if (state.cards) showCard(t.id);
}

/** ``from``: something from outside that becomes a thing on the list. */
function addSheet(from) {
  const words = h("input", { type: "text", id: "task-text", maxlength: 300, placeholder: "要做什麼？", value: from?.text.slice(0, 300) ?? "", "aria-label": "要做什麼", enterkeyhint: "done", autocomplete: "off" });
  const add = (due) => {
    const text = words.value.trim();
    if (!text) return words.focus();
    const key = [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
    sheet.close();
    if (sampleNode) real = withTask(real, { op: "add", id: `C0-${key}`, text, due });
    else keepAdd({ key, text, due });
    settle();
    render();
    if (from) seeOutside(from, true);
    sendAdds();
  };
  words.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.isComposing || e.keyCode === 229) return;
    e.preventDefault(); // else it also presses what gets the focus next
    add("");
  });
  openSheet("task", "加一件事", words,
    h("div", { class: "acts" }, h("button", { class: "act main", onclick: () => add("") }, "加進去")),
    h("h3", null, "有期限的話，直接選"), whenButtons(add));
  words.focus();
}

/** New things that wait on this phone. Read anew each time: another open copy may have added
 *  or dropped some. What the phone would not store is only in ``unsaved``. */
function storedAdds() {
  const saved = cleanAdds(stored(ADDS_KEY));
  return [...saved, ...unsaved.filter((a) => !saved.some((x) => x.key === a.key))].filter((a) => !gone.has(a.key));
}

function keepAdd(a) {
  const rest = storedAdds().filter((x) => x.key !== a.key);
  unsaved = unsaved.filter((x) => x.key !== a.key);
  if (store(ADDS_KEY, [...rest, a])) return void (unsaved = []); // the others went with it
  unsaved.push(a);
  sayDone({ text: "手機存不下，加進去之前先別關掉小窗。" });
}

/** The laptop has it, or the owner does not want it any more. */
function dropAdd(key) {
  gone.add(key); // also when this cannot be stored
  unsaved = unsaved.filter((a) => a.key !== key);
  const rest = storedAdds();
  if (store(ADDS_KEY, rest.length ? rest : null)) unsaved = [];
}

/** Hands new things to the laptop, now or when it is there again. Each has the key of its
 *  tap, so however often it is sent, it is one thing. */
async function sendAdds() {
  if (adding || sampleNode) return;
  adding = true;
  let some = false;
  for (const { key } of storedAdds()) {
    const a = storedAdds().find((x) => x.key === key); // it may have been dropped meanwhile
    if (!a || a.why) continue;
    const { why, id } = await inLine({ op: "add", key, text: a.text, due: a.due });
    changes++;
    if (why === "away") break;
    if (why === "broken" || why === "owner") {
      askAgain = Date.now() + EVERY_MS / 2; // not at once: it would go round in circles
      if (why === "broken") sayDone({ text: UNCHANGED.broken });
      else some = true; // the next look says so
      break;
    }
    if (why) {
      // Its words stay until the owner drops it, which may have happened meanwhile.
      if (storedAdds().some((x) => x.key === key)) keepAdd({ ...a, why });
      continue;
    }
    some = true;
    if (real) {
      real = withTask(withTask(real, { op: "done", id }), { op: "add", id, key, text: a.text, due: a.due });
      store(COPY_KEY, real);
    }
    dropAdd(key);
    if (!undone) sayDone({ text: `加進去了：${a.text}` });
  }
  adding = false;
  settle();
  render();
  if (some) load();
}

// --- sheets -------------------------------------------------------------------------

const sheet = $("sheet");
function openSheet(kind, title, ...body) {
  sheet.dataset.kind = kind;
  if (kind !== "quota") openVendor = "";
  const focus = sheet.open && document.activeElement?.id === "close-sheet";
  sheet.replaceChildren(
    h("div", { class: "top" }, h("h2", { id: "sheet-title" }, title), h("button", { class: "act", id: "close-sheet", onclick: () => sheet.close() }, "關閉")),
    ...body.flat().filter(Boolean));
  if (!sheet.open) sheet.showModal();
  else if (focus) $("close-sheet").focus({ preventScroll: true });
}
sheet.addEventListener("close", () => {
  openVendor = "";
});
sheet.addEventListener("click", (e) => {
  if (e.target !== sheet) return; // the backdrop belongs to the dialog itself
  const box = sheet.getBoundingClientRect();
  if (e.clientY < box.top || e.clientX < box.left || e.clientX > box.right) sheet.close();
});

function sayTo(need, choice) {
  const line = sayLine(need, choice);
  const address = webLink(state.chat_url);
  const done = h("p", { class: "small", role: "status" }, "小窗只能看，在聊天說了才算數。");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(line);
      done.textContent = "已複製，到聊天貼上送出就好。";
    } catch {
      done.textContent = "複製不了，長按上面那句就能選起來。";
    }
  };
  openSheet("say", "在聊天裡說這句", h("p", { class: "say" }, line), done,
    h("div", { class: "acts" },
      // A real link, so the phone opens it even when copying takes a moment.
      address ? h("a", { class: "act main", href: address, target: "_blank", rel: "noopener noreferrer", onclick: copy }, "複製並打開聊天")
        : h("button", { class: "act main", onclick: copy }, "複製這句")));
}

function quotaSheet(vendor) {
  const now = Date.now();
  const s = vendor.split;
  const split = s && [
    ["你自己用的", s.exact ? `${s.owner}%` : `至少 ${s.owner}%`],
    ["平台用的", s.exact ? `${s.platform}%` : `最多 ${s.platform}%`],
    s.unknown > 0 && ["分不出來", `${s.unknown}%`],
  ].filter(Boolean);
  const live = vendor.windows.some((w) => w.window === "weekly" && quotaView(w, now, "used").known);
  openVendor = vendor.id;
  openSheet("quota", vendor.name,
    vendor.windows.map((w) => {
      const v = quotaView(w, now, look.quota);
      return h("div", { class: "card block" },
        h("div", { class: "pair" }, h("b", null, WINDOWS[w.window]), h("span", { class: v.low ? "warn" : "" }, v.text)),
        v.known && meter(v), h("div", { class: "small" }, v.note));
    }),
    split && live && h("div", { class: "card block" }, h("b", null, "這週是誰用的"), split.map(([k, v]) => h("div", { class: "pair" }, h("span", null, k), h("span", null, v))), !s.exact && h("div", { class: "small" }, "這是估計。")));
}

function choices(name, legend, table, extra, change = (id) => setLook({ [name]: id }), now = look[name]) {
  return h("fieldset", null, h("legend", null, legend),
    h("div", { class: Object.keys(table).length === 2 ? "choices two" : "choices" }, Object.entries(table).map(([id, label]) =>
      h("label", null, h("input", { type: "radio", id: `${name}-${id}`, name, value: id, checked: now === id, onchange: () => change(id) }),
        h("span", null, extra?.(id), label)))));
}

function toggle(label, checked, onchange) {
  return h("label", { class: "switch" }, h("input", { type: "checkbox", role: "switch", checked, "aria-label": label, onchange: (e) => onchange(e.target.checked) }), h("i"));
}

function lookSheet(focus) {
  const swatch = (id) => {
    const dot = h("i", { class: "dot" });
    const c = PALETTES[id].light;
    dot.style.background = `linear-gradient(135deg, ${c.bg} 50%, ${c.me} 50%)`;
    return dot;
  };
  const move = (id, by) => {
    const order = [...look.order];
    const i = order.indexOf(id);
    [order[i], order[i + by]] = [order[i + by], order[i]];
    setLook({ order });
    lookSheet(`move-${id}-${by}`);
  };
  const arrow = (id, by, i) => h("button", { class: "round", id: `move-${id}-${by}`, disabled: i + by < 0 || i + by >= look.order.length, "aria-label": `${SECTIONS[id]}往${by < 0 ? "上" : "下"}移`, onclick: () => move(id, by) }, by < 0 ? "↑" : "↓");
  const at = sheet.open ? sheet.scrollTop : 0;
  openSheet("look", "外觀",
    choices("layout", "版面", LAYOUTS, null, (id) => { setLook(withLayout(look, id)); lookSheet(`layout-${id}`); }), // the order below may be another one now
    choices("palette", "配色", Object.fromEntries(Object.entries(PALETTES).map(([id, p]) => [id, p.name])), swatch),
    choices("scheme", "亮或暗", SCHEMES),
    choices("size", "字的大小", SIZES),
    choices("quota", "額度顯示", QUOTAS),
    state?.chat && choices("start", "打開時先看", STARTS),
    state?.chat && ("speechSynthesis" in window || state.speaker) && choices("read", "回覆唸出來", READS),
    state?.chat && Object.keys(voicesOf(state)).length > 0 && choices("voice", "唸的聲音", voicesOf(state), null, undefined, voiceNow(state, look.voice)),
    state?.chat && state.voice_credit && h("p", { class: "small" }, `聲音：${state.voice_credit}`),
    state?.voice && choices("pause", "對話時停多久算說完", PAUSES),
    state?.chat && h("div", { class: "card spaced" }, h("div", { class: "line" }, h("span", null, "按下答案後留 4 秒可以取消"), toggle("按下答案後留 4 秒可以取消", look.undo, (on) => setLook({ undo: on }))),
      state.voice && h("div", { class: "line" }, h("span", null, "說完直接送出，不先看文字"), toggle("說完直接送出，不先看文字", look.handsfree, (on) => setLook({ handsfree: on }))),
      state.voice && h("div", { class: "line" }, h("span", null, "對話時直接開口就能插話"), toggle("對話時直接開口就能插話", look.barge, (on) => setLook({ barge: on })))),
    h("fieldset", null, h("legend", null, "首頁放什麼"),
      h("div", { class: "card" },
        look.order.map((id, i) => h("div", { class: "line" }, h("span", null, SECTIONS[id]), arrow(id, -1, i), arrow(id, 1, i),
          id === "needs" ? h("span", { class: "small fixed" }, "固定") : toggle(`顯示${SECTIONS[id]}`, !look.hidden.includes(id), (on) => setLook({ hidden: on ? look.hidden.filter((x) => x !== id) : [...look.hidden, id] })))))),
    h("p", { class: "small" }, "設定只存在這支手機。"),
    h("div", { class: "acts" }, h("button", { class: "act", onclick: () => { setLook(DEFAULT_LOOK); lookSheet(); } }, "全部改回預設")));
  sheet.scrollTop = at;
  const target = focus && $(focus);
  if (target) (target.disabled ? target.parentElement.querySelector(".round:not(:disabled)") : target)?.focus({ preventScroll: true });
}

// --- home or chat --------------------------------------------------------------------

function show(to) {
  const moved = to !== view;
  view = to;
  document.body.dataset.view = to;
  $("switch").setAttribute("aria-label", to === "chat" ? "回小窗首頁" : "打開聊天");
  chat.show(to === "chat");
  if (to === "home" && moved) scrollTo(0, 0);
}

/** The phone's back button goes from the chat to the home view. */
function goTo(to) {
  if (to === view) return;
  try {
    if (to === "home" && history.state?.fromHome) return history.back();
    if (to === "chat") history.pushState({ fromHome: true }, "", "#chat");
    else history.replaceState(null, "", location.pathname);
  } catch {
    /* the preview has no address of its own */
  }
  show(to);
  render();
}

// --- data ---------------------------------------------------------------------------

async function load() {
  if (sampleNode) {
    const s = JSON.parse(sampleNode.textContent);
    real = shiftTimes(real ?? s, Date.now() - new Date((real ?? s).at).getTime());
    settle();
    return void render();
  }
  if (looking) render(); // the phone may have slept since that request went out
  return (looking ??= fetchState().finally(() => (looking = null)));
}

async function fetchState() {
  loading = true;
  $("refresh").classList.add("busy");
  let seen;
  do {
    seen = changes;
    try {
      render(); // the phone may have slept: what is on the screen can be hours old
      const res = await fetch("api/state", { cache: "no-store", signal: AbortSignal.timeout(WAIT_MS) });
      if (res.status === 403) {
        real = null; // not the owner's sign-in any more: forget the copy too
        chat.forget();
        store(COPY_KEY, null);
        away = "這個小窗只給主人看。請確認手機的 Tailscale 登入。";
      } else if (!res.ok) {
        away = "小窗的程式沒有回應。";
      } else {
        const fresh = await res.json();
        if (seen !== changes) continue; // from before a change: it would show the old list
        if (fresh.version !== VERSION) {
          away = "小窗更新過了，關掉再打開一次。";
        } else {
          real = fresh;
          store(SEEN_KEY, stillSeen(seenOutside(), fresh.outside));
          away = "";
          store(COPY_KEY, real);
        }
      }
    } catch {
      away = "連不到筆電，它可能睡著了。";
    }
  } while (seen !== changes);
  settle();
  loading = false;
  $("refresh").classList.remove("busy");
  render();
  if (!away && Date.now() >= askAgain && storedAdds().some((a) => !a.why)) sendAdds();
}

function start() {
  applyLook();
  const talk = $("sample-talk");
  const pins = {
    find: (card, message, text) => state?.pins?.items.find((x) => x.card === card && x.message === message && x.text === [...text.replace(/\s+/g, " ")].slice(0, 500).join("") /* as pins.py cuts it */),
    add: (what) => handPin({ op: "pin", ...what }),
    drop: (id) => handPin({ op: "unpin", id }),
  };
  chat = makeChat({ h, pins, went: () => goTo("chat"), stored, store, open: openCard, choose: aimSheet, look: (src, link, back) => openSheet("photo", "照片", h("img", { class: "photo", src, alt: link ? "總管給的圖" : "你送的照片" }), link && h("div", { class: "acts" }, link, back && h("button", { class: "act", onclick: back }, "回到檔案"))), sample: talk && JSON.parse(talk.textContent), changed: (why) => (why === "owner" ? load() : render()) });
  const kept = makeKept({ h, openSheet, closeSheet: () => sheet.close(), goTo, write: (text) => chat.write(text), everyday: () => state.cards && chat.about(""), lost: load, projects: () => listed(state?.spaces)?.map((s) => s.name) ?? [], sample: Boolean(sampleNode) });
  const find = makeFind({ files: () => files, pinned: () => state?.pins?.items ?? [], pinsBroken: () => state?.pins?.ok === false, unpin: pins.drop, h, openSheet, closeSheet: () => sheet.close(), openCard, chat, goTo, lost: load, kept: { open: kept.open, offered: () => state?.facts === true }, sample: Boolean(sampleNode) });
  const files = makeFiles({ h, openSheet, chat, clock, jump: find.jump, lost: load, sample: talk && JSON.parse(talk.textContent) });
  $("open-find").addEventListener("click", () => find.open());
  show("home");
  if (!sampleNode) {
    const copy = stored(COPY_KEY);
    if (copy?.version === VERSION) real = copy;
  }
  $("refresh").addEventListener("click", load);
  addEventListener("storage", (e) => {
    if (e.key !== ADDS_KEY) return;
    settle();
    render();
  });
  $("switch").addEventListener("click", () => goTo(view === "chat" ? "home" : "chat"));
  $("peek").addEventListener("click", () => {
    chat.toNews();
    goTo("chat");
  });
  $("send").addEventListener("click", () => {
    const { act } = $("send").dataset;
    if (act === "stop") chat.stop();
    else if (act !== "send") chat.speak(act);
    else if (chat.submit()) goTo("chat");
  });
  addEventListener("popstate", () => { show(location.hash === "#chat" && state?.chat ? "chat" : "home"); render(); });
  $("open-look").addEventListener("click", () => lookSheet());
  darkPhone.addEventListener("change", applyLook);
  if (sampleNode) new MutationObserver(applyLook).observe(document.documentElement, { attributeFilter: ["data-theme"] });
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && load());
  setInterval(() => document.visibilityState === "visible" && load(), EVERY_MS);
  if (!sampleNode && "serviceWorker" in navigator) keepPage();
  try {
    settle();
    render();
  } catch {
    state = real = null; // a damaged copy: forget it, the laptop has the real one
    store(COPY_KEY, null);
  }
  // A notification leads to #chat; the owner may also want to start there.
  if (state?.chat && (location.hash === "#chat" || look.start === "chat")) show("chat");
  const first = !state;
  load().then(() => first && state?.chat && (location.hash === "#chat" || look.start === "chat") && show("chat"));
}

/** Keeps the page for offline use, and moves to a new version as a whole. */
async function keepPage() {
  const had = Boolean(navigator.serviceWorker.controller);
  const swapped = () => {
    if (!had) return;
    if (chat.speaking()) return void setTimeout(swapped, 1000); // a recording, or the rest of an answer, would be lost
    if (pending.length || undone || unsaved.length) return void setTimeout(swapped, 1000);
    const busy = sheet.open ? [sheet, "close"] : document.activeElement === $("say") ? [$("say"), "blur"] : null;
    if (busy) busy[0].addEventListener(busy[1], swapped, { once: true });
    else location.reload();
  };
  navigator.serviceWorker.addEventListener("controllerchange", swapped);
  try {
    const reg = await navigator.serviceWorker.register("sw.js");
    const swap = () => reg.waiting?.postMessage("use-new-version");
    reg.addEventListener("updatefound", () => reg.installing?.addEventListener("statechange", swap));
    swap();
  } catch {
    /* no offline page, everything else works */
  }
}
start();
