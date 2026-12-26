"use strict";
const $ = (id) => document.getElementById(id);
const ticket = location.hash.slice(1);
let word = sessionStorage.getItem("word") || ""; // a reload keeps working
history.replaceState(null, "", "/");

const inputs = new Map(); // question id -> {q, row, el, bad}
let now = null; // the last state
let touched = false; // something on the page differs from what is saved
let waiting = {}; // vendor -> when its sign-in was opened

async function enter() {
  if (!ticket) return;
  const res = await fetch("/api/enter", { method: "POST", headers: { "X-Setup": ticket } });
  if (res.ok) sessionStorage.setItem("word", word = (await res.json()).word);
}

async function call(path, body) {
  const res = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: { "X-Setup": word, "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
  return { ok: res.ok, data: await res.json() };
}

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function field(q, value) {
  if (q.kind === "switch") return el("input", { type: "checkbox", checked: value });
  if (q.kind === "choice") {
    const box = el("select", {}, ...q.choices.map(([v, t]) => el("option", { value: v }, t)));
    box.value = value;
    return box;
  }
  const text = q.kind === "list" ? value.join(", ") : value;
  return el("input", { type: q.kind === "time" ? "time" : "text", value: text, autocomplete: "off", spellcheck: false });
}

function read({ q, el: box }) {
  if (q.kind === "switch") return box.checked;
  if (q.kind === "list") return box.value.split(/[,，\s]+/).filter(Boolean);
  return box.value.trim();
}

function build(state) {
  for (const [group, title] of Object.entries(state.groups)) {
    const mine = state.questions.filter((q) => q.group === group);
    if (!mine.length) continue;
    const card = el("div", { className: "card" });
    const more = el("details", {}, el("summary", {}, "更多選項"));
    for (const q of mine) {
      let value = state.answers[q.id];
      if (q.id === "timezone" && !state.saved) value = Intl.DateTimeFormat().resolvedOptions().timeZone || value;
      const box = field(q, value);
      box.id = `q-${q.id}`;
      box.setAttribute("aria-describedby", `h-${q.id}`);
      if (q.id.endsWith("_model")) box.placeholder = state.suggested[q.id.replace("_model", "")];
      if (q.id === "assistant_name") box.placeholder = "總管";
      const help = el("span", { className: "help", id: `h-${q.id}` }, q.help);
      if (q.cost) help.append(q.help ? "。" : "", el("span", { className: "cost" }, q.cost));
      const bad = el("span", { className: "bad" });
      bad.setAttribute("role", "alert");
      const row = el("label", { className: "row" }, el("span", { className: "text" }, el("b", {}, q.label), help), box, bad);
      box.addEventListener("input", () => { touched = true; bad.textContent = ""; show(); });
      inputs.set(q.id, { q, row, el: box, bad });
      (q.advanced ? more : card).append(row);
    }
    if (more.children.length > 1) card.append(more);
    $("form").append(el("fieldset", {}, el("legend", {}, title), card));
  }
}

const vendors = (state) => state.questions.filter((q) => ["chatgpt", "claude", "github"].includes(q.id) && state.answers[q.id]);
const missing = (state) => vendors(state).filter((q) => state.signed[q.id] !== "yes");

function signs(state) {
  const chosen = vendors(state);
  $("signs").hidden = !(state.can_connect && chosen.length);
  $("sign-rows").replaceChildren(...chosen.map((q) => {
    const status = state.signed[q.id];
    const text = el("span", { className: "text" }, el("b", {}, q.id === "github" ? "GitHub" : q.label));
    if (status === "yes") {
      return el("div", { className: "row" }, text, el("span", { className: "yes" }, "✓ 登入好了"));
    }
    if (status === "missing") {
      const link = el("a", { className: "act main", href: "https://cli.github.com", target: "_blank", rel: "noreferrer" }, "打開官方下載頁");
      text.append(el("span", { className: "help" }, "先裝 GitHub CLI，裝好後這裡會自己更新"));
      return el("div", { className: "row" }, text, link);
    }
    const opened = waiting[q.id];
    if (opened) {
      text.append(el("span", { className: "help" }, opened.command
        ? "這台電腦打不開終端機，請自己貼上這一行：" : "登入視窗打開了，照它的畫面做，做完會自己更新"));
      if (opened.command) text.append(el("code", {}, opened.command));
    }
    const button = el("button", { type: "button", className: "act main" }, opened ? "再開一次" : "登入");
    button.addEventListener("click", async () => {
      const { data } = await call("/api/connect", { vendor: q.id });
      waiting[q.id] = { at: Date.now(), command: data.opened ? "" : data.command };
      signs(now);
    });
    return el("div", { className: "row" }, text, button);
  }));
}

/** A QR code as one picture: white with a border of 4, dark squares on top, in any theme. */
function code(rows, name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const path = document.createElementNS(ns, "path");
  svg.setAttribute("viewBox", `-4 -4 ${rows.length + 8} ${rows.length + 8}`);
  svg.setAttribute("class", "code");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", name);
  path.setAttribute("fill", "#000");
  path.setAttribute("shape-rendering", "crispEdges");
  path.setAttribute("d", rows.flatMap((row, y) => row.map((on, x) => (on ? `M${x} ${y}h1v1h-1z` : ""))).join(""));
  svg.append(path);
  return svg;
}

const PHONE = { // state -> what to say, and what to do
  "": ["正在看 Tailscale 裝好了沒有…"],
  missing: ["這台電腦要先裝 Tailscale（免費）。它讓你的手機連回這台電腦，別人連不到。裝好後這裡會自己更新。", "打開官方下載頁", "https://tailscale.com/download"],
  off: ["Tailscale 裝了但沒有連線。打開它，按 Connect。"],
  login: ["用 Google、Apple 或 Microsoft 帳號登入 Tailscale。手機上等一下要用同一個帳號。"],
  consent: ["Tailscale 要你同意一次：讓你自己的裝置用加密的網址連進來。按 Enable，再回來這裡。", "打開 Tailscale 的同意頁"],
  failed: ["Tailscale 連上了，但手機用的網址設不起來。按下面的「檢查並修好」再試一次。"],
};

let shownPhone = "";
function phoneCard(state) {
  $("phone").hidden = !(state.answers.phone && state.installed);
  const p = state.phone;
  const key = JSON.stringify([p.state, p.url, p.link]);
  if (key === shownPhone) return;
  shownPhone = key;
  const [what, label, link] = PHONE[p.state] || PHONE[""];
  $("phone-what").textContent = p.url ? "手機裝 Tailscale App，用同一個帳號登入，再掃這個：" : what;
  $("phone-code").replaceChildren(...(p.url ? [code(p.code, "小窗的網址")] : []));
  $("phone-more").textContent = p.url ? `${p.url}，只有 ${p.login} 打得開。打開後可以加到主畫面。` : "";
  $("phone-link").hidden = Boolean(p.url) || !label;
  $("phone-link").textContent = label || "";
  $("phone-link").href = p.link || link || "";
  $("phone-login").hidden = Boolean(p.url) || p.state !== "login";
}

$("phone-login").addEventListener("click", async () => {
  const { data } = await call("/api/connect", { vendor: "phone" });
  $("phone-more").textContent = data.opened ? "登入視窗打開了，做完會自己更新。" : `請在終端機貼上：${data.command}`;
});

let shownTopic = "";
function show() {
  const state = now;
  for (const { q, row } of inputs.values()) {
    row.hidden = Boolean(q.needs) && !read(inputs.get(q.needs));
  }
  const both = read(inputs.get("chatgpt")) && read(inputs.get("claude"));
  inputs.get("auto_model").row.hidden = !both;

  const applying = state.busy && state.saved;
  const started = state.saved && (state.busy || state.error || state.installed);
  $("progress").hidden = !started || (state.installed && !state.busy && !state.error);
  $("steps").replaceChildren(...state.steps.map((s) => {
    const li = el("li", { className: s.state }, s.title);
    if (s.state === "doing" && state.say) li.append(el("span", {}, state.say));
    return li;
  }));
  signs(state);
  const all = state.saved && !missing(state).length;
  $("ready").hidden = !(state.installed && all && !state.busy && !state.error);
  $("open-panel").href = state.panel;
  $("topic").hidden = !state.topic;
  if (state.topic !== shownTopic) {
    shownTopic = state.topic;
    $("topic").replaceChildren(...(state.topic ? [
      el("p", {}, "手機推播：先裝 ntfy App，再掃這個，按「Subscribe」。也可以在 App 裡按「＋」輸入 ", el("code", {}, state.topic.split("/").pop())),
      code(state.topic_code, "推播的頻道")] : []));
  }
  phoneCard(state);
  $("notice").hidden = !state.error;
  $("notice").textContent = state.error;
  $("title").textContent = state.installed ? "你的 AI 工作台" : "設定你的 AI 工作台";
  $("lead").textContent = state.installed
    ? "想改哪一題就改，按「套用」。"
    : "選好要用的 AI 就能開始，其他不動也可以，之後隨時能改。";
  const go = $("go");
  go.disabled = applying;
  go.textContent = applying ? "正在做…" : state.error ? "再試一次" : !state.installed ? "開始安裝" : touched ? "套用" : "檢查並修好";
  $("foot").textContent = applying ? (state.can_connect && missing(state).length ? "可以先登入帳號，不用等" : "")
    : state.busy ? "已經先在背景下載需要的東西" : "";
}

$("go").addEventListener("click", async () => {
  const given = Object.fromEntries([...inputs].map(([id, i]) => [id, read(i)]));
  $("go").disabled = true;
  const { ok, data } = await call("/api/apply", given);
  if (!ok) {
    if (data.error) { $("notice").hidden = false; $("notice").textContent = data.error; }
    for (const [id, why] of Object.entries(data.problems || {})) {
      const row = inputs.get(id);
      if (row) row.bad.textContent = why;
    }
    $("go").disabled = false;
    const first = inputs.get(Object.keys(data.problems || {})[0]);
    if (first) { first.row.closest("details")?.setAttribute("open", ""); first.el.focus(); }
    return;
  }
  touched = false;
  await refresh();
  scrollTo({ top: 0, behavior: "smooth" });
});

async function refresh() {
  const { ok, data } = await call("/api/state");
  if (!ok) throw new Error(data.error);
  now = data;
  if (!inputs.size) build(data);
  show();
}

let turn = 0;
async function loop() {
  try {
    await refresh();
    // seconds of work each time: often only while somebody is signing in
    const often = Object.keys(waiting).length ? 5 : 20;
    const wait = missing(now).length || (now.installed && now.answers.phone && !now.phone.url);
    if (now.can_connect && wait && (turn % often === 0 || !Object.keys(now.signed).length)) {
      await call("/api/look", {});
    }
  } catch (error) {
    $("notice").hidden = false;
    $("notice").textContent = error instanceof TypeError
      ? "設定程式關掉了。要繼續的話，再打開一次「AI Workbench 設定」。" : error.message;
    $("go").disabled = true;
  }
  turn += 1;
  setTimeout(loop, 1000);
}
enter().finally(loop);
