import { join, resolve } from "node:path";
import { serve } from "@hono/node-server";
import { claude, prices } from "./agent.ts";
import { createApp } from "./app.ts";
import { Auth } from "./auth.ts";
import { BlobStorage } from "./blob.ts";
import { pythonEngine } from "./engine.ts";
import { Gaffer } from "./gaffer.ts";
import { claudeReporter, FINDER, READER } from "./reporter.ts";
import { Spend } from "./spend.ts";
import { LocalStorage } from "./storage.ts";

const root = resolve(import.meta.dirname, "..");
const { ANTHROPIC_API_KEY, AZURE_CLIENT_ID, GAFFER_DAILY_USD, GAFFER_DATA_DIR, GAFFER_MODEL, GAFFER_PASSWORD_HASH, GAFFER_PYTHON, GAFFER_STORAGE_URL, HOST, PORT } = process.env;
const port = Number(PORT || 8090);
const limit = Number(GAFFER_DAILY_USD || 2);

try {
  const auth = new Auth(GAFFER_PASSWORD_HASH ?? "");
  if (!ANTHROPIC_API_KEY) throw new Error("ANTHROPIC_API_KEY is missing. Put it in .env.");
  if (!(limit > 0)) throw new Error("GAFFER_DAILY_USD must be a number above 0.");
  const storage = GAFFER_STORAGE_URL ? BlobStorage.at(GAFFER_STORAGE_URL, AZURE_CLIENT_ID ?? "") : new LocalStorage(resolve(root, GAFFER_DATA_DIR || "var/data"));
  const reporter = claudeReporter(ANTHROPIC_API_KEY, { id: FINDER, prices: await prices(FINDER) }, { id: READER, prices: await prices(READER) });
  const gaffer = new Gaffer(storage, pythonEngine(GAFFER_PYTHON), await claude(ANTHROPIC_API_KEY, GAFFER_MODEL || "claude-sonnet-5-6"), reporter, new Spend(storage, limit));
  serve({ fetch: createApp(gaffer, auth, join(root, "web/dist")).fetch, hostname: HOST || "127.0.0.1", port }, () => console.log(`Open http://localhost:${port}`));
} catch (error) {
  console.error((error as Error).message);
  process.exit(1);
}

// The default for these signals skips the exit handlers, which stop any solve that is running.
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => process.exit(0));
