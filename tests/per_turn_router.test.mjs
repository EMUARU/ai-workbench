// Per-turn router plugin (#88). Run: node --test tests/per_turn_router.test.mjs
// Expected values come from docs/router-per-turn.md, properties 1-6.
import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, beforeEach, test } from "node:test";
import plugin from "../plugins/per-turn-router/index.js";
import { createRouter } from "../plugins/per-turn-router/route.js";

const NOW = Date.parse("2026-12-22T04:00:00Z");
const MIN = 60_000;
const at = (minutes) => new Date(NOW + minutes * MIN).toISOString();
const CTX = {
  trigger: "user",
  agentId: "main",
  sessionKey: "agent:main:main",
  modelProviderId: "openai",
  modelId: "gpt-x",
};
const TO_CLAUDE = {
  providerOverride: "anthropic",
  modelOverride: "claude-x",
  fallbacksOverride: ["openai/gpt-x"],
};

let dir, file, clock, entry, hostConfig, logs;
before(async () => (dir = await mkdtemp(join(tmpdir(), "ptr-"))));
after(() => rm(dir, { recursive: true, force: true }));
beforeEach(() => {
  file = join(dir, "route-hints.json");
  clock = NOW;
  entry = {};
  hostConfig = {};
  logs = [];
});

const hints = (over = {}, top = {}) => ({
  version: 1,
  generated_at: at(-1),
  agents: {
    main: { account: "claude", provider: "anthropic", model: "claude-x", valid_until: at(30), ...over },
  },
  ...top,
});
const save = (data) => writeFile(file, typeof data === "string" ? data : JSON.stringify(data));
const router = (config = {}) =>
  createRouter({
    config: { hintsFile: file, allowedProviders: ["openai", "anthropic"], ...config },
    readSession: async () => (entry instanceof Error ? Promise.reject(entry) : entry),
    readHostConfig: () => hostConfig,
    log: (line) => logs.push(line),
    now: () => clock,
  });

test("a fresh hint switches the model and keeps the normal model as fallback", async () => {
  await save(hints());
  assert.deepEqual(await router().resolve(CTX), TO_CLAUDE);
});

test("the owner's configured fallbacks stay behind the normal model", async () => {
  await save(hints());
  hostConfig = { agents: { defaults: { model: { primary: "openai/gpt-x", fallbacks: ["a/b", "anthropic/claude-x"] } } } };
  assert.deepEqual((await router().resolve(CTX)).fallbacksOverride, ["openai/gpt-x", "a/b"]);
  hostConfig.agents.entries = { main: { model: "openai/gpt-x" } }; // its own model, no fallbacks
  assert.deepEqual((await router().resolve(CTX)).fallbacksOverride, ["openai/gpt-x"]);
});

test("no change when the hint is the model already in use", async () => {
  await save(hints({ provider: "openai", model: "gpt-x" }));
  assert.equal(await router().resolve(CTX), undefined);
});

test("expires exactly at valid_until", async () => {
  await save(hints());
  const r = router();
  clock = NOW + 30 * MIN - 1;
  assert.deepEqual(await r.resolve(CTX), TO_CLAUDE);
  clock = NOW + 30 * MIN;
  assert.equal(await r.resolve(CTX), undefined);
});

test("anything wrong with the file leaves the model alone", async () => {
  const bad = [
    "", "{", "null", "[]", '"x"', "x".repeat(70_000),
    { ...hints(), version: 2 },
    { ...hints(), agents: null },
    hints({}, { generated_at: at(10) }), // clock moved back: age unknown
    hints({}, { generated_at: undefined }),
    hints({ valid_until: "soon" }), hints({ valid_until: undefined }),
    hints({ valid_until: NOW + MIN }), // must be an ISO string
    hints({ provider: "" }), hints({ provider: 5 }), hints({ model: null }), hints({ model: " " }),
  ];
  for (const data of bad) {
    await save(data);
    assert.equal(await router().resolve(CTX), undefined, JSON.stringify(data).slice(0, 90));
  }
  await rm(file);
  assert.equal(await router().resolve(CTX), undefined);
});

test("only providers the owner allowed, none by default", async () => {
  await save(hints({ provider: "openrouter" }));
  assert.equal(await router().resolve(CTX), undefined);
  await save(hints());
  assert.equal(await router({ allowedProviders: undefined }).resolve(CTX), undefined);
});

test("agents that are not listed are never touched", async () => {
  await save(hints());
  for (const agentId of ["private", undefined, "constructor", "__proto__"])
    assert.equal(await router().resolve({ ...CTX, agentId }), undefined);
});

test("only the owner's own chat turns", async () => {
  await save(hints());
  for (const trigger of ["cron", "heartbeat", "memory", undefined])
    assert.equal(await router().resolve({ ...CTX, trigger }), undefined);
  for (const kind of ["inter_session", "internal_system"])
    assert.equal(await router().resolve({ ...CTX, inputProvenance: { kind } }), undefined);
  const mine = { ...CTX, inputProvenance: { kind: "external_user" } };
  assert.deepEqual(await router().resolve(mine), TO_CLAUDE);
});

