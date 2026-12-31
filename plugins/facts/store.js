// The facts file: one line per fact, plain Markdown, safe to edit by hand.
//
//   ## 家裡
//   - 路由器 = ASUS AX86U <!-- 也叫：wifi、分享器 | 2026-12-26 | 「路由器換成 AX86U」 -->
//
// The name before " = " is unique in the file: saving it again replaces the line. What it
// said before goes to facts-log.jsonl next to it.
import { randomUUID } from "node:crypto";
import { appendFile, mkdir, open, readFile, rename, rm, stat, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const LOCK_STALE_MS = 3_000; // a change takes a few ms
const LOCK_WAIT_MS = 6_000;
const BUSY = ["EPERM", "EACCES", "EBUSY"]; // Windows, while another program holds the file

export const fold = (text) => String(text).normalize("NFKC").toLowerCase();
export const nameKey = (name) => fold(name).replace(/\s+/g, "");
/** One line, and nothing that could end the comment or look like the separators. */
export const clean = (text) =>
  String(text)
    .replace(/[\u200b\u2060\ufeff]/g, "")
    .replace(/<!--|-->/g, " ")
    .replace(/\|/g, "／")
    .replace(/\s+/g, " ")
    .trim();

/** "- name = text <!-- note -->" in its parts; undefined for any other line. */
function split(line) {
  const at = line.indexOf(" = ");
  if (!line.startsWith("- ") || at < 3) return undefined;
  let text = line.slice(at + 3).trimEnd();
  let note = "";
  const open = text.endsWith("-->") ? text.lastIndexOf("<!--") : -1;
  if (open >= 0) {
    note = text.slice(open + 4, -3);
    text = text.slice(0, open);
  }
  return { name: line.slice(2, at).trim(), text: text.trim(), note };
}

export const cleanName = (name) =>
  clean(name)
    .split(" ")
    .filter((word) => !/^=+$/.test(word))
    .join(" ");

export function parse(text) {
  const facts = [];
  let topic = "";
  text.split(/\r?\n/).forEach((line, index) => {
    if (line.startsWith("## ")) topic = line.slice(3).trim();
    const found = split(line);
    if (!found) return;
    const parts = found.note.split("|").map((p) => p.trim());
    const also = parts.find((p) => p.startsWith("也叫：")) ?? "";
    const date = parts.find((p) => /^\d{4}-\d{2}-\d{2}$/.test(p)) ?? "";
    facts.push({
      topic,
      line: index,
      name: found.name,
      text: found.text,
      also: also
        .slice(3)
        .split(/[、,，]/)
        .map((w) => w.trim())
        .filter(Boolean),
      date,
      // What the owner wrote into the comment by hand; a save keeps it.
      notes: parts.filter((p) => p && p !== also && p !== date && !/^「.*」$/.test(p)),
    });
  });
  return facts;
}

export async function load(file) {
  try {
    return (await readFile(file, "utf8")).replace(/^\ufeff/, "");
  } catch (error) {
    if (error.code === "ENOENT") return "";
    throw error;
  }
}

const read = (file) =>
  readFile(file, "utf8").catch((error) => {
    if (error.code === "ENOENT" || BUSY.includes(error.code)) return undefined;
    throw error;
  });

/** Creates the file with these words, or says that it is there already. */
const claim = (file, words) =>
  writeFile(file, words, { flag: "wx" }).then(
    () => true,
    (error) => {
      if (error.code === "EEXIST" || BUSY.includes(error.code)) return false;
      throw error;
    },
  );
const old = (file, ms) =>
  stat(file).then(
    (s) => Date.now() - s.mtimeMs > ms,
    () => false,
  );

/** One writer at a time, also between the Gateway and cli.mjs. `work` gets a check to call
 *  right before it writes: a computer that slept in the middle may have lost its turn. */
async function locked(file, work) {
  const lock = `${file}.lock`;
  const mine = randomUUID();
  const until = Date.now() + LOCK_WAIT_MS;
  await mkdir(dirname(file), { recursive: true });
  while (!(await claim(lock, mine))) {
    if (Date.now() > until) throw new Error("the facts file is locked");
    // A crash left it. Only one may clear it, and looks again when it is the one.
    if ((await old(lock, LOCK_STALE_MS)) && (await claim(`${lock}.clear`, mine))) {
      if (await old(lock, LOCK_STALE_MS)) await rm(lock, { force: true });
      await rm(`${lock}.clear`, { force: true });
    } else if (await old(`${lock}.clear`, 10_000)) await rm(`${lock}.clear`, { force: true });
    await sleep(30);
  }
  const own = async () => (await read(lock)) === mine;
  try {
    return await work(async () => {
      if (!(await own())) throw new Error("another writer took over");
    });
  } finally {
    if (await own()) await rm(lock, { force: true });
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
  for (let tries = 0; ; tries++) {
    try {
      return await rename(temp, file);
    } catch (error) {
      if (!BUSY.includes(error.code) || tries >= 20) {
        await rm(temp, { force: true });
        throw error;
      }
      await sleep(50);
    }
  }
}

/** Not what was looked at any more. */
export class Changed extends Error {}
/** The name stands in the file twice, so it is not clear which one is meant. */
export class Twice extends Error {}

const logFile = (file) => join(dirname(file), "facts-log.jsonl");

/** The log comes first: a crash in between leaves a line too many there, never a lost value. */
const log = (file, did, name, was, now) =>
  appendFile(
    logFile(file),
    // Starts on a new line, in case a crash cut the last one short.
    `\n${JSON.stringify({ at: new Date().toISOString(), did, name, was, now })}`,
  );

/** The entries for one name, oldest first. A line cut short is skipped. */
async function logged(file, name) {
  const entries = (await load(logFile(file))).split("\n").flatMap((line) => {
    try {
      return line ? [JSON.parse(line)] : [];
    } catch {
      return [];
    }
  });
  const own = entries.filter((entry) => nameKey(entry.name) === nameKey(name));
  return own.filter((entry, i) => entry.did !== "failed" && own[i + 1]?.did !== "failed");
}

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
 * (with its whole line as `raw`), puts back what should stand, and says what it did. `seen`:
 * the topic and text somebody was looking at ({} for no such fact); if it is not that any
 * more, or stands there twice, nothing is changed.
 */
function edit(file, name, change, seen) {
  return locked(file, async (stillMine) => {
    const before = await load(file);
    const lines = before ? before.split(/\r?\n/) : ["# 事實", ""];
    const same = parse(before)
      .filter((f) => nameKey(f.name) === nameKey(name))
      .map((f) => ({ ...f, raw: lines[f.line] }));
    const [old, ...twice] = same; // written twice by hand: the first one stays
    if (seen && twice.length) throw new Twice();
    if (seen && (old?.topic !== seen.topic || old?.text !== seen.text)) throw new Changed();
    for (const fact of same.toReversed()) lines.splice(fact.line, 1);
    const did = await change(lines, old);
    if (!did) return undefined;
    if (lines.at(-1) !== "") lines.push("");
    const at = (topic, line) => line && { topic, line };
    await stillMine();
    for (const f of twice) await log(file, "removed", f.name, at(f.topic, f.raw));
    await log(
      file,
      did.what,
      split(did.line ?? old.raw).name,
      at(old?.topic, old?.raw),
      at(did.topic, did.line),
    );
    try {
      await replace(file, lines.join("\n"));
    } catch (error) {
      await log(file, "failed", split(did.line ?? old.raw).name); // the entry above did not happen
      throw error;
    }
    return old ?? {};
  });
}

/** Saves one fact. Returns the fact it replaced, or {} for a new one. `stale` tells which of
 *  its labels no longer fit. */
export function save(file, { name, text, also = [], topic, date, said, stale = () => false }) {
  const fact = { name: cleanName(name), text: clean(text) };
  if (!fact.name || !fact.text) throw new Error("a fact needs a name and a text");
  return edit(file, fact.name, (lines, old) => {
    const taken = new Set(parse(lines.join("\n")).flatMap((f) => [f.name, ...f.also].map(nameKey)));
    const more = also.map(clean).filter((w) => w && !taken.has(nameKey(w))); // one word, one fact
    const words = [...new Set([...(old?.also ?? []), ...more])].filter(
      (word) => !stale(word, old?.text ?? ""),
    );
    const note = [
      words.length && `也叫：${words.join("、")}`,
      date,
      said && `「${clean(said).slice(0, 80)}」`,
      ...(old?.notes ?? []),
    ].filter(Boolean);
    const line = `- ${fact.name} = ${fact.text} <!-- ${note.join(" | ")} -->`;
    const where = topic || old?.topic || "其他";
    if (old && old.topic === where) lines.splice(old.line, 0, line);
    else put(lines, where, line);
    return { what: old ? "replaced" : "added", topic: where, line };
  });
}

/** Removes one fact by name. Returns it, or undefined when there is none. */
export const forget = (file, name, seen) =>
  edit(file, name, (_lines, old) => old && { what: "removed" }, seen);

/** Another heading for a fact, e.g. from 家裡 to 專案：搬家. Undefined when there is none. */
export const move = (file, name, topic, seen) =>
  edit(
    file,
    name,
    (lines, old) => {
      if (!old) return undefined;
      put(lines, topic, old.raw);
      return { what: "moved", topic: clean(topic), line: old.raw };
    },
    seen,
  );

/**
 * Takes back the last change to a fact. Doing it twice brings the change back. Nothing happens
 * when the fact was changed by hand since, or would go where `mine(topic)` says no.
 */
export const undo = (file, name, mine = () => true, seen) =>
  edit(
    file,
    name,
    async (lines, old) => {
      const last = (await logged(file, name)).at(-1);
      if (!last || last.now?.line !== old?.raw) return undefined;
      if (last.was && !mine(last.was.topic)) return undefined;
      if (last.was) put(lines, last.was.topic, last.was.line);
      return { what: "undone", topic: last.was?.topic, line: last.was?.line };
    },
    seen,
  );
