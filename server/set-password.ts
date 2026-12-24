import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { createInterface } from "node:readline/promises";
import { Writable } from "node:stream";
import { hashPassword } from "./auth.ts";

const file = resolve(import.meta.dirname, "../.env");
process.stdout.write("New password for Gaffer: ");
const silent = new Writable({ write: (_chunk, _encoding, done) => done() });
const input = createInterface({ input: process.stdin, output: silent, terminal: process.stdin.isTTY });
const password = await input.question("");
input.close();
console.log();
if (password.length < 8) {
  console.error("Use at least 8 characters.");
  process.exit(1);
}

const old = await readFile(file, "utf8").catch((error) => {
  if (error.code === "ENOENT") return "";
  throw error;
});
const kept = old.split("\n").filter((line) => !line.startsWith("GAFFER_PASSWORD_HASH="));
while (kept.at(-1) === "") kept.pop();
await writeFile(file, [...kept, `GAFFER_PASSWORD_HASH=${hashPassword(password)}`, ""].join("\n"), { mode: 0o600 });
console.log("Saved the password hash in .env. Restart Gaffer to use it.");
