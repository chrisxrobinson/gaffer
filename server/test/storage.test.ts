// Both kinds of storage keep the same promises. The Azure one needs an emulator: make test-storage
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { ContainerClient, StorageSharedKeyCredential } from "@azure/storage-blob";
import { BlobStorage } from "../blob.ts";
import { LocalStorage, type Storage } from "../storage.ts";

const { GAFFER_TEST_BLOB } = process.env;
// The emulator's published account, the same for everyone.
const EMULATOR = new StorageSharedKeyCredential("devstoreaccount1", "Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==");

async function check(storage: Storage) {
  assert.equal(await storage.read("sessions/a/session.json"), undefined);
  assert.deepEqual(await storage.list("sessions"), []);
  await storage.remove("sessions/a");

  await storage.write("sessions/b/session.json", "Ødegaard");
  await storage.write("sessions/a/session.json", "one");
  await storage.write("sessions/a/pi.jsonl", "two");
  await storage.write("sessions/ab/session.json", "three");
  await storage.write("spend/2026-12-24.json", "0.5");
  await storage.write("sessions/a/session.json", "again");
  assert.equal(await storage.read("sessions/a/session.json"), "again");
  assert.equal(await storage.read("sessions/b/session.json"), "Ødegaard");
  assert.deepEqual(await storage.list("sessions"), ["a", "ab", "b"]);
  assert.deepEqual(await storage.list("sessions/a"), ["pi.jsonl", "session.json"]);

  await storage.remove("sessions/a");
  await storage.remove("spend/2026-12-24.json");
  assert.deepEqual([await storage.list("sessions"), await storage.list("spend")], [["ab", "b"], []]);
}

test("storage in a folder", async () => {
  const root = await mkdtemp(join(tmpdir(), "gaffer-test-"));
  await check(new LocalStorage(root)).finally(() => rm(root, { recursive: true }));
});

test("storage in Azure", { skip: !GAFFER_TEST_BLOB }, async () => {
  const container = new ContainerClient(`${GAFFER_TEST_BLOB}/devstoreaccount1/${randomUUID()}`, EMULATOR);
  await container.create();
  await check(new BlobStorage(container)).finally(() => container.delete());
});
