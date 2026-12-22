// OpenClaw wiring only; the decision is in route.js and the policy in ai_workbench.router.hints.
import { createRouter } from "./route.js";

const TIMEOUT_MS = 1000; // OpenClaw has no default limit for this hook

export default {
  id: "per-turn-router",
  name: "Per-turn router",
  description: "Uses the model ai-workbench's router picked for each chat turn",
  register(api) {
    const router = createRouter({
      config: api.pluginConfig ?? {},
      readSession: (key) => api.runtime.agent.session.getSessionEntryAsync(key),
      readHostConfig: () => api.runtime.config.current(),
      log: (line) => api.logger.info(`per-turn-router ${line}`),
    });
    api.on("before_model_resolve", (_event, ctx) => router.resolve(ctx), { timeoutMs: TIMEOUT_MS });
    api.on("model_call_ended", (event) => router.modelCallEnded(event));
  },
};
