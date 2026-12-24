import { ManagedIdentityCredential } from "@azure/identity";
import { ContainerClient } from "@azure/storage-blob";
import type { Storage } from "./storage.ts";

const missing = (error: unknown) => (error as { statusCode?: number }).statusCode === 404;

/** The same storage in an Azure Blob container. */
export class BlobStorage implements Storage {
  private readonly container: ContainerClient;

  constructor(container: ContainerClient) {
    this.container = container;
  }

  /** Signs in as the app itself, so there is no storage key to keep. */
  static at(url: string, clientId: string) {
    return new BlobStorage(new ContainerClient(url, new ManagedIdentityCredential({ clientId })));
  }

  async read(key: string) {
    try {
      return (await this.container.getBlobClient(key).downloadToBuffer()).toString("utf8");
    } catch (error) {
      if (missing(error)) return undefined;
      throw error;
    }
  }

  async write(key: string, text: string) {
    await this.container.getBlockBlobClient(key).upload(text, Buffer.byteLength(text));
  }

  async list(prefix: string) {
    const names: string[] = [];
    for await (const { name } of this.container.listBlobsByHierarchy("/", { prefix: `${prefix}/` })) {
      names.push(name.slice(prefix.length + 1).replace(/\/$/, ""));
    }
    return names.sort();
  }

  async remove(key: string) {
    const keys = [key];
    for await (const { name } of this.container.listBlobsFlat({ prefix: `${key}/` })) keys.push(name);
    await Promise.all(keys.map((k) => this.container.getBlobClient(k).deleteIfExists()));
  }
}