test("a model the owner picked always wins", async () => {
  await save(hints());
  for (entry of [
    { modelOverride: "gpt-y", modelOverrideSource: "user" },
    { modelOverrideSource: "default" },
    { modelOverride: "gpt-y" }, // written by old versions, always the owner's
  ])
    assert.equal(await router().resolve(CTX), undefined, JSON.stringify(entry));
  entry = { modelOverrideSource: "default" };
  assert.deepEqual(await router({ defaultPickMeansAuto: true }).resolve(CTX), TO_CLAUDE);
  entry = undefined; // a brand new conversation
  assert.deepEqual(await router().resolve(CTX), TO_CLAUDE);
});

test("no change when the owner's pick cannot be checked", async () => {
  await save(hints());
  entry = new Error("store closed");
  assert.equal(await router().resolve(CTX), undefined);
  entry = {};
  assert.equal(await router().resolve({ ...CTX, sessionKey: undefined }), undefined);
  assert.equal(await router().resolve({ ...CTX, modelId: undefined }), undefined);
});

test("a failing model is left alone for the cooldown", async () => {
  await save(hints({ valid_until: at(120) }));
  const r = router({ cooldownMinutes: 10 });
  const call = (over) => r.modelCallEnded({ provider: "anthropic", model: "claude-x", runId: "1", ...over });
  call({ outcome: "error", failureKind: "aborted" });
  assert.deepEqual(await r.resolve(CTX), TO_CLAUDE); // the owner pressed stop
  call({ outcome: "error", model: "claude-other" });
  assert.deepEqual(await r.resolve(CTX), TO_CLAUDE); // another model's failure
  call({ outcome: "error" });
  assert.equal(await r.resolve(CTX), undefined);
  call({ outcome: "completed", runId: "2" }); // another conversation, maybe started earlier
  call({ outcome: "completed", model: "claude-other" });
  assert.equal(await r.resolve(CTX), undefined);
  clock = NOW + 10 * MIN;
  assert.deepEqual(await r.resolve(CTX), TO_CLAUDE);
  call({ outcome: "error", runId: undefined });
  call({ outcome: "completed", runId: undefined }); // cannot be told to be the same turn
  assert.equal(await r.resolve(CTX), undefined);
  clock = NOW + 20 * MIN;
  call({ outcome: "error" });
  call({ outcome: "completed" }); // the same turn got through on a retry
  assert.deepEqual(await r.resolve(CTX), TO_CLAUDE);
});

test("a hint that ends while the session is being read is not used", async () => {
  await save(hints());
  const slow = (step) => {
    const r = createRouter({
      config: { hintsFile: file, allowedProviders: ["anthropic"] },
      readSession: async () => step(r),
      readHostConfig: () => hostConfig,
      log() {},
      now: () => clock,
    });
    return r.resolve(CTX);
  };
  assert.equal(await slow(() => void (clock = NOW + 30 * MIN)), undefined);
  clock = NOW;
  const fail = { provider: "anthropic", model: "claude-x", runId: "1", outcome: "error" };
  assert.equal(await slow((r) => r.modelCallEnded(fail)), undefined);
});

test("a broken logger or host config leaves the model alone", async () => {
  await save(hints());
  const boom = () => {
    throw new Error("boom");
  };
  for (const broken of [{ log: boom }, { readHostConfig: boom }]) {
    const r = createRouter({
      config: { hintsFile: file, allowedProviders: ["anthropic"] },
      readSession: async () => ({}), readHostConfig: () => ({}), log() {}, now: () => clock, ...broken,
    });
    assert.equal(await r.resolve(CTX), undefined);
  }
});

test("logs a change once, without any message text", async () => {
  await save(hints());
  const r = router();
  await r.resolve({ ...CTX, prompt: "secret" });
  await r.resolve({ ...CTX, prompt: "secret" });
  assert.deepEqual(logs, ["main: anthropic/claude-x"]);
});

test("registers with its own time limit", async () => {
  const soon = new Date(Date.now() + 10 * MIN).toISOString(); // this one uses the real clock
  await save(hints({ valid_until: soon }, { generated_at: new Date().toISOString() }));
  const on = {};
  plugin.register({
    pluginConfig: { hintsFile: file, allowedProviders: ["anthropic"] },
    logger: { info() {} },
    runtime: {
      agent: { session: { getSessionEntryAsync: async () => ({}) } },
      config: { current: () => ({}) },
    },
    on: (name, handler, opts) => (on[name] = { handler, opts }),
  });
  assert.deepEqual(on.before_model_resolve.opts, { timeoutMs: 1000 });
  assert.ok(on.model_call_ended);
  const read = await on.before_model_resolve.handler({ prompt: "x" }, { ...CTX });
  assert.deepEqual(read, TO_CLAUDE);
});
