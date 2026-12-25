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
const NO = /不|別|等|私密|\bno/u;
const FORGET = /刪|忘掉|不用記|不要記|別記|移除|清掉|remove|delete/u;
const BACK = /改回|換回|復原|還原|取消|弄錯|記錯|存錯|不對|不要存|別存|undo|revert/u;

/** Yes as a word of its own: 「好」, 「對，存吧」, but not 「好熱」 or 「是什麼」. */
export const saysYes = (text) => YES.test(fold(text)) && !NO.test(fold(text));
export const saysForget = (text) => FORGET.test(fold(text));
export const saysBack = (text) => BACK.test(fold(text));

const DIGITS = "零一二三四五六七八九";
const UNITS = { 十: 10, 百: 100, 千: 1000 };

/** 一萬八 -> 18000, 兩百三十萬 -> 2300000, 二〇二七 -> 2027 */
function value(run) {
  const chars = [...run.replace(/〇/g, "零").replace(/兩/g, "二")].map((c) =>
    DIGITS.includes(c) ? String(DIGITS.indexOf(c)) : c,
  );
  if (!chars.some((c) => c in UNITS || c === "萬")) return chars.join("");
  let [total, part, number, unit] = [0, 0, "", 1];
  for (const c of chars) {
    if (c === "萬") {
      total += (part + Number(number)) * 10_000;
      [part, number, unit] = [0, "", 10_000];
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
    .replace(/(\d),(?=\d{3})/g, "$1")
    .replace(/(\d)\s+(?=[十百千萬])/g, "$1")
    .replace(/[零〇一二兩三四五六七八九十百千萬\d]+/g, value)
    .replace(/(\d+)點半/g, "$1:30")
    .replace(/(?<!\d)0(?=\d(?!\d))/g, "");
const plain = (text) => squeeze(numbers(text));

/** The parts of a text: numbers, words, and Chinese in pairs. This year and the next go without saying. */
function parts(text) {
  const out = [];
  for (const [run] of numbers(text).matchAll(/\d+|\p{Script=Han}+|[\p{L}\p{N}]+/gu)) {
    if (/\p{Script=Han}/u.test(run) && run.length > 1)
      for (let i = 0; i + 1 < run.length; i++) out.push(run.slice(i, i + 2));
    else out.push(run);
  }
  const year = new Date().getFullYear();
  return out.filter((p) => p !== String(year) && p !== String(year + 1));
}

/** Every longer number and model code of `text` is in one of the others. */
export const sameNumbers = (text, ...others) => {
  const known = others.map(plain).join("\n");
  return parts(text).every((p) => !/\d/.test(p) || p.length < 3 || known.includes(p));
};

/**
 * Whether a fact is made of the owner's words: its longer numbers, at least half of the rest,
 * and something of it new in this message. `before` is what the fact said until now.
 */
export function theirs(text, message, before = "") {
  const [now, known] = [plain(message), `${plain(message)}\n${plain(before)}`];
  const all = parts(text);
  return (
    sameNumbers(text, message, before) &&
    all.some((p) => now.includes(p)) &&
    all.filter((p) => known.includes(p)).length * 2 >= all.length
  );
}
