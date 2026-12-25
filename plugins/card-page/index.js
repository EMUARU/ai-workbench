// OpenClaw wiring only; what is said is in page.js, what the page holds in
// ai_workbench.secretary.commitments.page.
import { createPages } from "./page.js";

export default {
  id: "card-page",
  name: "Card page",
  description: "Starts a card's conversation from the card's short page",
  register(api) {
    const pageFor = createPages({
      cardsFile: api.pluginConfig?.cardsFile ?? "",
      log: (line) => api.logger.warn(`card-page: ${line}`),
    });
    api.on("before_prompt_build", pageFor, { timeoutMs: 1000 });
  },
};
