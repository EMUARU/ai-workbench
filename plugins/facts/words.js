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
  /^[\s\p{P}\p{S}]*(好|對|嗯|可以|ok|okay|要|是|存|記|行|沒錯|沒問題|當然|確定|對對|嗯嗯|yes|yep|yeah|sure|y|👌|👍|存一般|一般就好|記下來|記住)(的|啊|吧|喔|呀|哦)?(?=$|[\s\p{P}\p{S}])/u;
const NO = /不|別|等|改|但|可是|應該|算了|取消|私密|[?？]|\bno/u;
// Not 「我忘了密碼」, 「不要忘了它」, "don't forget" or "forget it" (never mind).
const FORGET =
  /刪|忘掉|(?:^|[，,。])(?:就|那就)?忘了[吧它]|不用記|不要記|別記|不用留(?!言)|移除|清掉|remove|delete|(?:^|please |just |[.,;!] *)forget\b(?! it\b)/u;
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

// A number is what the owner wrote, with its sign, point and unit. It is never worked out:
// 三四百 is not 3400, and every rule that turned one form into another, or left one out, let
// some wrong amount through. When in doubt more is taken as part of it, which costs a question.
const NUM = "0-9零〇一二兩两三四五六七八九十廿卅百千萬万億亿兆壹貳贰參叁肆伍陸陆柒捌玖拾佰仟幾几半";
const RUN = new RegExp(
  `[a-z${NUM}點点多餘余負负.,:/'’‘·~+%‰_–—−-]+(?: ?\\p{Script=Han}{1,2}[半多幾几])?`,
  "gu",
);
const HAS_NUM = new RegExp(`[${NUM}]`, "u");
const HAN = /\p{Script=Han}/u;

/** Numbers and model codes whole, other words, and Chinese in pairs. */
function parts(text) {
  const numbers = [];
  const rest = fold(text.replace(/[，、。；]/g, " "))
    .replace(/零下 */g, "-")
    .replace(/(\d) +(?=\d)|(\d), +(?=\d{3}(?!\d))/g, "$1$2_")
    .replace(new RegExp(`([${NUM}點点]) +(?=[a-z${NUM}點点%])`, "gu"), "$1")
    .replace(RUN, (run) => {
      if (!HAS_NUM.test(run)) return run;
      numbers.push(run.replace(/^[,:/'’‘·~_]+| |[.,:/'’‘·~+_–—−-]+$/g, ""));
      return " ";
    });
  const words = [];
  for (const [run] of rest.matchAll(/\p{Script=Han}+|[^\P{L}\p{Script=Han}]+/gu)) {
    if (HAN.test(run) && run.length > 1)
      for (let k = 0; k + 1 < run.length; k++) words.push(run.slice(k, k + 2));
    else words.push(run);
  }
  return { numbers, words };
}

/** Every number of `text` stands in one of the others exactly so. */
export function sameNumbers(text, ...said) {
  const known = new Set(said.flatMap((t) => parts(t).numbers));
  return parts(text).numbers.every((n) => known.has(n));
}

// What stands between the words of a name: 「測試倉庫的備用鑰匙」, 「搬家那件事」.
const JOINS = /[的之和與跟了這那個條件事把\s\p{P}]+/u;

/** The longest piece both have, in characters. */
function shared(a, b) {
  let best = "";
  for (let i = 0; i < a.length; i++)
    while (b.includes(a.slice(i, i + best.length + 1)) && i + best.length < a.length)
      best = a.slice(i, i + best.length + 1);
  return best;
}

// Words that ask or point, and name nothing.
const POINTING =
  /刪除|刪掉|忘掉|忘了|移除|清掉|不用|不要|別記|剛剛|剛才|可以|確定|確認|麻煩|沒錯|就是|第[一二三四五六七八]|兩個|\b(?:remove|delete|forget|please|just|this|that|one|it|yes|yep|yeah|sure|ok|okay|the|my|about)\b|[這那此它條個件筆項事的了吧啊喔嗯好對請幫我把也就先說講存記留刪掉要都一是]/gu;

/**
 * How `text` names a fact: the whole of a label, or the longest piece of one, when that is at
 * least half of it (「備用鑰匙」 for 測試倉庫的備用鑰匙). A smaller piece is only `touched`.
 */
function naming(fact, text) {
  const said = squeeze(text);
  const pieces = fold(text).split(JOINS).filter(Boolean);
  let best = { piece: "", whole: false, enough: false };
  for (const label of [fact.name, ...fact.also]) {
    const all = squeeze(label);
    if (all && said.includes(all)) {
      if (!best.whole || all.length > best.piece.length)
        best = { piece: all, whole: true, enough: true };
      continue;
    }
    if (best.whole) continue;
    const words = fold(label).split(JOINS).filter(Boolean);
    const size = words.join("").length;
    for (const word of words)
      for (const piece of pieces) {
        const part = shared(word, piece);
        if (part.length < 2 || part.length <= best.piece.length) continue;
        best = { piece: part, whole: false, enough: part.length * 2 >= size };
      }
  }
  return best;
}

/** Whether `text` names this fact and no other one of `facts` as well or better. */
export function names(text, fact, facts) {
  if (text.length > 4000) return false; // compared with every fact: a question is quicker
  const mine = naming(fact, text);
  if (!mine.enough) return false;
  if (!mine.whole) {
    // 「公司鑰匙刪掉」 is not about 家裡鑰匙: all that was said must fit one label.
    const left = fold(text).replace(POINTING, " ").split(JOINS).filter(Boolean);
    const labels = [fact.name, ...fact.also].map(squeeze);
    if (!labels.some((label) => left.every((word) => label.includes(word)))) return false;
  }
  return facts.every((f) => {
    if (f === fact) return true;
    const { piece } = naming(f, text);
    const less = mine.piece.includes(piece) && piece.length < mine.piece.length;
    const more = piece.includes(mine.piece) && piece.length > mine.piece.length;
    // 「路由器和印表機都刪掉」 names both; 「備用鑰匙刪掉」 does not name 鑰匙.
    return less || (mine.whole && !more);
  });
}

/** 「那條刪掉」 points at what was just talked about; 「電視的事刪掉」 names something itself. */
export const onlyPoints = (text) => !squeeze(fold(text).replace(POINTING, ""));

/** A label with a number the fact had before and has no more: the old shelf in 「B3 的鑰匙」. */
export function outdated(label, before, now) {
  const old = new Set(parts(before).numbers);
  return parts(label).numbers.some((n) => old.has(n) && !sameNumbers(n, now));
}

/**
 * Whether a fact is made of the owner's words: its numbers, at least half of the rest, and
 * something of it new in this message. `before` is what the fact said until now.
 */
export function theirs(text, message, before = "") {
  const all = Object.values(parts(text)).flat();
  const now = new Set(Object.values(parts(message)).flat());
  const known = new Set([...now, ...Object.values(parts(before)).flat()]);
  const single = (p) => p.length === 1 && HAN.test(p) && `${message}\n${before}`.includes(p);
  return (
    sameNumbers(text, message, before) &&
    all.some((p) => now.has(p) || (single(p) && message.includes(p))) &&
    all.filter((p) => known.has(p) || single(p)).length * 2 >= all.length
  );
}
