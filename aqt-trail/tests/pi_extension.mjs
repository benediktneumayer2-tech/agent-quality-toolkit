import assert from "node:assert/strict";
import { appendFileSync, readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";

const [, , extension, output, cwd] = process.argv;
if (extension === "record") {
  const event = JSON.parse(readFileSync(0, "utf8"));
  appendFileSync(output, JSON.stringify(event) + "\n");
  if (event.tool_use_id === "report-failed" && event.hook_event_name !== "ToolPolicy") {
    console.log(JSON.stringify({ exit: 1, warning: "AQT could not write the hook report to the trail." }));
    process.exit(0);
  }
  console.log(JSON.stringify({ exit: 0, stdout: event.hook_event_name === "ToolPolicy" ? "refuse" : "" }));
  process.exit(0);
}

for (const name of ["AQT_ACTIVITY_HOOK_SOCKET", "AQT_ACTIVITY_HOOK_PIPE", "AQT_PI_HOOK_PORT_FILE", "AQT_PI_EXPLICIT"]) {
  delete process.env[name];
}
process.env.AQT_PI_COMMAND = JSON.stringify([process.execPath, fileURLToPath(import.meta.url), "record", output]);
const { default: register } = await import(pathToFileURL(extension).href);
const handlers = new Map();
register({ on(name, handler) { handlers.set(name, handler); } });
const warnings = [];
const ctx = { cwd, sessionManager: { getSessionId: () => "pi-session" },
  hasUI: true, ui: { notify: (message) => warnings.push(message) } };
const emit = (name, event) => handlers.get(name)(event, ctx);
const call = { toolName: "read", toolCallId: "child", parentToolCallId: "parent" };
await emit("session_start", { reason: "startup" });
await emit("tool_execution_start", { ...call, args: { path: "keys/key" } });
const decision = await emit("tool_call", { ...call, input: { path: "keys/key" } });
assert.equal(decision.block, true);
assert.match(decision.reason, /named AQT's files/);
await emit("tool_execution_end", { ...call, isError: true, result: decision.reason });
await emit("user_bash", { cwd, command: "echo hello", excludeFromContext: true });
await emit("session_shutdown", { reason: "quit" });

const events = readFileSync(output, "utf8").trim().split("\n").map(JSON.parse);
assert.deepEqual(events.map((e) => e.hook_event_name),
  ["SessionStart", "PreToolUse", "ToolPolicy", "PostToolUse", "PreToolUse", "SessionEnd"]);
assert.ok(events.every((e) => e.harness === "pi" && e.session_id === "pi-session"));
assert.deepEqual(events.slice(1, 4).map((e) => e.parent_tool_call_id), ["parent", "parent", "parent"]);
assert.equal(events[3].refused, true);
assert.equal(events[3].tool_response.is_error, true);
assert.equal(events[4].tool_origin, "user");
assert.equal(events[4].tool_input.command, "echo hello");

const unreported = { ...call, toolCallId: "report-failed" };
await emit("tool_execution_start", { ...unreported, args: { path: "keys/key" } });
const denied = await emit("tool_call", { ...unreported, input: { path: "keys/key" } });
assert.equal(denied?.block, true);
assert.doesNotMatch(denied.reason, /recorded/);
await emit("tool_execution_end", { ...unreported, isError: true, result: denied.reason });
assert.deepEqual(warnings, ["AQT could not write the hook report to the trail."]);

process.env.AQT_PI_COMMAND = JSON.stringify([output]);
await emit("tool_execution_start", { ...call, args: { path: "keys/key" } });
assert.equal(await emit("tool_call", { ...call, input: { path: "keys/key" } }), undefined);
await emit("tool_execution_end", { ...call, isError: false });
await emit("user_bash", { cwd, command: "echo recorder unavailable" });
