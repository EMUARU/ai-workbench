// What the owner said, and whether something rests on it. It compares words, not meaning.
import { fold } from "./store.js";

export const squeeze = (text) => fold(text).replace(/[\s\p{P}]+/gu, "");

/** The page the panel puts before a message is not the owner speaking. */
export function withoutPage(text) {
  const from = text.search(/<card-page[\s>]/);
  if (from < 0) return text.trim();
  const end = text.lastIndexOf("</card-page>");
  return (text.slice(0, from) + (end < from ? "" : text.slice(end + 12))).trim();
}

const YES =
  /^[\s\p{P}\p{S}]*(好|對|嗯|可以|ok|okay|要|是|存|記|行|沒錯|沒問題|當然|yes|y|👌|👍|存一般|一般就好|記下來|記住)(的|啊|吧|喔|呀|哦)?(?=$|[\s\p{P}\p{S}])/u;
const NO = /不|別|等|改|但|可是|應該|算了|取消|私密|[?？]|\bno/u;
const FORGET = /刪|忘掉|不用記|不要記|別記|移除|清掉|remove|delete/u;
const BACK = /改回|換回|復原|還原|弄錯|記錯|存錯|不對|不要存|別存|undo|revert/u;

const VERBS = "(?:刪|忘掉|移除|清掉|改回|換回|復原|還原|弄錯|記錯|存錯|remove|delete|undo|revert)";
const NOT_THAT = new RegExp(
  `(?:不|別|沒|勿|not|n't)[^，,。！!；;]{0,12}${VERBS}|${VERBS}.{0,14}(?:不要|不用|不必)|嗎|[?？]`,
  "u",
);

/** Yes as a word of its own: 「好」, 「對，存吧」, but not 「好熱」 or 「是什麼」. */
export const saysYes = (text) => YES.test(fold(text)) && !NO.test(fold(text));
/** Do it, not 「不要刪」 or 「你刪掉了嗎？」. Whatever this misses costs one question. */
const wants = (what, text) => what.test(text) && !NOT_THAT.test(text);
export const saysForget = (text) => wants(FORGET, fold(text));
export const saysBack = (text) => wants(BACK, fold(text));

const DIGITS = "零一二三四五六七八九";
const UNITS = { 十: 10, 百: 100, 千: 1000 };
const BIG = { 萬: 1e4, 億: 1e8, 兆: 1e12 };

/** 一萬八 -> 18000, 兩百三十萬 -> 2300000, 二〇二七 -> 2027 */
function value(run) {
  const chars = [...run.replace(/〇/g, "零").replace(/兩/g, "二")].map((c) =>
    DIGITS.includes(c) ? String(DIGITS.indexOf(c)) : c,
  );
  if (!chars.some((c) => c in UNITS || c in BIG)) return chars.join("");
  let [total, part, number, unit] = [0, 0, "", 1];
  for (const c of chars) {
    if (c in BIG) {
      total += (part + Number(number)) * BIG[c];
      [part, number, unit] = [0, "", BIG[c]];
    } else if (c in UNITS) {
      part += (number === "" ? 1 : Number(number)) * UNITS[c];
      [number, unit] = ["", UNITS[c]];
    } else {
      if (c === "0") unit = 1; // 一百零五 is 105, 一百五 is 150
      number += c;
    }
  }
  return String(total + part + Number(number) * (unit > 10 && number.length === 1 ? unit / 10 : 1));
}

/** Numbers in one form, however they are written: 三月一號 and 03-01, 六點半 and 06:30. */
const numbers = (text) =>
  fold(text)
    .replace(/一(?=[般起定樣直些下])/g, "壹") // words, not numbers
    .replace(/(\d),(?=\d{3})/g, "$1")
    .replace(/(\d+\.\d+)\s*([十百千萬億兆])/g, (_, n, unit) =>
      String(Math.round(n * (UNITS[unit] ?? BIG[unit]) * 100) / 100),
    )
    .replace(/(\d)\s+(?=[十百千萬億兆])/g, "$1")
    .replace(/[零〇一二兩三四五六七八九十百千萬億兆\d]+/g, value)
    .replace(/(\d+)點半/g, "$1:30")
    .replace(/(?<![\d.])0(?=\d(?!\d))/g, "");

/** Words and numbers as they stand, and Chinese in pairs. */
function parts(text) {
  const out = [];
  for (const [run] of numbers(text).matchAll(/\p{Script=Han}+|[a-z0-9]+(?:\.[0-9]+)*|\p{L}+/gu)) {
    if (/\p{Script=Han}/u.test(run) && run.length > 1)
      for (let i = 0; i + 1 < run.length; i++) out.push(run.slice(i, i + 2));
    else out.push(run);
  }
  return out;
}

// A phone number or a model code in pieces; not 3-5 天.
const JOINED = /\d{2,4}(?:[- ]\d{3,4}){2}(?!\d)|(?=[a-z0-9-]*[a-z])[a-z0-9]+(?:-[a-z0-9]+)+/g;

/** What was said, to look parts up in: whole numbers and words, also 0912-345-678 as one. */
function heard(...texts) {
  const words = new Set();
  let han = "";
  for (const text of texts) {
    for (const p of parts(text)) words.add(p);
    for (const run of numbers(text).match(JOINED) ?? []) words.add(run.replace(/[- ]/g, ""));
    han += `\n${squeeze(numbers(text))}`;
  }
  return (part) => (/\p{Script=Han}/u.test(part) ? han.includes(part) : words.has(part));
}

/** 0912-345-678 as one word when it was said in one piece. */
const joined = (text, known) =>
  text.replace(/[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+/g, (run) => {
    const one = fold(run).replaceAll("-", "");
    return known(one) ? one : run;
  });

/** Every number and model code of `text` was said. */
export function sameNumbers(text, ...said) {
  const known = heard(...said);
  const year = new Date().getFullYear();
  const dated = /(?<!\d)20\d\d(?!\d)/.test(said.map(numbers).join("\n"));
  const fine = (p) =>
    !/\d/.test(p) ||
    (!dated && [year, year + 1].includes(Number(p))) || // goes without saying
    known(p);
  return parts(joined(text, known)).every(fine);
}

/**
 * Whether a fact is made of the owner's words: its numbers, at least half of the rest, and
 * something of it new in this message. `before` is what the fact said until now.
 */
export function theirs(text, message, before = "") {
  const [now, known] = [heard(message), heard(message, before)];
  const all = parts(joined(text, known));
  return (
    sameNumbers(text, message, before) &&
    all.some(now) &&
    all.filter(known).length * 2 >= all.length
  );
}
