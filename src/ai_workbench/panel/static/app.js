import { DEFAULT_LOOK, PALETTES, QUOTAS, SCHEMES, SECTIONS, SIZES, WORK_STATES, ago, cleanLook, clock, dueWords, greeting, headline, quotaView, sayLine, shiftTimes, sky, tightest, webLink } from "./model.js";

const LOOK_KEY = "panel-look";
const COPY_KEY = "panel-last";
const EVERY_MS = 60_000;
const WAIT_MS = 10_000;
const WINDOWS = { "5h": "5 小時", daily: "每天", weekly: "每週", monthly: "每月" };

const $ = (id) => document.getElementById(id);
const sampleNode = $("sample"); // only in the preview file
const darkPhone = matchMedia("(prefers-color-scheme: dark)");

/** An element from data. Text is always text; nothing here turns data into markup. */
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props ?? {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k in el && k !== "list") el[k] = v;
    else el.setAttribute(k, v);
  }
  el.append(...kids.flat().filter((x) => x != null && x !== false && x !== ""));
  return el;
}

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
  } catch {
    /* private browsing: the page still works, it just forgets */
  }
}

let look = cleanLook(stored(LOOK_KEY));
let state = null; // last data shown
let away = ""; // why the data is not live ("" when it is)
let loading = false;

// --- look ---------------------------------------------------------------------------

function applyLook() {
  const root = document.documentElement;
  const palette = PALETTES[look.palette];
  // The preview runs inside a page that may force its own light or dark.
  const host = sampleNode && root.dataset.theme;
  const dark = look.scheme === "system" ? (host ? host === "dark" : darkPhone.matches) : look.scheme === "dark";
  const c = palette[dark ? "dark" : "light"];
  for (const [name, value] of Object.entries(c)) root.style.setProperty(name === "meInk" ? "--me-ink" : `--${name}`, value);
  if (palette.font) root.style.setProperty("--font", palette.font);
  else root.style.removeProperty("--font");
  root.style.colorScheme = dark ? "dark" : "light";
  root.dataset.size = look.size;
  document.body.classList.toggle("no-scene", !look.scene);
  document.querySelector('meta[name="theme-color"]').content = c.bg;
}

function setLook(change) {
  look = cleanLook({ ...look, ...change });
  store(LOOK_KEY, look);
  applyLook();
  render();
}

// --- parts --------------------------------------------------------------------------

function part(id, body, note) {
  const p = state[id];
  const missing = !p.ok && h("p", { class: "card empty warn" }, p.items.length ? "有些紀錄讀不到，這裡可能不完整。" : "這部分現在讀不到，不代表沒有。");
  const more = p.more > 0 && h("p", { class: "card empty" }, `還有 ${p.more} 件，在聊天裡問就看得到。`);
  return h("section", { "aria-label": SECTIONS[id] }, h("h2", null, SECTIONS[id], note && h("span", null, note)), body, more, missing);
}

const empty = (id, text) => (state[id].ok ? h("p", { class: "card empty" }, text) : null);

function needCard(n) {
  const go = (choice) => () => sayTo(n, choice);
  if (n.kind === "decision") {
    return h("article", { class: "card need" },
      n.untrusted && h("p", { class: "small" }, "內容整理自網路，選之前先看一下"),
      h("p", null, n.text),
      h("div", { class: "acts" }, n.options.map((o, i) =>
        h("button", { class: i + 1 === n.recommend ? "act main" : "act", onclick: go(i + 1) }, i + 1 === n.recommend ? `${o}（建議）` : o))));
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
        h("button", { class: "act", onclick: go(2) }, "還不對")));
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

function quotaRow(vendor, now) {
  const w = tightest(vendor, now);
  const v = w ? quotaView(w, now, look.quota) : { known: false, low: false, width: 0, text: "現在不明" };
  return h("button", { class: "quota", id: `quota-${vendor.id}`, onclick: () => quotaSheet(vendor), "aria-label": `${vendor.name} ${w ? WINDOWS[w.window] : ""}${v.text}，看明細` },
    h("b", null, vendor.name), meter(v),
    h("span", { class: v.low ? "value warn" : v.known ? "value" : "value small" }, w && w.window !== "weekly" ? `${WINDOWS[w.window]}${v.text}` : v.text));
}

