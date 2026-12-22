// The decision for one chat turn. No OpenClaw imports, so it can be tested on its own.
// Every doubt ends in `undefined`: OpenClaw then uses the model it would have used anyway.
import { open } from "node:fs/promises";

const MAX_BYTES = 64 * 1024;
const CLOCK_SLACK_MS = 60_000;
const DEFAULT_COOLDOWN_MIN = 15;

const text = (value) => typeof value === "string" && value.trim() !== "";
const time = (value) => (typeof value === "string" ? Date.parse(value) : NaN);

async function readHints(path) {
  const handle = await open(path, "r");
  try {
    if ((await handle.stat()).size > MAX_BYTES) return undefined;
    return JSON.parse(await handle.readFile("utf8"));
  } finally {
    await handle.close();
  }
}

/** The hint for this agent if it can be trusted right now. */
function freshHint(data, agentId, now) {
  if (data?.version !== 1 || !text(agentId)) return undefined;
  if (!(time(data.generated_at) <= now + CLOCK_SLACK_MS)) return undefined;
  if (!data.agents || !Object.hasOwn(data.agents, agentId)) return undefined;
  const hint = data.agents[agentId];
  if (!text(hint?.provider) || !text(hint.model)) return undefined;
  return now < time(hint.valid_until) ? hint : undefined;
}

/** The fallbacks this agent already has in the OpenClaw settings. */
function configuredFallbacks(config, agentId) {
  const model = config?.agents?.entries?.[agentId]?.model ?? config?.agents?.defaults?.model;
  return Array.isArray(model?.fallbacks) ? model.fallbacks.filter(text) : [];
}

function ownerPicked(session, defaultPickMeansAuto) {
  const source = session?.modelOverrideSource;
  if (source === "default") return !defaultPickMeansAuto;
  return source === "user" || (source === undefined && text(session?.modelOverride));
}

export function createRouter({ config, readSession, readHostConfig, log, now = Date.now }) {
  const allowed = new Set(config.allowedProviders ?? []);
  const cooldownMs = (config.cooldownMinutes ?? DEFAULT_COOLDOWN_MIN) * 60_000;
  const failures = new Map(); // "provider/model" -> { at, runId } of its last failure
  const lastLogged = new Map(); // agent -> last line, so a change is logged once

  const cooling = (ref) => now() - (failures.get(ref)?.at ?? -Infinity) < cooldownMs;

  async function choose(ctx) {
    // Background work has its own path through the router and must not borrow this one.
    if (ctx.trigger !== "user") return undefined;
    if (ctx.inputProvenance && ctx.inputProvenance.kind !== "external_user") return undefined;
    // Without these, neither the owner's pick nor the way back can be known.
    if (!text(ctx.sessionKey) || !text(ctx.modelProviderId) || !text(ctx.modelId)) return undefined;
    const data = await readHints(config.hintsFile);
    const usable = () => {
      const hint = freshHint(data, ctx.agentId, now());
      if (!hint || !allowed.has(hint.provider)) return undefined;
      return cooling(`${hint.provider}/${hint.model}`) ? undefined : hint;
    };
    if (!usable()) return undefined;
    const session = await readSession({ sessionKey: ctx.sessionKey, agentId: ctx.agentId });
    if (ownerPicked(session, config.defaultPickMeansAuto === true)) return undefined;
    return usable(); // again: it may have ended, or failed elsewhere, during the read
  }

  function logChange(agentId, line) {
    if ((lastLogged.get(agentId) ?? "normal model") !== line) log(`${agentId}: ${line}`);
    lastLogged.set(agentId, line);
  }

  async function decide(ctx) {
    const hint = await choose(ctx);
    const normal = `${ctx.modelProviderId}/${ctx.modelId}`;
    const target = hint ? `${hint.provider}/${hint.model}` : normal;
    if (target === normal) {
      logChange(ctx.agentId, "normal model");
      return undefined;
    }
    // Without a list, OpenClaw fails the whole turn when the chosen model fails.
    const back = [normal, ...configuredFallbacks(readHostConfig(), ctx.agentId)];
    logChange(ctx.agentId, target);
    return {
      providerOverride: hint.provider,
      modelOverride: hint.model,
      fallbacksOverride: [...new Set(back)].filter((ref) => ref !== target),
    };
  }

  return {
    async resolve(ctx) {
      try {
        return await decide(ctx);
      } catch {
        return undefined; // missing file, bad JSON, session store closed
      }
    },

    modelCallEnded({ provider, model, runId, outcome, failureKind }) {
      const ref = `${provider}/${model}`;
      if (outcome !== "completed") {
        if (failureKind !== "aborted") failures.set(ref, { at: now(), runId });
      } else if (text(runId) && failures.get(ref)?.runId === runId) {
        failures.delete(ref); // the same turn got through on a retry
      }
    },
  };
}
