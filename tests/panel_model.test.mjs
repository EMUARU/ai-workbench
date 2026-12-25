// Rules of the phone panel's page (#63, #66). Run by tests/test_panel.py.
import assert from "node:assert/strict";
import { test } from "node:test";
import * as m from "../src/ai_workbench/panel/static/model.js";

const at = (s) => new Date(s).getTime();
const NOW = at("2026-12-25T09:30:00+08:00");
const win = (o) => ({ window: "weekly", used: 38, low: false, valid_until: "2026-12-25T10:00:00+08:00", last_used: 38, last_at: "2026-12-25T09:00:00+08:00", last_reset: "", maybe_full_until: "", reset_at: "", ...o });

function luminance(hex) {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r, g, b] = c.map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(a, b) {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

test("every palette is readable, light and dark (WCAG AA 4.5)", () => {
  assert.equal(Object.keys(m.PALETTES).length, 6);
  for (const [id, p] of Object.entries(m.PALETTES))
    for (const mode of ["light", "dark"]) {
      const c = p[mode];
      for (const [fg, bg] of [["ink", "bg"], ["ink", "card"], ["sub", "bg"], ["sub", "card"], ["warn", "bg"], ["warn", "card"], ["meInk", "me"], ["me", "card"], ["me", "bg"]])
        assert.ok(contrast(c[fg], c[bg]) >= 4.5, `${id} ${mode} ${fg}/${bg} ${contrast(c[fg], c[bg]).toFixed(2)}`);
    }
});

test("saved settings: bad or old values fall back one by one", () => {
  assert.deepEqual(m.cleanLook(null), m.DEFAULT_LOOK);
  assert.deepEqual(m.cleanLook("x"), m.DEFAULT_LOOK);
  const got = m.cleanLook({ palette: "matcha", scheme: "neon", size: 7, order: ["work", "work", "x"], hidden: ["needs", "quota"] });
  assert.equal(got.palette, "matcha");
  assert.equal(got.scheme, m.DEFAULT_LOOK.scheme);
  assert.equal(got.size, m.DEFAULT_LOOK.size);
  assert.deepEqual(got.order, ["work", "needs", "quota", "promises"]); // nothing lost, nothing twice
  assert.deepEqual(got.hidden, ["quota"]); // what needs the owner cannot be hidden
  assert.equal(m.cleanLook({ palette: "constructor" }).palette, m.DEFAULT_LOOK.palette);
});

test("a number is shown only while it is valid, also from an old saved copy", () => {
  assert.equal(m.quotaView(win(), NOW, "left").text, "剩 62%");
  assert.equal(m.quotaView(win(), NOW, "used").text, "已用 38%");
  const later = m.quotaView(win(), at("2026-12-25T10:00:00+08:00"), "left");
  assert.equal(later.known, false);
  assert.equal(later.text, "現在不明");
  assert.match(later.note, /上次.*剩 62%/);
});

test("the last number is dropped once its window has reset", () => {
  const v = m.quotaView(win({ reset_at: "2026-12-25T10:30:00+08:00" }), at("2026-12-25T11:00:00+08:00"), "left");
  assert.equal(v.known, false);
  assert.doesNotMatch(v.note, /62/);
  const old = win({ used: null, valid_until: "", last_reset: "2026-12-25T10:30:00+08:00" });
  assert.match(m.quotaView(old, NOW, "left").note, /62/);
  assert.doesNotMatch(m.quotaView(old, at("2026-12-25T11:00:00+08:00"), "left").note, /62/);
});

test("the bar shows the tightest known window", () => {
  const row = (...windows) => m.vendorView({ windows }, NOW, "left");
  const none = { used: null, valid_until: "" };
  assert.equal(row(win(), win({ window: "5h", used: 97, low: true })).text, "5 小時剩 3%");
  assert.equal(row(win()).note, "");
  assert.equal(row(win(none)).text, "現在不明");
  // an unread window could be the full one: say so, and say it louder when it looks full
  assert.equal(row(win(), win({ window: "5h", ...none })).note, "5 小時不明");
  const doubt = win({ window: "5h", ...none, maybe_full_until: "2026-12-25T10:30:00+08:00" });
  const full = row(win(), doubt);
  assert.equal(full.text, "5 小時可能用完了");
  assert.equal(full.low, true);
  const later = m.vendorView({ windows: [doubt] }, at("2026-12-25T10:30:00+08:00"), "left");
  assert.equal(later.text, "現在不明");
  assert.equal(m.nextExpiry({ quota: { items: [{ windows: [doubt] }] } }, NOW), at("2026-12-25T10:30:00+08:00"));
});

test("headline: never 'nothing to do' when something could not be read", () => {
  const s = (needs) => ({ needs });
  assert.equal(m.headline(s({ ok: true, items: [1, 2] })), "有 2 件事等你");
  assert.equal(m.headline(s({ ok: true, items: [] })), "沒有要你決定的事");
  assert.equal(m.headline(s({ ok: true, items: [1, 2], more: 5 })), "有 7 件事等你");
  assert.match(m.headline(s({ ok: false, items: [] })), /讀不到/);
  assert.match(m.headline(s({ ok: false, items: [1] })), /至少 1 件/);
});

test("what to say in the chat names the exact id and choice", () => {
  const d = { kind: "decision", id: "D1225-1", options: ["換", "不換"] };
  assert.equal(m.sayLine(d, 2), "D1225-1 選 2（不換）");
  assert.equal(m.sayLine({ kind: "accept", id: "W1225-1" }, 1), "W1225-1 我看過了，接受");
  assert.equal(m.sayLine({ kind: "accept", id: "W1225-1" }, 2), "W1225-1 還不對，要改：");
});

test("due words", () => {
  assert.equal(m.dueWords("2026-12-25T08:30:00+08:00", NOW).late, true);
  assert.equal(m.dueWords("", NOW).text, "");
  assert.equal(m.dueWords("2026-12-25T11:30:00+08:00", NOW).late, false);
});

test("links open only web addresses", () => {
  assert.equal(m.webLink("https://github.com/x"), "https://github.com/x");
  for (const bad of ["javascript:alert(1)", "D:\\a\\b.md", "data:text/html,x", "https://a.example/x 和 a.md", "", null]) assert.equal(m.webLink(bad), "");
});

test("the next moment a number stops being current", () => {
  const s = (...windows) => ({ quota: { items: [{ windows }] } });
  assert.equal(m.nextExpiry(s(win(), win({ valid_until: "2026-12-25T09:40:00+08:00" })), NOW), at("2026-12-25T09:40:00+08:00"));
  assert.equal(m.nextExpiry(s(win()), at("2026-12-25T10:00:00+08:00")), null);
});

test("sky follows the clock for all 24 hours", () => {
  for (let h = 0; h < 24; h++) assert.ok(["dawn", "day", "dusk", "night"].includes(m.sky(h)));
  assert.equal(m.sky(3), "night");
  assert.equal(m.sky(12), "day");
});
