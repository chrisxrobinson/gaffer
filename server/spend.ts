import { readJson, writeJson, type Storage } from "./storage.ts";

const day = () => new Date().toISOString().slice(0, 10);

/** What Claude has cost today, and the most it may. */
export class Spend {
  readonly limit: number;
  private readonly storage: Storage;
  private today = { day: "", usd: 0 };

  constructor(storage: Storage, limit: number) {
    this.storage = storage;
    this.limit = limit;
  }

  async load() {
    if (this.today.day !== day()) {
      const usd = (await readJson<number>(this.storage, `spend/${day()}.json`)) ?? 0;
      if (this.today.day !== day()) this.today = { day: day(), usd };
    }
    return this.today.usd;
  }

  add(usd: number) {
    this.today.usd += usd;
    void writeJson(this.storage, `spend/${this.today.day}.json`, this.today.usd).catch(console.error);
  }

  allows = (usd: number) => this.today.usd + usd <= this.limit;
}
