// "What the chief remembers": looking at the facts, and putting them right by hand.
// The laptop keeps them (docs/facts.md); nothing of it stays on this phone.

const KEPT_WAIT_MS = 25_000;
const KEPT_WHY = { changed: "它剛剛被改過，先看看現在的樣子。", twice: "這個名字在檔案裡寫了兩次，不確定是哪一個。請總管整理一下再改。", nothing: "沒有可以復原的改動。", away: "連不到筆電，等一下再試。", nofacts: "筆電上還沒打開記憶。" };
const OF_PROJECT = "專案：";

export function makeKept({ h, openSheet, closeSheet, goTo, write, everyday, lost, projects, sample }) {
  let facts = null;
  let topics = [];
  let space = null; // a project's name; "": what is for everything; null: all
  let asked = 0;
  let taken = null; // the fact that was just removed: { name }

  async function ask(path, body) {
    if (sample) return sampleKept(body);
    try {
      const res = await fetch(`api/${path}`, { method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" }, body: JSON.stringify(body), signal: AbortSignal.timeout(KEPT_WAIT_MS) });
      const got = await res.json();
      if (got.why === "owner") lost();
      return got;
    } catch {
      return { why: "away" };
    }
  }

  /** ``at``: the space the owner looks at, by name. */
  async function open(at = null) {
    [facts, taken, space] = [null, null, at];
    const mine = ++asked;
    draw("正在讀…");
    const got = await ask("facts", {});
    if (mine !== asked || !showing()) return;
    if (!got.why) [facts, topics] = [got.facts, got.topics];
    draw(got.why ? KEPT_WHY[got.why] ?? "現在讀不到，等一下再試。" : "");
  }

  const showing = () => document.querySelector("dialog[open] #kept");
  const seenOf = ({ topic, text }) => ({ topic, text });
  const homeOf = (f) => (f.topic.startsWith(OF_PROJECT) ? f.topic.slice(OF_PROJECT.length) : "");

  function draw(line = "") {
    const names = [...new Set([...projects(), ...(facts ?? []).map(homeOf).filter(Boolean)])];
    const chips = [[null, "全部"], ["", "每個地方都用"], ...names.map((n) => [n, n])].map(([id, name]) => h("button", { class: "act", "aria-pressed": String(id === space), onclick: () => { space = id; draw(); } }, name));
    const here = (facts ?? []).filter((f) => space === null || homeOf(f) === space);
    const groups = Map.groupBy ? Map.groupBy(here, (f) => f.topic) : here.reduce((m, f) => m.set(f.topic, [...(m.get(f.topic) ?? []), f]), new Map());
    openSheet("find", "總管記住的事",
      h("div", { id: "kept" },
        line && h("p", { class: "small", role: "status" }, line),
        taken && h("div", { class: "acts" }, h("span", { class: "small" }, `刪掉了「${taken.name}」`), h("button", { class: "act", onclick: () => change({ op: "undo", name: taken.name, seen: null }, "放回去了。") }, "復原")),
        names.length > 0 && h("div", { class: "acts" }, chips),
        [...groups].flatMap(([topic, some]) => [h("h3", null, topic || "其他"), h("ul", { class: "card pick found" }, some.map((f) => h("li", null, h("button", { class: "what", onclick: () => one(f) }, h("span", { class: "small" }, f.name), h("span", null, f.text)))))]),
        facts && !here.length && h("p", { class: "small" }, "這裡還沒有。在聊天說「記住…」就會記下來。")));
  }

  function one(f, line = "") {
    openSheet("find", "總管記住的事",
      h("div", { id: "kept" },
        h("div", { class: "acts" }, h("button", { class: "act", onclick: () => draw() }, "回到全部")),
        line && h("p", { class: "small warn", role: "status" }, line),
        h("p", { class: "say" }, h("b", null, f.name), h("br"), f.text),
        h("p", { class: "small" }, [f.date && `${f.date} 記下`, f.also.length > 0 && `也叫：${f.also.join("、")}`, homeOf(f) ? `只在「${homeOf(f)}」用` : "每個地方都用"].filter(Boolean).join("，")),
        h("div", { class: "acts" },
          h("button", { class: "act main", onclick: () => { closeSheet(); goTo("chat"); write(`把你記住的「${f.name}」改成 `); everyday(); } }, "改內容"),
          h("button", { class: "act", onclick: () => change({ op: "undo", name: f.name, seen: seenOf(f) }, "回到改之前了。", f) }, "回到上一次"),
          h("button", { class: "act", onclick: () => change({ op: "remove", name: f.name, seen: seenOf(f) }, "", f) }, "刪掉")),
        topics.some((t) => t !== f.topic) && [h("h3", null, "換到"), h("div", { class: "acts" }, topics.filter((t) => t !== f.topic).map((t) => h("button", { class: "act", onclick: () => change({ op: "move", name: f.name, seen: seenOf(f), topic: t }, `換到「${t}」了。`, f) }, t)))]));
  }

  async function change(what, done, f = null) {
    const mine = ++asked;
    for (const b of document.querySelectorAll("#kept button")) b.disabled = true;
    const got = await ask("fact", what);
    if (mine !== asked || !showing()) return;
    if (!got.why) {
      [facts, topics] = [got.facts, got.topics];
      // Taking back the first thing it wrote down leaves nothing: that can be brought back too.
      const gone = !facts.some((x) => x.name === what.name);
      taken = gone ? { name: what.name } : null;
      return draw(gone ? "" : done);
    }
    const why = KEPT_WHY[got.why] ?? "現在改不了，等一下再試。";
    if (got.why !== "changed") return f ? one(f, why) : draw(why);
    const now = await ask("facts", {});
    if (mine !== asked || !showing()) return;
    if (!now.why) [facts, topics] = [now.facts, now.topics];
    taken = null;
    draw(why);
  }

  let kept = [["路由器", "ASUS BE92U", "家裡", ["wifi", "分享器"]], ["車站", "走路 10 分鐘以內", "專案：春天的旅行", []], ["咖啡", "不加糖", "習慣", []]].map(([name, text, topic, also]) => ({ name, text, topic, also, date: "2026-12-26" }));
  let before = null;
  function sampleKept({ op, name, topic }) {
    const was = kept;
    if (op === "undo" && !before) return { why: "nothing" };
    if (op === "undo") kept = before;
    if (op === "remove") kept = kept.filter((f) => f.name !== name);
    if (op === "move") kept = kept.map((f) => (f.name === name ? { ...f, topic } : f));
    if (op) before = was;
    return { facts: kept, topics: ["家裡", "習慣", "專案：春天的旅行"] };
  }

  return { open };
}
