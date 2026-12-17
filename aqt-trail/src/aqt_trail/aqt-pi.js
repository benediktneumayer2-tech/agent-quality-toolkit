// AQT's pi extension.
import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { readFileSync, realpathSync } from "node:fs";
import { createConnection } from "node:net";
import { basename, dirname, isAbsolute, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const file = fileURLToPath(import.meta.url);
const installed = basename(file) === "index.js";
const argv = ["trail", "hook", "pi"];
const exec = promisify(execFile);
const timeout = 2500;
const refusal = "AQT refused this tool call because it named AQT's files.";

function relay(address, payload) {
  return new Promise((resolve) => {
    const socket = createConnection(address);
    let response = "";
    const finish = (result) => {
      socket.destroy();
      resolve(result);
    };
    socket.setEncoding("utf8");
    socket.setTimeout(timeout, () => finish());
    socket.on("error", () => finish());
    socket.on("close", () => finish());
    const request = JSON.stringify({ argv, input: payload }) + "\n";
    socket.on("connect", () => socket.write(request));
    socket.on("data", (chunk) => {
      response += chunk;
      if (response.includes("\n")) {
        try {
          finish(JSON.parse(response));
        } catch {
          finish();
        }
      }
    });
  });
}

async function report(event) {
  const payload = JSON.stringify({ harness: "pi", ...event });
  const socket = process.env.AQT_ACTIVITY_HOOK_SOCKET || process.env.AQT_ACTIVITY_HOOK_PIPE;
  const portFile = process.env.AQT_PI_HOOK_PORT_FILE;
  const unobserved = process.env.AQT_PI_COMMAND;
  if (socket || portFile) {
    const address = socket ? { path: socket } :
      { host: "127.0.0.1", port: Number(readFileSync(portFile, "utf8")) };
    return await relay(address, payload) ?? { exit: 1, warning: "AQT could not reach the tool hook relay." };
  }
  let command, config;
  if (unobserved) {
    command = JSON.parse(unobserved);
  } else if (installed) {
    const settings = JSON.parse(readFileSync(join(dirname(file), "projects.json"), "utf8"));
    const cwd = realpathSync(event.cwd);
    const root = Object.keys(settings.projects).filter((root) => {
      const path = relative(root, cwd);
      return !isAbsolute(path) && path.split(/[\\/]/)[0] !== "..";
    }).sort((a, b) => b.length - a.length)[0];
    if (!root) return;
    config = settings.projects[root];
    command = settings.command;
  }
  if (!command) return;
  // execFile has no stdin input option. Use the same CLI and feed its hook payload on stdin.
  const pending = exec(command[0], [...command.slice(1), ...argv,
    ...(config ? ["--pi-projects-config", config] : [])], { timeout, windowsHide: true });
  pending.child.stdin?.on("error", () => {});
  pending.child.stdin?.end(payload);
  const { stdout } = await pending;
  return JSON.parse(stdout);
}

export default function aqt(pi) {
  try {
    // The global copy can also be discovered when AQT loads its shipped copy explicitly.
    if (installed && process.env.AQT_PI_EXPLICIT) return;
    const warned = new Set();
    const refused = new Set();
    const send = async (event, ctx) => {
      let result;
      try {
        result = await report(event);
      } catch {
        result = { exit: 1, warning: "AQT could not run the tool hook." };
      }
      const warning = result?.warning || (result?.exit ? "AQT could not complete the tool hook." : "");
      if (warning && !warned.has(event.session_id)) {
        warned.add(event.session_id);
        try {
          if (ctx.hasUI) ctx.ui.notify(warning, "warning");
          else console.error(warning);
        } catch {
          // Displaying a warning must not interfere with the tool policy.
        }
      }
      return result;
    };
    const on = (name, handler) => pi.on(name, async (event, ctx) => {
      try {
        const base = { cwd: ctx.cwd, session_id: ctx.sessionManager.getSessionId() };
        return await handler(event, (data) => send({ ...base, ...data }, ctx), base);
      } catch {
        // A throwing handler would block a tool or a person's command.
      }
    });
    const tool = (e) => ({
      tool_name: e.toolName, tool_use_id: e.toolCallId, parent_tool_call_id: e.parentToolCallId,
    });
    on("session_start", (e, send) => send({ hook_event_name: "SessionStart", source: e.reason }));
    on("session_shutdown", (e, send) => send({ hook_event_name: "SessionEnd", reason: e.reason }));
    on("tool_execution_start", async (e, send) => {
      await send({ ...tool(e), hook_event_name: "PreToolUse", tool_input: e.args });
    });
    on("tool_call", async (e, send) => {
      if (!["read", "write", "edit", "bash"].includes(e.toolName)) return;
      const result = await send({ ...tool(e), hook_event_name: "ToolPolicy", tool_input: e.input });
      if (result?.exit === 0 && result.stdout === "refuse") {
        refused.add(e.toolCallId);
        return { block: true, reason: refusal };
      }
    });
    on("tool_execution_end", async (e, send) => {
      await send({
        ...tool(e), hook_event_name: "PostToolUse", refused: refused.delete(e.toolCallId),
        tool_response: { is_error: e.isError, result: e.result }, duration_ms: e.durationMs,
      });
    });
    on("user_bash", async (e, send, base) => {
      await send({
        cwd: e.cwd || base.cwd, hook_event_name: "PreToolUse", tool_name: "bash", tool_use_id: randomUUID(),
        tool_input: { command: e.command }, tool_origin: "user",
      });
    });
  } catch {
    // AQT is optional during pi startup and reload as well.
  }
}
