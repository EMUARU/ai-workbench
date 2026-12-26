// The owner's side: look, move, undo and remove by hand. No model, no quote needed.
//
//   node cli.mjs list   facts.md            every fact as JSON
//   node cli.mjs find   facts.md 我腳多大    what this message would bring along
//   node cli.mjs move   facts.md 路由器 專案：搬家
//   node cli.mjs undo   facts.md 路由器      takes the last change back
//   node cli.mjs remove facts.md 路由器
//
// --seen '{"topic":"家裡","text":"ASUS"}' at the end of a change (`{}`: no such fact): do it only
// when that is what stands there. Otherwise "changed" or "twice", and nothing happens.
import { pick, say } from "./find.js";
import { Changed, Twice, forget, load, move, parse, undo } from "./store.js";

const args = process.argv.slice(2);
const seen = args.at(-2) === "--seen" ? JSON.parse(args.splice(-2)[1]) : undefined;
const [action, file, name, topic] = args;
const changes = {
  move: () => topic && move(file, name, topic, seen),
  undo: () => undo(file, name, undefined, seen),
  remove: () => forget(file, name, seen),
};

if (action === "list" && file) {
  console.log(JSON.stringify(parse(await load(file)).map(({ line: _, ...fact }) => fact)));
} else if (action === "find" && name) {
  console.log(
    pick(parse(await load(file)), name)
      .map(say)
      .join("\n"),
  );
} else if (changes[action] && name) {
  const said = await changes[action]().then(
    (done) => (done ? "ok" : "nothing changed"),
    (error) => {
      if (error instanceof Changed) return "changed";
      if (error instanceof Twice) return "twice";
      throw error;
    },
  );
  console.log(said);
  process.exitCode = said === "ok" ? 0 : 1;
} else {
  console.error(
    "usage: node cli.mjs list|find|move|undo|remove facts.md [name or message] [topic]",
  );
  process.exitCode = 2;
}