const BUILD = {
  needs: () => part("needs", state.needs.items.length ? h("div", null, state.needs.items.map(needCard)) : empty("needs", "都處理好了，去忙你的吧。")),
  quota: (now) => part("quota", state.quota.items.length ? h("div", { class: "card rows" }, state.quota.items.map((v) => quotaRow(v, now))) : empty("quota", "沒有開啟的廠商。"), look.quota === "left" ? "每家最緊的那一格" : "每家用最多的那一格"),
  work: (now) => part("work", state.work.items.length ? h("ul", { class: "card rows" }, state.work.items.map((w) => {
    const s = WORK_STATES[w.state];
    return h("li", null, h("div", null, w.text),
      h("div", { class: "steps", "aria-hidden": "true" }, [1, 2, 3].map((n) => h("i", { class: n <= s.step ? "on" : "" }))),
      h("div", { class: "small" }, [s.text, w.who, w.returns > 0 && `退回過 ${w.returns} 次`, w.since && ago(w.since, now)].filter(Boolean).join(" · ")));
  })) : empty("work", "現在沒有交辦中的工作。")),
  promises: (now) => part("promises", state.promises.items.length ? h("ul", { class: "card rows" }, state.promises.items.map((c) => {
    const due = dueWords(c.due, now);
    return h("li", null, h("div", null, c.text),
      h("div", { class: due.late ? "small warn" : "small" }, [c.platform ? "團隊答應你" : "你答應的", due.text].filter(Boolean).join(" · ")));
  })) : empty("promises", "沒有記著的事。")),
};

function render() {
  const now = Date.now();
  const hour = new Date(now).getHours();
  const scene = $("scene");
  scene.dataset.sky = sky(hour);
  scene.classList.toggle("away", Boolean(away));
  scene.classList.toggle("has-mail", Boolean(state?.needs.items.length));
  $("hello").textContent = state ? `${greeting(hour)}，${state.owner}` : greeting(hour);
  $("headline").textContent = state ? headline(state) : away ? "" : "正在打開…";
  $("chief").textContent = state?.chief ?? "總管";
  $("stamp").textContent = state ? `${clock(state.at, now)} 更新` : "";
  $("notice").hidden = !away;
  $("notice").textContent = away && state ? `${away}下面是 ${clock(state.at, now)} 的樣子。` : away;
  $("parts").setAttribute("aria-busy", String(loading && !state));
  if (!state) return $("parts").replaceChildren();
  const focus = document.activeElement?.id;
  $("parts").replaceChildren(...look.order.filter((id) => !look.hidden.includes(id)).map((id) => BUILD[id](now)));
  if (focus?.startsWith("quota-")) $(focus)?.focus();
  const { ok, items } = state.platform;
  $("foot").textContent = sampleNode ? "示範資料，不是你的真實紀錄" : !ok ? "平台狀況讀不到" : items.length ? `平台：${items.map((i) => i.text).join("；")}` : "平台過去一天沒有出狀況";
}

// --- sheets -------------------------------------------------------------------------

const sheet = $("sheet");
function openSheet(title, ...body) {
  sheet.replaceChildren(
    h("div", { class: "top" }, h("h2", { id: "sheet-title" }, title), h("button", { class: "act", onclick: () => sheet.close() }, "關閉")),
    ...body.flat().filter(Boolean));
  if (!sheet.open) sheet.showModal();
}
sheet.addEventListener("click", (e) => {
  if (e.target !== sheet) return; // the backdrop belongs to the dialog itself
  const box = sheet.getBoundingClientRect();
  if (e.clientY < box.top || e.clientX < box.left || e.clientX > box.right) sheet.close();
});

