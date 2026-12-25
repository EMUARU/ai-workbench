// The facts file: one line per fact, plain Markdown, safe to edit by hand.
//
//   ## 家裡
//   - 路由器 = ASUS AX86U <!-- 也叫：wifi、分享器 | 2026-12-26 | 「路由器換成 AX86U」 -->
//
// The name before " = " is unique in the file: saving it again replaces the line. What it
// said before goes to facts-log.jsonl, which OpenClaw's memory search does not read.
import { randomUUID } from "node:crypto";
import { appendFile, mkdir, open, readFile, rename, rm, stat } from "node:fs/promises";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const LINE = /^- (.+?) = (.*?)(?:\s*<!--(.*?)-->)?\s*$/;
const LOCK_STALE_MS = 10_000;

export const fold = (text) => String(text).normalize("NFKC").toLowerCase();
export const nameKey = (name) => fold(name).replace(/\s+/g, "");
/** One line, and nothing that could end the comment or look like the separators. */
const clean = (text) =>
  String(text)
    .replace(/<!--|-->/g, " ")
    .replace(/\|/g, "／")
    .replace(/\s+/g, " ")
    .trim();

export function parse(text) {
  const facts = [];
  let topic = "";
  text.split(/\r?\n/).forEach((line, index) => {
    if (line.startsWith("## ")) topic = line.slice(3).trim();
    const m = LINE.exec(line);
    if (!m) return;
    const parts = (m[3] ?? "").split("|").map((p) => p.trim());
    const also = parts.find((p) => p.startsWith("也叫：")) ?? "";
    facts.push({
      topic,
      line: index,
      name: m[1].trim(),
      text: m[2].trim(),
      also: also
        .slice(3)
        .split(/[、,，]/)
        .map((w) => w.trim())
        .filter(Boolean),
      date: parts.find((p) => /^\d{4}-\d{2}-\d{2}$/.test(p)) ?? "",
    });
  });
  return facts;
}

export async function load(file) {
  try {
    return await readFile(file, "utf8");
  } catch (error) {
    if (error.code === "ENOENT") return "";
    throw error;
  }
}

async function locked(file, work) {
  const lock = `${file}.lock`;
  await mkdir(dirname(file), { recursive: true });
  for (let tries = 0; ; tries++) {
    try {
      await (await open(lock, "wx")).close();
      break;
    } catch (error) {
      // Windows answers EPERM while the other side is deleting the lock.
      if (!["EEXIST", "EPERM"].includes(error.code) || tries >= 100) throw error;
      const age = await stat(lock).then(
        (s) => Date.now() - s.mtimeMs,
        () => 0,
      );
      if (age > LOCK_STALE_MS) await rm(lock, { force: true });
      await sleep(30);
    }
  }
  try {
    return await work();
  } finally {
    await rm(lock, { force: true });
  }
}

async function replace(file, text) {
  const temp = `${file}.${randomUUID()}.tmp`;
  const handle = await open(temp, "wx");
  try {
    await handle.writeFile(text);
    await handle.sync();
  } finally {
    await handle.close();
  }
  try {
    await rename(temp, file);
  } catch (error) {
    await rm(temp, { force: true });
    throw error;
  }
}

const logFile = (file) => join(dirname(file), "facts-log.jsonl");

/** The log comes first: a crash in between leaves a line too many there, never a lost value. */
const log = (file, did, line, was, now) =>
  appendFile(
    logFile(file),
    `${JSON.stringify({ at: new Date().toISOString(), did, name: parse(line)[0].name, was, now })}\n`,
  );

/** Puts a line under its heading, which is made when it is not there yet. */
function put(lines, topic, line) {
  const heading = `## ${clean(topic || "其他")}`;
  let at = lines.indexOf(heading);
  if (at < 0) {
    while (lines.length && !lines.at(-1).trim()) lines.pop();
    lines.push("", heading);
    at = lines.length - 1;
  }
  let end = at + 1;
  while (end < lines.length && !lines[end].startsWith("## ")) end++;
  while (end > at + 1 && !lines[end - 1].trim()) end--;
  lines.splice(end, 0, line);
}

/**
 * One change to one name. `change` gets the lines without the fact and the fact as it was
 * (with its whole line as `raw`), puts back what should stand, and says what it did.
 */
function edit(file, name, change) {
  return locked(file, async () => {
    const before = await load(file);
    const lines = before ? before.split(/\r?\n/) : ["# 事實", ""];
    const same = parse(before).filter((f) => nameKey(f.name) === nameKey(name));
    const old = same[0] && { ...same[0], raw: lines[same[0].line] };
    for (const fact of same.toReversed()) lines.splice(fact.line, 1);
    const did = await change(lines, old);
    if (!did) return undefined;
    if (lines.at(-1) !== "") lines.push("");
    const at = (f, raw) => raw && { topic: f, line: raw };
    await log(
      file,
      did.what,
      did.line ?? old.raw,
      at(old?.topic, old?.raw),
      at(did.topic, did.line),
    );
    await replace(file, lines.join("\n"));
    return old ?? {};
  });
}

/** Saves one fact. Returns the fact it replaced, or {} for a new one. */
export function save(file, { name, text, also = [], topic, date, said }) {
  const fact = { name: clean(name).replaceAll(" = ", " "), text: clean(text) };
  if (!fact.name || !fact.text) throw new Error("a fact needs a name and a text");
  return edit(file, fact.name, (lines, old) => {
    const words = [...new Set([...(old?.also ?? []), ...also].map(clean).filter(Boolean))];
    const note = [
      words.length && `也叫：${words.join("、")}`,
      date,
      said && `「${clean(said).slice(0, 80)}」`,
    ].filter(Boolean);
    const line = `- ${fact.name} = ${fact.text} <!-- ${note.join(" | ")} -->`;
    const where = topic || old?.topic || "其他";
    if (old && old.topic === where) lines.splice(old.line, 0, line);
    else put(lines, where, line);
    return { what: old ? "replaced" : "added", topic: where, line };
  });
}

/** Removes one fact by name. Returns it, or undefined when there is none. */
export const forget = (file, name) => edit(file, name, (_lines, old) => old && { what: "removed" });

/** Another heading for a fact, e.g. from 家裡 to 專案：搬家. Undefined when there is none. */
export const move = (file, name, topic) =>
  edit(file, name, (lines, old) => {
    if (!old) return undefined;
    put(lines, topic, old.raw);
    return { what: "moved", topic: clean(topic), line: old.raw };
  });

/** Takes back the last change to a fact. Doing it twice brings the change back. */
export const undo = (file, name) =>
  edit(file, name, async (lines, old) => {
    const last = (await load(logFile(file)))
      .split("\n")
      .filter(Boolean)
      .map((line) => JSON.parse(line))
      .findLast((entry) => nameKey(entry.name) === nameKey(name));
    if (!last || last.now?.line !== old?.raw) return undefined; // changed by hand since then
    if (last.was) put(lines, last.was.topic, last.was.line);
    return { what: "undone", topic: last.was?.topic, line: last.was?.line };
  });
