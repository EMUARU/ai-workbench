// What the panel decides without touching the page: palettes, settings, wording, freshness.
// Tested by tests/panel_model.test.mjs.

export const PALETTES = {
  cream: {
    name: "奶霜",
    light: { bg: "#fbf6f1", card: "#ffffff", ink: "#3b2f2a", sub: "#75655d", track: "#efe4db", accent: "#8fbf7c", me: "#9a5c3c", meInk: "#ffffff", warn: "#a8432a" },
    dark: { bg: "#221c19", card: "#2f2723", ink: "#f3e9e1", sub: "#bfaea3", track: "#43382f", accent: "#a8d496", me: "#e8b596", meInk: "#2a1d16", warn: "#ffb59e" },
  },
  moon: {
    name: "月光",
    light: { bg: "#f4f3fb", card: "#ffffff", ink: "#24223a", sub: "#646180", track: "#e3e1f1", accent: "#5fae8f", me: "#3f3a78", meInk: "#ffffff", warn: "#a8432a" },
    dark: { bg: "#1c1b2e", card: "#2b2a44", ink: "#ecebf5", sub: "#b4b1cc", track: "#3d3b5c", accent: "#9fd8c0", me: "#9fd8c0", meInk: "#1c1b2e", warn: "#ffb59e" },
  },
  matcha: {
    name: "抹茶",
    font: '"LXGW WenKai TC", "Kaiti TC", "DFKai-SB", serif',
    light: { bg: "#f7f5ec", card: "#fffdf6", ink: "#2f332c", sub: "#5d6358", track: "#e2e4d6", accent: "#7fa36f", me: "#46653f", meInk: "#ffffff", warn: "#a8432a" },
    dark: { bg: "#1d211b", card: "#283026", ink: "#e9eee2", sub: "#aab4a2", track: "#3a4436", accent: "#a3c48f", me: "#b9d6a6", meInk: "#1d211b", warn: "#ffb59e" },
  },
  cloud: {
    name: "雲朵",
    light: { bg: "#eef5fb", card: "#ffffff", ink: "#22303d", sub: "#5a6a79", track: "#dce8f2", accent: "#7cb3e0", me: "#3d6f9e", meInk: "#ffffff", warn: "#a8432a" },
    dark: { bg: "#16202b", card: "#202d3a", ink: "#e6eef6", sub: "#a5b4c3", track: "#33465a", accent: "#8cc3ee", me: "#a9d1f2", meInk: "#16202b", warn: "#ffb59e" },
  },
  peach: {
    name: "蜜桃",
    light: { bg: "#fff4f0", card: "#ffffff", ink: "#3d2622", sub: "#7a5a53", track: "#f6dfd6", accent: "#f29b84", me: "#b4462f", meInk: "#ffffff", warn: "#a8322a" },
    dark: { bg: "#261a18", card: "#352421", ink: "#fbe9e4", sub: "#c9a9a1", track: "#4b3430", accent: "#f5ab96", me: "#f5ab96", meInk: "#2a1714", warn: "#ffc08a" },
  },
  ink: {
    name: "墨白",
    font: '"Noto Serif TC", "Songti TC", "PMingLiU", serif',
    light: { bg: "#ffffff", card: "#f4f4f2", ink: "#1f1f1f", sub: "#5f5f5c", track: "#dededa", accent: "#6b6b67", me: "#1f1f1f", meInk: "#ffffff", warn: "#a8432a" },
    dark: { bg: "#121212", card: "#1f1f1f", ink: "#ededeb", sub: "#a6a6a2", track: "#3a3a38", accent: "#a6a6a2", me: "#ededeb", meInk: "#121212", warn: "#ffb59e" },
  },
};

export const SCHEMES = { system: "跟手機", light: "亮", dark: "暗" };
export const SIZES = { small: "小", normal: "標準", large: "大" };
export const QUOTAS = { left: "還剩多少", used: "用了多少" };
export const SECTIONS = { needs: "等你決定", quota: "額度", work: "進行中", promises: "答應的事" };

export const DEFAULT_LOOK = {
  palette: "cream",
  scheme: "system",
  size: "normal",
  quota: "left",
  scene: true,
  order: ["needs", "quota", "work", "promises"],
  hidden: [],
};

/** Saved settings, checked one by one: a bad value falls back alone. */
export function cleanLook(raw) {
  const r = raw && typeof raw === "object" ? raw : {};
  const pick = (table, key) => (typeof r[key] === "string" && Object.hasOwn(table, r[key]) ? r[key] : DEFAULT_LOOK[key]);
  const known = (list) => [...new Set(Array.isArray(list) ? list : [])].filter((s) => DEFAULT_LOOK.order.includes(s));
  const order = known(r.order);
  return {
    palette: pick(PALETTES, "palette"),
    scheme: pick(SCHEMES, "scheme"),
    size: pick(SIZES, "size"),
    quota: pick(QUOTAS, "quota"),
    scene: typeof r.scene === "boolean" ? r.scene : DEFAULT_LOOK.scene,
    order: [...order, ...DEFAULT_LOOK.order.filter((s) => !order.includes(s))],
    hidden: known(r.hidden).filter((s) => s !== "needs"),
  };
}

export const WINDOWS = { "5h": "5 小時", daily: "每天", weekly: "每週", monthly: "每月" };
export const VERSION = 1; // of the data's shape, as in view.py

const MINUTE = 60_000;
const DAY = 1440 * MINUTE;
const two = (n) => String(n).padStart(2, "0");

