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

// A number is what the owner wrote, sign, unit and all. It is never worked out: 三四百 is not
// 3400, and every rule that turned one into another let some wrong amount through.
const NUM = "0-9零〇一二兩两三四五六七八九十廿百千萬万億亿兆";
const NUMBER = new RegExp(`[-+−]?[a-z]*[${NUM}][a-z${NUM}]*(?:[.,:/~-]+[a-z${NUM}]+)*[%‰]?`, "gu");
const HAN = /\p{Script=Han}/u;

const even = (text) =>
  fold(text)
    .replace(/一(?=[般起定樣直些下])/g, "壹") // words, not numbers
    .replace(new RegExp(`([${NUM}])\\s+(?=[a-z萬万億亿兆百千%])`, "gu"), "$1");

/** Numbers and model codes whole, other words, and Chinese in pairs. */
function parts(text) {
  const plain = even(text);
  const numbers = plain.match(NUMBER) ?? [];
  const words = [];
  for (const [run] of plain
    .replace(NUMBER, " ")
    .matchAll(/\p{Script=Han}+|[^\P{L}\p{Script=Han}]+/gu)) {
    if (HAN.test(run) && run.length > 1)
      for (let i = 0; i + 1 < run.length; i++) words.push(run.slice(i, i + 2));
    else words.push(run);
  }
  return { numbers, words };
}

/** Every number of `text` stands in one of the others exactly so. */
export function sameNumbers(text, ...said) {
  const known = new Set(said.flatMap((t) => parts(t).numbers));
  return parts(text).numbers.every((n) => known.has(n));
}

/**
 * Whether a fact is made of the owner's words: its numbers, at least half of the rest, and
 * something of it new in this message. `before` is what the fact said until now.
 */
export function theirs(text, message, before = "") {
  const all = Object.values(parts(text)).flat();
  const now = new Set(Object.values(parts(message)).flat());
  const known = new Set([...now, ...Object.values(parts(before)).flat()]);
  const single = (p) => p.length === 1 && HAN.test(p) && even(`${message}\n${before}`).includes(p);
  return (
    sameNumbers(text, message, before) &&
    all.some((p) => now.has(p) || (single(p) && even(message).includes(p))) &&
    all.filter((p) => known.has(p) || single(p)).length * 2 >= all.length
  );
}
