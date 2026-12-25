// The owner's side: look, move, undo and remove by hand. No model, no quote needed.
//
//   node cli.mjs list   facts.md            every fact as JSON
//   node cli.mjs find   facts.md 我腳多大    what this message would bring along
//   node cli.mjs move   facts.md 路由器 專案：搬家
//   node cli.mjs undo   facts.md 路由器      takes the last change back
//   node cli.mjs remove facts.md 路由器
import { pick, say } from "./find.js";
import { forget, load, move, parse, undo } from "./store.js";

const [action, file, name, topic] = process.argv.slice(2);
const changes = {
  move: () => topic && move(file, name, topic),
  undo: () => undo(file, name),
  remove: () => forget(file, name),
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
  const done = await changes[action]();
  console.log(done ? "ok" : "nothing changed");
  process.exitCode = done ? 0 : 1;
} else {
  console.error(
    "usage: node cli.mjs list|find|move|undo|remove facts.md [name or message] [topic]",
  );
  process.exitCode = 2;
}
