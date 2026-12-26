// The files of the chat: what the chief made can be opened, what the owner sent leads back to
// where it was said. OpenClaw keeps them; the list is asked for each time.

const FILES_WAIT_MS = 45_000; // the laptop asks about several conversations
const FILES_WHY = { away: "連不到筆電，等一下再試。", broken: "清單現在讀不了，等一下再試。" };

export function makeFiles({ h, openSheet, chat, clock, jump, lost, sample }) {
  let all = null;
  let more = false;
  let space = null; // null: everywhere; "": everyday
  let asked = 0;

  async function open(at = null) {
    [all, more, space] = [null, false, at];
    const mine = ++asked;
    draw("正在讀…");
    let got;
    if (sample) got = { items: [sample, ...sample.others].flatMap((t) => t.messages.flatMap((m) => (m.given ?? []).map((file) => ({ card: t.card ?? "", space: t.space ?? "", title: t.title, id: m.id, who: m.who, at: m.at, file })))), more: false };
    else {
      try {
        const res = await fetch("api/files", { method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" }, body: "{}", signal: AbortSignal.timeout(FILES_WAIT_MS) });
        got = await res.json();
        if (got.why === "owner") lost();
      } catch {
        got = { why: "away" };
      }
    }
    if (mine !== asked || !document.querySelector("dialog[open] #files")) return;
    if (!got.why) [all, more] = [got.items, got.more];
    draw(got.why ? FILES_WHY[got.why] ?? FILES_WHY.away : "");
  }

  const back = () => draw();

  function draw(line = "") {
    const chips = chat.spaces().map((s) => [s.id, s.name]);
    const here = (all ?? []).filter((f) => space === null || f.space === space);
    const rows = (some) => some.map((f) => h("li", null,
      h("button", { class: "what", onclick: () => jump(f, back), disabled: !f.id },
        h("span", { class: "small" }, `${f.card ? f.title || chat.titleOf(f.card) : "日常"}${f.at && `，${clock(f.at, Date.now())}`}`), f.who === "me" && h("span", null, f.file.name)),
      f.who === "them" && h("div", { class: "files" }, chat.given(f.card, f.file, back))));
    const part = (title, some) => some.length > 0 && [h("h3", null, title), h("ul", { class: "card pick found" }, rows(some))];
    openSheet("find", "檔案",
      h("div", { id: "files" },
        line && h("p", { class: "small", role: "status" }, line),
        chips.length > 1 && h("div", { class: "acts" }, [[null, "全部"], ...chips].map(([id, name]) => h("button", { class: "act", "aria-pressed": String(id === space), onclick: () => { space = id; draw(line); } }, name))),
        part("總管做的", here.filter((f) => f.who === "them")),
        part("傳給總管的", here.filter((f) => f.who === "me")),
        all && !here.length && h("p", { class: "small" }, "這裡還沒有檔案。"),
        more && h("p", { class: "small" }, "檔案很多，這裡只列比較新的。")));
  }

  return { open };
}
