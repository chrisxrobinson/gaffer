import { randomUUID } from "node:crypto";
import { mkdir, readdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import { dirname, join, resolve, sep } from "node:path";

/** Everything Gaffer remembers. Writes replace the whole object at once. */
export interface Storage {
  read(key: string): Promise<string | undefined>;
  write(key: string, text: string): Promise<void>;
  /** Names of the files and folders directly under a prefix, sorted. */
  list(prefix: string): Promise<string[]>;
  /** Deletes a file, or a folder and everything in it. */
  remove(key: string): Promise<void>;
}

export async function readJson<T>(storage: Storage, key: string) {
  const text = await storage.read(key);
  return text === undefined ? undefined : (JSON.parse(text) as T);
}

export const writeJson = (storage: Storage, key: string, value: unknown) => storage.write(key, JSON.stringify(value));

async function unlessMissing<T>(work: Promise<T>, otherwise: T) {
  try {
    return await work;
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return otherwise;
    throw error;
  }
}

export class LocalStorage implements Storage {
  readonly root: string;

  constructor(root: string) {
    this.root = resolve(root);
  }

  private path(key: string) {
    const path = resolve(this.root, key);
    if (!path.startsWith(this.root + sep)) throw new Error(`Bad storage key: ${key}`);
    return path;
  }

  read(key: string) {
    return unlessMissing<string | undefined>(readFile(this.path(key), "utf8"), undefined);
  }

  async write(key: string, text: string) {
    const path = this.path(key);
    const temp = join(dirname(path), `.${randomUUID()}`);
    await mkdir(dirname(path), { recursive: true });
    try {
      await writeFile(temp, text);
      await rename(temp, path);
    } catch (error) {
      await rm(temp, { force: true });
      throw error;
    }
  }

  async list(prefix: string) {
    return (await unlessMissing(readdir(this.path(prefix)), [])).filter((name) => !name.startsWith(".")).sort();
  }

  remove(key: string) {
    return rm(this.path(key), { recursive: true, force: true });
  }
}
