// OpenClaw wiring only; what happens is in facts.js, find.js and store.js.
import { createFacts, TOOL } from "./facts.js";

const TIMEOUT_MS = 1000; // without the facts the answer still comes

export default {
  id: "facts",
  name: "Facts",
  description: "One line per fact, one place per fact; each turn gets only the few that matter",
  register(api) {
    const facts = createFacts({
      config: api.pluginConfig ?? {},
      log: (line) => api.logger.info(`facts ${line}`),
    });
    api.on("before_prompt_build", (event, ctx) => facts.turn(event, ctx), {
      timeoutMs: TIMEOUT_MS,
    });
    api.registerTool(
      (ctx) =>
        api.pluginConfig?.agents?.[ctx.agentId] && {
          ...TOOL,
          execute: async (_id, params) => ({
            content: [{ type: "text", text: await facts.run(ctx, params) }],
            details: {},
          }),
        },
      { name: TOOL.name },
    );
  },
};