/** "09:05" today, "明天 09:05", "12/28 09:05" otherwise, in the phone's own time. */
export function clock(iso, now) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const time = `${two(d.getHours())}:${two(d.getMinutes())}`;
  const midnight = (t) => new Date(t).setHours(0, 0, 0, 0);
  const days = Math.round((midnight(d) - midnight(now)) / DAY);
  const word = { "-1": "昨天 ", 0: "", 1: "明天 ", 2: "後天 " }[days];
  return (word ?? `${d.getMonth() + 1}/${d.getDate()} `) + time;
}

export function ago(iso, now) {
  const min = Math.max(0, Math.floor((now - new Date(iso).getTime()) / MINUTE));
  if (Number.isNaN(min)) return "";
  if (min < 1) return "剛剛";
  if (min < 60) return `${min} 分鐘前`;
  return min < 2880 ? `${Math.floor(min / 60)} 小時前` : `${Math.floor(min / 1440)} 天前`;
}

const fmt = (used, mode) => (mode === "used" ? `已用 ${Math.round(used)}%` : `剩 ${Math.round(100 - used)}%`);

const running = (w, now) => typeof w.used === "number" && Boolean(w.valid_until) && now < new Date(w.valid_until).getTime();

/** Unknown, but a reading in doubt said it was used up, and that window is not over yet. */
const maybeFull = (w, now) => !running(w, now) && Boolean(w.maybe_full_until) && now < new Date(w.maybe_full_until).getTime();

/** One quota window in words. A number counts as current only before ``valid_until``. */
export function quotaView(w, now, mode) {
  if (running(w, now)) {
    return {
      known: true,
      low: w.low,
      width: mode === "used" ? w.used : 100 - w.used,
      text: fmt(w.used, mode),
      note: w.reset_at ? `${clock(w.reset_at, now)} 重置` : "",
    };
  }
  const ends = w.last_reset || w.reset_at;
  const reset = ends && new Date(ends).getTime() <= now;
  const last = typeof w.last_used === "number" && w.last_at && !reset;
  return {
    known: false,
    low: maybeFull(w, now),
    width: 0,
    text: maybeFull(w, now) ? "可能用完了" : "現在不明",
    note: reset ? "已重置，還沒有新讀數" : last ? `上次 ${clock(w.last_at, now)} 讀到${fmt(w.last_used, mode)}` : "還沒有讀數",
  };
}

/** One vendor in one line: its tightest known window, and the windows nobody knows. */
export function vendorView(vendor, now, mode) {
  const known = vendor.windows.filter((w) => running(w, now)).sort((a, b) => b.used - a.used);
  const unknown = vendor.windows.filter((w) => !running(w, now));
  const full = unknown.find((w) => maybeFull(w, now));
  const name = (w) => (w.window === "weekly" ? "" : WINDOWS[w.window]);
  if (full) return { ...quotaView(full, now, mode), text: `${name(full)}可能用完了`, note: "" };
  if (!known.length) return { known: false, low: false, width: 0, text: "現在不明", note: "" };
  const v = quotaView(known[0], now, mode);
  return { ...v, text: name(known[0]) + v.text, note: unknown.length ? `${unknown.map((w) => WINDOWS[w.window]).join("、")}不明` : "" };
}

/** When the next number (or "may be used up") on the page stops being current, or null. */
export function nextExpiry(state, now) {
  const windows = state.quota.items.flatMap((v) => v.windows);
  const ends = windows.flatMap((w) => (running(w, now) ? [w.valid_until] : maybeFull(w, now) ? [w.maybe_full_until] : [])).map((t) => new Date(t).getTime());
  return ends.length ? Math.min(...ends) : null;
}

export function headline(state) {
  const { ok, items, more = 0 } = state.needs;
  const count = items.length + more;
  if (!ok) return count ? `至少 ${count} 件事等你，有些讀不到` : "有些紀錄讀不到";
  return count ? `有 ${count} 件事等你` : "沒有要你決定的事";
}

export function greeting(hour) {
  if (hour >= 5 && hour < 11) return "早安";
  if (hour >= 11 && hour < 14) return "午安";
  if (hour >= 14 && hour < 18) return "下午好";
  return hour >= 18 && hour < 23 ? "晚安" : "夜深了";
}

export function sky(hour) {
  if (hour >= 5 && hour < 8) return "dawn";
  if (hour >= 8 && hour < 17) return "day";
  return hour >= 17 && hour < 19 ? "dusk" : "night";
}

/** The sentence that answers ``need`` in the chat, with the exact id. */
export function sayLine(need, choice) {
  if (need.kind === "decision") return `${need.id} 選 ${choice}（${need.options[choice - 1]}）`;
  if (need.kind === "accept") return choice === 1 ? `${need.id} 我看過了，接受` : `${need.id} 還不對，要改：`;
  return `${need.id} 的紀錄怎麼了？`;
}

export function dueWords(due, now) {
  const t = new Date(due).getTime();
  if (!due || Number.isNaN(t)) return { text: "", late: false };
  return t < now ? { text: `過期了，原本 ${clock(due, now)}`, late: true } : { text: `${clock(due, now)} 前`, late: false };
}

export function webLink(text) {
  if (/\s/.test(text ?? "")) return ""; // an address with words around it is not a link
  try {
    const u = new URL(text);
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : "";
  } catch {
    return "";
  }
}

export const WORK_STATES = {
  new: { text: "還沒開始", step: 0 },
  running: { text: "正在做", step: 1 },
  executed: { text: "做完了，等驗收", step: 2 },
  verified: { text: "驗收通過，準備交給你", step: 3 },
};

/** Moves every time in the sample data so that it stays near the viewer's now. */
export function shiftTimes(value, delta) {
  if (Array.isArray(value)) return value.map((v) => shiftTimes(v, delta));
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, shiftTimes(v, delta)]));
  if (typeof value === "string" && /^\d{4}-\d\d-\d\dT/.test(value)) return new Date(new Date(value).getTime() + delta).toISOString();
  return value;
}
