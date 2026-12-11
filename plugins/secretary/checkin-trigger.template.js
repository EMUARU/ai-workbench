// OpenClaw automation condition script for the secretary's daytime check-in.
// install-secretary.ps1 copies this file and fills in __SECRETARY_CMD__.
//
// It asks the secretary (plain Python, no model) whether anything is new.
// Nothing new -> fire: false, so no model turn runs and no quota is spent.
// Errors are thrown on purpose: a silent watcher would look healthy while broken.
const cmd = __SECRETARY_CMD__ + " checkin";
const response = await exec({ command: cmd });
if (response.status !== "completed" || response.exitCode !== 0) {
  const output = String(response.message || response.aggregated || "").slice(-300);
  throw new Error("secretary checkin failed (exit " + response.exitCode + "): " + output);
}
const text = String(response.aggregated || "").trim();
const result = JSON.parse(text.slice(text.indexOf("{")));
if (!result.fire) {
  return { fire: false };
}
return { fire: true, message: result.message };
