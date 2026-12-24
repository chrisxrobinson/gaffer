import { createHmac, randomBytes, scryptSync, timingSafeEqual } from "node:crypto";

const DAYS = 30;
const WINDOW_MS = 15 * 60_000;
const MAX_FAILURES = 10;

export function hashPassword(password: string) {
  const salt = randomBytes(16);
  return `scrypt:${salt.toString("hex")}:${scryptSync(password, salt, 32).toString("hex")}`;
}

/** One password. The hash also signs sessions, so changing the password signs everyone out. */
export class Auth {
  private failures: number[] = [];
  private readonly hash: string;

  constructor(hash: string) {
    if (!/^scrypt:[0-9a-f]{32}:[0-9a-f]{64}$/.test(hash)) {
      throw new Error("GAFFER_PASSWORD_HASH is missing or malformed. Run: make password");
    }
    this.hash = hash;
  }

  login(password: string): "ok" | "wrong" | "wait" {
    const now = Date.now();
    this.failures = this.failures.filter((t) => now - t < WINDOW_MS);
    if (this.failures.length >= MAX_FAILURES) return "wait";
    const [, salt, key] = this.hash.split(":");
    if (timingSafeEqual(scryptSync(password, Buffer.from(salt!, "hex"), 32), Buffer.from(key!, "hex"))) return "ok";
    this.failures.push(now);
    return "wrong";
  }

  private sign = (text: string) => createHmac("sha256", this.hash).update(text).digest("base64url");

  readonly maxAge = DAYS * 86400;

  issue() {
    const expires = String(Date.now() + this.maxAge * 1000);
    return `${expires}.${this.sign(expires)}`;
  }

  valid(token: string | undefined) {
    const [expires, signature] = (token ?? "").split(".");
    if (!expires || !signature || !(Number(expires) > Date.now())) return false;
    const a = Buffer.from(signature);
    const b = Buffer.from(this.sign(expires));
    return a.length === b.length && timingSafeEqual(a, b);
  }
}
