// "Find what was said before": the sheet behind the magnifier. The laptop searches
// (panel/find.py); without it, the words that are still on this phone.
import { clock, gist } from "./model.js";

const FIND_WAIT_MS = 45_000; // the laptop may look for several words one after the other
const FIND_WHY = { words: "再加一個詞，例如「上個月 民宿」。", broken: "清單現在讀不了，等一下再找。", refused: "OpenClaw 現在找不了，等一下再試。" };

/** ``openSheet``, ``closeSheet``, ``openCard``: see app.js. ``chat`` knows what is on the phone. */
export function makeFind({ h, openSheet, closeSheet, openCard, chat, goTo, lost, kept, files, pinned, pinsBroken, unpin, sample }) {
  let words = "";
  let where = null; // a space's id; null: everywhere
  let asked = 0; // an answer to an older question is dropped
  let last = null; // what was found, to come back to

  async function ask(what, body) {
    try {
      const res = await fetch(`api/chat/${what}`, { method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" }, body: JSON.stringify(body), signal: AbortSignal.timeout(FIND_WAIT_MS) });
      const got = await res.json();
      if (got.why === "owner") lost(); // looks again, and then all of it goes
      return got.why === "owner" ? { why: "away" } : got;
    } catch {
      return { why: "away" };
    }
  }

  const row = (title, text, go, note = "") => h("li", null, h("button", { class: "what", onclick: go }, h("span", { class: "small" }, title), h("span", null, text), note && h("span", { class: "small" }, note)));
  const nameOf = (hit) => (hit.card ? chat.titleOf(hit.card) : "日常");
  const list = (title, rows) => rows.length > 0 && [h("h3", null, title), h("ul", { class: "card pick found" }, rows)];

  function open() {
    asked++;
    last = null;
    words = "";
    where = null;
    draw();
    document.getElementById("find-words").focus();
  }

  function draw() {
    const input = h("input", { id: "find-words", type: "search", value: words, maxlength: "200", placeholder: "例如：上個月 民宿", "aria-label": "要找的話", enterkeyhint: "search", autocomplete: "off" });
    const form = h("form", { class: "find", role: "search" }, input, h("button", { class: "act main" }, "找"));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      words = input.value.trim();
      input.blur(); // the keyboard would cover what is found
      search();
    });
    const spaces = chat.spaces();
    const chips = [{ id: null, name: "全部" }, ...spaces].map((s) => h("button", { class: "act", "aria-pressed": String(s.id === where), onclick: () => {
      where = s.id;
      last = null;
      words = input.value.trim();
      draw();
    } }, s.name));
    openSheet("find", "找以前聊過的", form, spaces.length > 1 && h("div", { class: "acts" }, chips), h("div", { id: "found", role: "status" }));
    if (last) show();
    else search();
  }

  const hits = (title, found) => list(title, found.map((x) => row(`${nameOf(x)}，${clock(x.at, Date.now())}`, gist(x.text, 160), () => jump(x), x.who === "me" ? "你說的" : "")));

  const put = (...rows) => document.getElementById("found")?.replaceChildren(...rows.flat(2).filter(Boolean));

  function pinRow(x) {
    const li = row(`${x.card ? chat.titleOf(x.card) : "日常"}，${clock(x.said, Date.now())}`, x.text, () => jump({ card: x.card, id: x.message, session: x.session }), x.who === "me" ? "你說的" : "");
    const down = h("button", { class: "act down", "aria-label": `拿下：${gist(x.text, 40)}`, onclick: async () => {
      down.disabled = true;
      const why = await unpin(x.id);
      if (why) [down.disabled, down.textContent] = [false, why];
      else li.replaceChildren(h("p", { class: "small", role: "status" }, "拿下了"));
    } }, "拿下");
    li.append(down);
    li.classList.add("pinned");
    return li;
  }

  /** Before anything is asked: what was decided, and where each matter was talked about. */
  function contents() {
    const here = (x) => where === null || x.space === where;
    const decided = chat.decided().filter(here).slice(0, 8);
    const parts = chat.sections().filter(here).slice(0, 30);
    put(h("div", { class: "acts" }, h("button", { class: "act", onclick: () => files().open(where) }, "檔案"), kept.offered() && h("button", { class: "act", onclick: () => kept.open(where && chat.titleOf(where)) }, "總管記住的事")),
      pinsBroken() && h("p", { class: "small warn" }, "釘住的那幾句現在讀不了，沒有不見。"),
      list("你釘住的", pinned().map((x) => ({ x, home: chat.homeOf(x.card) })).filter(({ home }) => where === null || home === where).map(({ x }) => pinRow(x))),
      list("決定過的事", decided.map((d) => row(d.title, d.text, () => openCard(d.id, d.title)))),
      list("最近聊的", parts.map((s) => row(`${s.name}，${clock(s.at, Date.now())}`, s.title, () => jump(s)))),
      !decided.length && !parts.length && !pinned().length && h("p", { class: "small" }, "打幾個字就能找，也可以說時間，例如「昨天」「上個月」「11 月」。"));
  }

  async function search() {
    last = null;
    const mine = ++asked;
    if (!words) return contents();
    const phone = chat.here(words).filter((x) => where === null || x.space === where);
    put(h("p", { class: "small" }, "正在找…"), hits("這支手機上的", phone));
    let got = sample ? { why: "sample" } : await ask("find", { text: words, ...(where !== null && { space: where }) });
    if (mine !== asked) return;
    if (got.why === "away" || got.why === "sample") got = { ...got, found: phone, things: [], phone: got.why === "away" };
    last = got;
    show();
  }

  function show() {
    const { found = [], things = [], near, when, full, phone, why } = last;
    if (why && !phone && !sample) return put(h("p", { class: "small warn" }, FIND_WHY[why] ?? FIND_WHY.refused));
    put(phone && h("p", { class: "small warn" }, "連不到筆電，只找了還在這支手機上的。"),
      when && h("p", { class: "small" }, `只看${when}的。`),
      list("清單上的事", things.map((t) => row(t.title, t.line || "打開看看", () => openCard(t.id, t.title)))),
      near && found.length > 0 && h("p", { class: "small" }, "沒有一句同時有這些字，這些最接近。"),
      hits("聊過的", found),
      full && found.length > 0 && h("p", { class: "small" }, "找到很多，這裡只有最像的。多打一個詞會更準。"),
      !found.length && !things.length && h("p", { class: "small" }, full && when ? "這段時間裡沒有找到，但可能漏了。多打一個詞再試。" : "找不到。換個說法，或少打幾個字試試。"));
  }

  /** To the place itself when it is on the screen's part of the chat, else what stood around it. */
  function jump(x, from) {
    if (chat.has(x)) {
      closeSheet();
      goTo("chat");
      return void chat.jump(x);
    }
    around(x, from);
  }

  async function around(x, from) {
    const mine = ++asked;
    const talk = h("ol", { class: "talk" });
    const line = h("p", { class: "small", role: "status" }, "正在打開…");
    const more = (way, text) => h("button", { class: "act", hidden: true, onclick: () => page(way) }, text);
    const ways = { older: more("older", "更早的"), newer: more("newer", "更晚的") };
    const pages = {};
    const back = h("button", { class: "act", onclick: () => (asked++, from ? from() : draw()) }, from ? "回到檔案" : "回到找到的");
    openSheet("find", nameOf(x), h("div", { class: "acts" }, back, h("button", { class: "act", onclick: () => { closeSheet(); goTo("chat"); chat.about(x.card); } }, "接著聊這件事")), line, ways.older, talk, ways.newer);
    const add = (got, way) => {
      const rows = got.messages.map((m) => {
        const el = chat.row({ ...m, card: x.card, session: x.session });
        if (m.id === x.id) el.classList.add("hit");
        return el;
      });
      if (way === "older") talk.prepend(...rows);
      else talk.append(...rows);
      for (const w of way ? [way] : ["older", "newer"]) {
        pages[w] = got[w];
        ways[w].hidden = !got[w];
      }
    };
    async function page(way) {
      ways[way].disabled = true;
      const got = await ask("around", { card: x.card, page: pages[way] });
      if (mine !== asked) return;
      ways[way].disabled = false;
      line.textContent = got.why ? "現在讀不到，再按一次試試。" : "";
      const top = talk.getBoundingClientRect().bottom;
      if (!got.why) add(got, way);
      // What was being read stays where it was.
      if (way === "older") talk.closest("dialog")?.scrollBy(0, talk.getBoundingClientRect().bottom - top);
    }
    const got = await ask("around", { card: x.card, id: x.id, session: x.session ?? "" });
    if (mine !== asked) return;
    if (got.why || !got.messages.length) return void (line.textContent = got.why === "away" ? "連不到筆電，等一下再試。" : "這段已經讀不到了。");
    line.textContent = "";
    add(got);
    talk.querySelector(".hit")?.scrollIntoView({ block: "center" });
  }

  return { open, jump };
}
