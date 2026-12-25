// R148: each language keeps its own session and takes on the phone, so switching never loses or
// mixes recordings. The memory fallback here; IndexedDB runs in kit/tests/e2e.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import { openStore, clipKey, ownsClip, sessionKey } from "../../app/store.js";

const wav = (n) => new Uint8Array([n]);

test("Mandarin keeps the keys it always had, so a session begun before the switch resumes", () => {
  assert.equal(sessionKey("cmn"), "current");
  assert.equal(clipKey("cmn", "r01"), "r01");
  assert.equal(sessionKey("yor"), "current:yor");
  assert.equal(clipKey("yor", "r01"), "yor/r01");
});

test("a take belongs to exactly one language", () => {
  assert.ok(ownsClip("cmn", "r01") && !ownsClip("cmn", "yor/r01"));
  assert.ok(ownsClip("yor", "yor/r01") && !ownsClip("yor", "r01"));
  assert.ok(!ownsClip("yo", "yor/r01"), "a prefix of another code owns nothing of it");
});

test("the same card id in two languages holds two takes, and clearing one leaves the other", async () => {
  const store = await openStore(null);
  assert.equal(store.persistent, false);
  const cmn = store.slot("cmn"), yor = store.slot("yor");
  assert.deepEqual(await store.stored(["cmn", "yor"]), []);
  await cmn.save({ code: "A" }, { id: "r01", wav: wav(1) });
  assert.deepEqual(await store.stored(["cmn", "yor"]), ["cmn"]);
  await yor.save({ code: "B" }, { id: "r01", wav: wav(2) });
  assert.deepEqual(await store.stored(["cmn", "yor"]), ["cmn", "yor"]);
  assert.deepEqual([(await cmn.loadSession()).code, (await yor.loadSession()).code], ["A", "B"]);
  assert.deepEqual([await cmn.getClip("r01"), await yor.getClip("r01")], [wav(1), wav(2)]);

  await yor.clear();
  assert.equal(await yor.loadSession(), null);
  assert.equal(await yor.getClip("r01"), null);
  assert.equal((await cmn.loadSession()).code, "A");
  assert.deepEqual(await cmn.getClip("r01"), wav(1));
  await cmn.clear();
  assert.deepEqual(await store.stored(["cmn", "yor"]), []);
});

test("a stored session is a copy: later edits don't leak in without a save", async () => {
  const slot = (await openStore(null)).slot("cmn");
  const session = { step: "consent" };
  await slot.save(session);
  session.step = "cards";
  assert.equal((await slot.loadSession()).step, "consent");
});