function sayTo(need, choice) {
  const line = sayLine(need, choice);
  const chat = webLink(state.chat_url);
  const done = h("p", { class: "small", role: "status" }, "小窗只能看，在聊天說了才算數。");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(line);
      done.textContent = "已複製，到聊天貼上送出就好。";
    } catch {
      done.textContent = "複製不了，長按上面那句就能選起來。";
    }
  };
  openSheet("在聊天裡說這句", h("p", { class: "say" }, line), done,
    h("div", { class: "acts" },
      // A real link, so the phone opens it even when copying takes a moment.
      chat ? h("a", { class: "act main", href: chat, target: "_blank", rel: "noopener noreferrer", onclick: copy }, "複製並打開聊天")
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
  openSheet(vendor.name,
    vendor.windows.map((w) => {
      const v = quotaView(w, now, look.quota);
      return h("div", { class: "card block" },
        h("div", { class: "pair" }, h("b", null, WINDOWS[w.window]), h("span", { class: v.low ? "warn" : "" }, v.text)),
        v.known && meter(v), h("div", { class: "small" }, v.note));
    }),
    split && live && h("div", { class: "card block" }, h("b", null, "這週是誰用的"), split.map(([k, v]) => h("div", { class: "pair" }, h("span", null, k), h("span", null, v))), !s.exact && h("div", { class: "small" }, "這是估計。")));
}

function choices(name, legend, table, extra) {
  return h("fieldset", null, h("legend", null, legend),
    h("div", { class: Object.keys(table).length === 2 ? "choices two" : "choices" }, Object.entries(table).map(([id, label]) =>
      h("label", null, h("input", { type: "radio", name, value: id, checked: look[name] === id, onchange: () => setLook({ [name]: id }) }),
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
  openSheet("外觀",
    choices("palette", "配色", Object.fromEntries(Object.entries(PALETTES).map(([id, p]) => [id, p.name])), swatch),
    choices("scheme", "亮或暗", SCHEMES),
    choices("size", "字的大小", SIZES),
    choices("quota", "額度顯示", QUOTAS),
    h("fieldset", null, h("legend", null, "首頁放什麼"),
      h("div", { class: "card" },
        h("div", { class: "line" }, h("span", null, "窗景"), toggle("顯示窗景", look.scene, (on) => setLook({ scene: on }))),
        look.order.map((id, i) => h("div", { class: "line" }, h("span", null, SECTIONS[id]), arrow(id, -1, i), arrow(id, 1, i),
          id === "needs" ? h("span", { class: "small fixed" }, "固定") : toggle(`顯示${SECTIONS[id]}`, !look.hidden.includes(id), (on) => setLook({ hidden: on ? look.hidden.filter((x) => x !== id) : [...look.hidden, id] })))))),
    h("p", { class: "small" }, "設定只存在這支手機。"),
    h("div", { class: "acts" }, h("button", { class: "act", onclick: () => { setLook(DEFAULT_LOOK); lookSheet(); } }, "全部改回預設")));
  sheet.scrollTop = at;
  const target = focus && $(focus);
  if (target) (target.disabled ? target.parentElement.querySelector(".round:not(:disabled)") : target)?.focus({ preventScroll: true });
}

// --- data ---------------------------------------------------------------------------

async function load() {
  if (sampleNode) {
    const s = JSON.parse(sampleNode.textContent);
    state = shiftTimes(s, Date.now() - new Date(s.at).getTime());
    return render();
  }
  if (loading) return;
  loading = true;
  $("refresh").classList.add("busy");
  try {
    const res = await fetch("api/state", { cache: "no-store", signal: AbortSignal.timeout(WAIT_MS) });
    if (res.status === 403) {
      state = null; // not the owner's sign-in any more: forget the copy too
      store(COPY_KEY, null);
      away = "這個小窗只給主人看。請確認手機的 Tailscale 登入。";
    } else if (!res.ok) {
      away = "筆電有回應，但現在讀不到資料。";
    } else {
      state = await res.json();
      store(COPY_KEY, state);
      away = "";
    }
  } catch {
    away = "連不到筆電，它可能睡著了。";
  } finally {
    loading = false;
    $("refresh").classList.remove("busy");
  }
  render();
}

function start() {
  applyLook();
  if (!sampleNode) {
    const copy = stored(COPY_KEY);
    if (copy?.needs && copy?.quota && copy?.work && copy?.promises && copy?.platform) state = copy;
  }
  render();
  load();
  $("refresh").addEventListener("click", load);
  $("open-look").addEventListener("click", () => lookSheet());
  darkPhone.addEventListener("change", applyLook);
  if (sampleNode) new MutationObserver(applyLook).observe(document.documentElement, { attributeFilter: ["data-theme"] });
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && load());
  setInterval(() => document.visibilityState === "visible" && load(), EVERY_MS);
  if (!sampleNode && "serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
}
start();
