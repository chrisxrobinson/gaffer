import { readJson, writeJson, type Storage } from "./storage.ts";

const day = () => new Date().toISOString().slice(0, 10);

/** What Claude has cost, and the most it may in a day. */
export class Spend {
  readonly limit: number;
  private readonly storage: Storage;
  private today = { day: "", usd: 0, earlier: 0 }; // `earlier` is the rest of this month

  constructor(storage: Storage, limit: number) {
    this.storage = storage;
    this.limit = limit;
  }

  async load() {
    if (this.today.day !== day()) {
      const now = day();
      const month = (await this.storage.list("spend")).filter((file) => file.startsWith(now.slice(0, 7)));
      const costs = await Promise.all(month.map(async (file) => ({ file, usd: (await readJson<number>(this.storage, `spend/${file}`)) ?? 0 })));
      const total = (some: typeof costs) => some.reduce((sum, { usd }) => sum + usd, 0);
      const isToday = ({ file }: { file: string }) => file === `${now}.json`;
      if (this.today.day !== now) this.today = { day: now, usd: total(costs.filter(isToday)), earlier: total(costs.filter((c) => !isToday(c))) };
    }
    return this.today.usd;
  }

  get month() {
    return this.today.earlier + this.today.usd;
  }

  add(usd: number) {
    this.today.usd += usd;
    void writeJson(this.storage, `spend/${this.today.day}.json`, this.today.usd).catch(console.error);
  }

  allows = (usd: number) => this.today.usd + usd <= this.limit;
}
