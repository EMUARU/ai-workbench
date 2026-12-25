// Which facts belong to a message. Plain word matching, no model call.
//
// Chinese has no spaces, so it is compared in pairs of characters; names and "也叫" words
// also count when they stand in the message whole.
import { fold } from "./store.js";

// Pairs that are in every kind of question and say nothing about its subject.
const COMMON = new Set(
  (
    "什麼 怎麼 怎樣 哪個 哪裡 哪一 一個 一下 多少 幾個 我的 你的 他的 是不 不是 是什 是哪 有沒 沒有 可以 可不 " +
    "不可 幫我 給我 告訴 我要 我想 想要 要不 現在 今天 明天 昨天 這個 那個 這次 上次 之前 以後 時候 還有 " +
    "還是 或是 因為 所以 如果 知道 記得 需要 應該 通常 平常 目前 the a an is are was my me you your i it to of in on for " +
    "and or do does did what when where which who how can should please"
  ).split(" "),
);
const HAN = /\p{Script=Han}/u;

export function terms(text) {
  const out = new Set();
  for (const [run] of fold(text).matchAll(
    /\p{Script=Han}+|[\p{L}\p{N}]+(?:[._-][\p{L}\p{N}]+)*/gu,
  )) {
    if (!HAN.test(run)) {
      out.add(run);
      if (/[._-]/.test(run)) for (const part of run.split(/[._-]/)) out.add(part);
    } else for (let i = 0; i + 1 < run.length; i++) out.add(run.slice(i, i + 2));
  }
  for (const word of out) if (word.length < 2 || COMMON.has(word)) out.delete(word);
  return out;
}

/** A name stands in a message: anywhere for Chinese, as a whole word for the rest. */
function stands(name, message) {
  const word = fold(name);
  const at = message.indexOf(word);
  if (at < 0 || !word) return false;
  if (HAN.test(word)) return true;
  const edge = /[a-z0-9]/;
  return !edge.test(message[at - 1] ?? "") && !edge.test(message[at + word.length] ?? "");
}

const NAMED = 3; // a name in the message, against 1 for a rare pair of characters

/** "專案：MLAS" -> "MLAS"; undefined for a fact every conversation may use. */
export const project = (fact) => /^專案[：:]\s*(.+)$/.exec(fact.topic)?.[1];

/** Facts with a score above 0, best first. */
export function rank(facts, message) {
  const asked = terms(message);
  const whole = fold(message);
  const seen = facts.map((f) => ({
    name: terms([f.name, ...f.also].join("\n")),
    text: terms(`${f.topic}\n${f.text}`),
  }));
  const count = new Map();
  for (const s of seen)
    for (const w of new Set([...s.name, ...s.text])) count.set(w, (count.get(w) ?? 0) + 1);
  // 1 for a word only one fact has, falling to 0 for a word they all have.
  const rare = (w) =>
    facts.length < 2 ? 1 : 1 - Math.log(count.get(w)) / Math.log(facts.length + 1);
  return facts
    .map((fact, i) => {
      let score = 0;
      for (const w of asked) {
        if (seen[i].name.has(w)) score += 1.5 * rare(w);
        else if (seen[i].text.has(w)) score += rare(w);
      }
      const names = [fact.name, ...fact.also].filter((n) => stands(n, whole));
      if (names.length)
        score += NAMED * Math.min(1, Math.max(...names.map((n) => fold(n).length)) / 2);
      return { fact, score };
    })
    .filter((r) => r.score > 0)
    .sort((a, b) => b.score - a.score);
}

/**
 * What a conversation may read (ADR 0008): everything general; inside a project also that
 * project and the ones the owner linked to it. The everyday conversation belongs to no project
 * and is where the owner talks about all of them, so there nothing is held back.
 */
export const readable = (facts, space, links = {}) =>
  space
    ? facts.filter((f) => !project(f) || [space, ...(links[space] ?? [])].includes(project(f)))
    : facts;

/** The few facts worth sending with a message. Often none. */
export function pick(all, message, { space, maxFacts = 5, maxChars = 600, least = 0.7 } = {}) {
  const asked = message.slice(0, 4000);
  const words = terms(asked);
  // Outside its project, a project's fact comes only when the message names the project.
  const named = (f) => [...terms(project(f))].some((w) => words.has(w));
  const facts = all.filter((f) => !project(f) || project(f) === space || named(f));
  const ranked = rank(facts, asked);
  const floor = Math.max(least, (ranked[0]?.score ?? 0) * 0.2);
  const out = [];
  let chars = 0;
  for (const { fact, score } of ranked) {
    if (score < floor || out.length >= maxFacts) break;
    const size = say(fact).length + 1;
    if (chars + size > maxChars) continue;
    chars += size;
    out.push(fact);
  }
  return out;
}

export const say = (f) =>
  `- ${project(f) ? `[${project(f)}] ` : ""}${f.name}：${f.text}${f.date ? `（${f.date}）` : ""}`;

/**
 * What a conversation starts with. Few facts: all of them, which is shorter than explaining
 * how to look them up. Many: their names by topic. The model understands that 「我腳多大」
 * means 鞋號, which word matching cannot, so with the names it knows what to look up.
 * The facts of a project the conversation is not about are only counted.
 */
export function overview(facts, { space, maxNames = 1500 } = {}) {
  const here = (f) => !project(f) || project(f) === space;
  const topics = new Map();
  for (const f of facts) topics.set(f.topic, [...(topics.get(f.topic) ?? []), f]);
  const counted = (names) =>
    [...topics].map(([topic, own]) => `${topic}${names(own) ?? `（${own.length}）`}`).join("；");
  const whole = facts.filter(here);
  const size = whole.map(say).join("\n").length;
  if (size <= maxNames) {
    for (const f of whole) topics.delete(f.topic);
    return { whole, names: counted(() => undefined).slice(0, maxNames - size) };
  }
  const names = counted((own) =>
    here(own[0]) ? `：${own.map((f) => f.name).join("、")}` : undefined,
  );
  return {
    whole: [],
    names: names.length <= maxNames ? names : counted(() => undefined).slice(0, maxNames),
  };
}
