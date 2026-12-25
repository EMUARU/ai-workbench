// How often the facts plugin brings what a message needs, on evals/facts. No model is called.
//
//   node scripts/eval_facts.mjs            both halves, as JSON
//
// Even questions were used to tune find.js, odd ones only to measure it (docs/facts.md).
// lookups.json: what a model that saw only the names and the message chose to look up.
import { readFileSync } from "node:fs";
import { overview, pick, rank, say } from "../plugins/facts/find.js";

const read = (name) =>
  JSON.parse(readFileSync(new URL(`../evals/facts/${name}.json`, import.meta.url), "utf8"));
const facts = read("facts").map((f) => ({ ...f, date: "2026-12-26" }));
const lookups = new Map(read("lookups").map((l) => [l.id, l.lookup]));

const out = {
  facts: facts.length,
  allCharacters: facts.map(say).join("\n").length,
  namesCharacters: overview(facts).names.length,
};
for (const [half, parity] of [
  ["tuned", 0],
  ["held", 1],
]) {
  const sum = {
    needs: 0,
    came: 0,
    afterLookup: 0,
    lookups: 0,
    needless: 0,
    characters: 0,
    messages: 0,
  };
  read("questions").forEach((q, id) => {
    if (id % 2 !== parity) return;
    const sent = pick(facts, q.message);
    const have = new Set(sent.map((f) => f.name));
    const all = () => q.needs.every((n) => have.has(n));
    sum.messages++;
    sum.characters += sent.map(say).join("\n").length;
    if (q.needs.length) sum.needs++;
    if (q.needs.length && all()) sum.came++;
    const looked = lookups.get(id) ?? [];
    if (looked.length) sum[q.needs.length ? "lookups" : "needless"]++;
    for (const words of looked)
      for (const r of rank(facts, words).slice(0, 8)) have.add(r.fact.name);
    if (q.needs.length && all()) sum.afterLookup++;
  });
  sum.characters = Math.round(sum.characters / sum.messages);
  if (!parity) for (const key of ["afterLookup", "lookups", "needless"]) delete sum[key];
  out[half] = sum;
}
console.log(JSON.stringify(out, null, 1));
