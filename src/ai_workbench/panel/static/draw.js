// What every page draws with: elements, what a model writes, and the chosen colours.
import { PALETTES, blocks, cells, colours, inline } from "./model.js";

/** An element from data. Text is always text; nothing here turns data into markup. */
export function h(tag, props, ...kids) {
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

/** The colours and the size of the letters. ``dark``: what "as the phone" means now. */
export function applyPalette(look, dark) {
  const root = document.documentElement;
  const palette = PALETTES[look.palette];
  if (look.scheme !== "system") dark = look.scheme === "dark";
  const c = colours(palette[dark ? "dark" : "light"], look.layout);
  for (const [name, value] of Object.entries(c)) root.style.setProperty(`--${name.replace(/[A-Z]/g, (l) => `-${l.toLowerCase()}`)}`, value);
  if (palette.font) root.style.setProperty("--font", palette.font);
  else root.style.removeProperty("--font");
  root.style.colorScheme = dark ? "dark" : "light";
  root.dataset.size = look.size;
  root.dataset.layout = look.layout;
  document.querySelector('meta[name="theme-color"]').content = c.paper;
}

/** What a model wrote, as elements. */
export function makeRich(h) {
  const INK = { code: "code", bold: "b", italic: "em" };
  const words = (text) => inline(text).map((p) => (p.t === "text" ? p.text : p.t === "link" ? h("a", { href: p.href, target: "_blank", rel: "noopener noreferrer" }, p.text) : h(INK[p.t], null, p.t === "code" ? p.text : words(p.text))));
  const DRAW = {
    text: (b) => h("p", null, words(b.lines.join("\n"))),
    head: (b) => h("p", { class: "head" }, words(b.lines[0])),
    rule: () => h("hr"),
    quote: (b) => h("blockquote", null, words(b.lines.join("\n"))),
    code: (b) => h("pre", { tabindex: "0" }, h("code", null, b.lines.join("\n"))),
    list: (b) => h("ul", { class: b.deep && `deep${b.deep}` }, b.lines.map((l) => h("li", null, words(l)))),
    steps: (b) => h("ol", { start: b.from, class: b.deep && `deep${b.deep}` }, b.lines.map((l) => h("li", null, words(l)))),
    table: (b) => h("div", { class: "wide", tabindex: "0" }, h("table", null, b.lines.map((l, i) => h("tr", null, cells(l).map((c) => h(i ? "td" : "th", null, words(c))))))),
  };
  const rich = (text) => blocks(text).map((b) => DRAW[b.t](b));
  return { rich };
}
