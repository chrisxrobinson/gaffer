// The only file that knows about Pi. It changes often, so the version is pinned.
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  createAgentSession, createExtensionRuntime, defineTool, ModelRuntime, parseSessionEntries, SessionManager, SettingsManager,
  type ResourceLoader, type ToolDefinition,
} from "@earendil-works/pi-coding-agent";
import type { Static, TSchema } from "typebox";

/** Longest single reply. It also bounds how far one reply can go over the day's limit. */
const MAX_REPLY = 8_000;
const MAX_REPLIES = 12;
// An unused folder, so no Pi settings or logins on this machine leak in.
const NONE = join(tmpdir(), "gaffer-no-pi");

export type Tool = ToolDefinition<any, any>;

/** `done` ends the run once this call has been answered. */
export function tool<T extends TSchema>(name: string, description: string, parameters: T, run: (input: Static<T>) => Promise<{ text: string; done?: boolean }>): Tool {
  return defineTool({
    name, label: name, description, parameters, executionMode: "sequential",
    execute: async (_id, input) => {
      const { text, done } = await run(input);
      return { content: [{ type: "text", text }], details: undefined, terminate: done };
    },
  });
}

export type Ask = {
  system: string; prompt: string; tools: Tool[];
  /** What the last run returned, to carry on the same conversation. */
  history?: string;
  signal: AbortSignal;
  /** Whether a reply that costs up to this much is still allowed today. */
  affordable: (usd: number) => boolean;
  spent: (usd: number) => void;
  said: (text: string) => void;
};
/** Runs until Claude has nothing more to do, and returns the conversation so far. */
export type Agent = (ask: Ask) => Promise<string>;

const catalogue = () => ModelRuntime.create({ authPath: join(NONE, "auth.json"), modelsPath: null, modelsStorePath: join(NONE, "models.json"), refreshOnCreate: false });

/** Dollars per million tokens. */
export async function prices(modelId: string) {
  const found = (await catalogue()).getModel("anthropic", modelId);
  if (!found) throw new Error(`There is no model called ${modelId}.`);
  return found.cost;
}

export async function claude(key: string, modelId: string): Promise<Agent> {
  const runtime = await catalogue();
  await runtime.setRuntimeApiKey("anthropic", key);
  const found = runtime.getModel("anthropic", modelId);
  if (!found) throw new Error(`There is no model called ${modelId}. Check GAFFER_MODEL.`);
  const model = { ...found, maxTokens: Math.min(found.maxTokens, MAX_REPLY) };

  return async (ask) => {
    const saved = SessionManager.inMemory(tmpdir(), undefined, ask.history ? parseSessionEntries(ask.history) : undefined);
    let replies = 0;
    let context = (ask.system.length + ask.prompt.length + (ask.history?.length ?? 0)) / 3;
    let limit: string | undefined;
    let problem: string | undefined; // with the latest reply, which Pi may have retried
    // Checked before each reply, so the limit isn't found out about afterwards.
    const outOfRoom = () => {
      if (replies >= MAX_REPLIES) return "Claude did not finish.";
      return ask.affordable((context * model.cost.cacheWrite + model.maxTokens * model.cost.output) / 1e6) ? undefined : "Today's spending limit has been reached. Try again tomorrow, or raise GAFFER_DAILY_USD.";
    };
    if ((limit = outOfRoom())) throw new Error(limit);

    const { session } = await createAgentSession({
      cwd: tmpdir(), agentDir: NONE, model, thinkingLevel: "medium", modelRuntime: runtime, resourceLoader: only(ask.system), noTools: "builtin",
      customTools: ask.tools.map((t) => ({
        ...t,
        execute: async (...args: Parameters<typeof t.execute>) => {
          const result = await t.execute(...args);
          if (!result.terminate) limit ??= outOfRoom();
          return limit ? { ...result, terminate: true } : result;
        },
      })),
      sessionManager: saved,
      settingsManager: SettingsManager.inMemory({ compaction: { enabled: false }, retry: { enabled: true, maxRetries: 3 } }),
    });
    session.subscribe((event) => {
      if (event.type === "message_start" && event.message.role === "assistant" && replies) ask.said("\n\n");
      if (event.type === "message_update" && event.assistantMessageEvent.type === "text_delta") ask.said(event.assistantMessageEvent.delta);
      // A malformed call never reaches the tool, so the limits are checked here too.
      if (event.type === "tool_execution_end" && event.isError && (limit ??= outOfRoom())) void session.abort();
      if (event.type !== "message_end" || event.message.role !== "assistant") return;
      const { usage, stopReason, errorMessage } = event.message;
      replies++;
      context = usage.input + usage.cacheRead + usage.cacheWrite + usage.output;
      ask.spent(usage.cost.total);
      problem = stopReason === "error" ? errorMessage || "Claude did not answer." : stopReason === "length" ? "Claude's reply was too long and was cut off." : undefined;
    });
    const abort = () => void session.abort();
    ask.signal.addEventListener("abort", abort, { once: true });
    try {
      ask.signal.throwIfAborted();
      await session.prompt(ask.prompt);
      ask.signal.throwIfAborted();
      if (limit ?? problem) throw new Error(limit ?? problem);
      return [saved.getHeader(), ...saved.getEntries()].map((entry) => JSON.stringify(entry)).join("\n") + "\n";
    } finally {
      ask.signal.removeEventListener("abort", abort);
      session.dispose();
    }
  };
}

const only = (system: string): ResourceLoader => ({
  getExtensions: () => ({ extensions: [], errors: [], runtime: createExtensionRuntime() }),
  getSkills: () => ({ skills: [], diagnostics: [] }),
  getPrompts: () => ({ prompts: [], diagnostics: [] }),
  getThemes: () => ({ themes: [], diagnostics: [] }),
  getAgentsFiles: () => ({ agentsFiles: [] }),
  getSystemPrompt: () => system,
  getSystemPromptSource: () => undefined,
  getAppendSystemPrompt: () => [],
  getAppendSystemPromptSources: () => [],
  extendResources: () => {},
  reload: async () => {},
});
