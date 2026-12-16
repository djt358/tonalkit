import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { COPY_KEYS, lookup, makeT, optionKey, loadCopy } from "../../app/copy.js";
import { SPEAKER_OPTIONS } from "../../app/session.js";

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

// Every dotted key of a copy object, flat or nested.
function keysOf(obj, prefix = "") {
  return Object.entries(obj).flatMap(([k, v]) =>
    v && typeof v === "object" ? keysOf(v, `${prefix}${k}.`) : [`${prefix}${k}`],
  );
}

test("the stand-in copy has exactly the shared keys, all strings", () => {
  const standin = JSON.parse(read("../../app/standin/copy.json"));
  assert.deepEqual(keysOf(standin).sort(), [...COPY_KEYS].sort());
  for (const v of Object.values(standin)) assert.equal(typeof v, "string");
});

test("kit/copy.json (P1), when present, has exactly the shared keys", { skip: !existsSync(new URL("../../copy.json", import.meta.url)) && "kit/copy.json not merged yet" }, () => {
  const real = JSON.parse(read("../../copy.json"));
  assert.deepEqual(keysOf(real).sort(), [...COPY_KEYS].sort());
});

test("kit/CONSENT.md (P2), when present, starts with the version marker", { skip: !existsSync(new URL("../../CONSENT.md", import.meta.url)) && "kit/CONSENT.md not merged yet" }, () => {
  assert.match(read("../../CONSENT.md").split("\n")[0], /^<!-- consent: v\d+(?:\.\d+)* -->$/);
});

test("every background answer has a copy key", () => {
  for (const [question, values] of Object.entries(SPEAKER_OPTIONS)) {
    assert.ok(COPY_KEYS.includes(`background.${question}.label`));
    for (const v of values) assert.ok(COPY_KEYS.includes(optionKey(question, v)), optionKey(question, v));
  }
  assert.equal(optionKey("reading", "hanzi+pinyin"), "background.reading.hanzi_pinyin");
});

test("lookup reads flat and nested copy; t() fills placeholders and falls back per key", () => {
  assert.equal(lookup({ "card.next": "Next" }, "card.next"), "Next");
  assert.equal(lookup({ card: { next: "Next" } }, "card.next"), "Next");
  assert.equal(lookup({ card: {} }, "card.next"), undefined);
  const t = makeT({ "card.progress": "{n} of {total}" }, { "card.next": "Weiter" });
  assert.equal(t("card.progress", { n: 3, total: 70 }), "3 of 70");
  assert.equal(t("card.next"), "Weiter");
  assert.equal(t("card.unknown"), "card.unknown");
  assert.equal(t("card.progress"), "{n} of {total}");
});

test("loadCopy prefers the deployed files and says when it fell back to stand-ins", async () => {
  const files = {
    "../copy.json": JSON.stringify({ "welcome.title": "Real title" }),
    "standin/copy.json": read("../../app/standin/copy.json"),
    "standin/CONSENT.md": read("../../app/standin/CONSENT.md"),
  };
  const fetcher = (withConsent) => async (url) => {
    const body = url === "../CONSENT.md" && withConsent ? "<!-- consent: v1 -->\n# Real" : files[url];
    return body === undefined ? { ok: false, status: 404 } : { ok: true, json: async () => JSON.parse(body), text: async () => body };
  };
  const real = await loadCopy(fetcher(true));
  assert.equal(real.t("welcome.title"), "Real title");
  assert.equal(real.t("welcome.start"), "Start", "missing key falls back to the stand-in");
  assert.equal(real.consentVersion, "v1");
  assert.equal(real.consentProblem, null);
  assert.equal(real.consentHtml, "<h2>Real</h2>");
  const standin = await loadCopy(fetcher(false));
  assert.match(standin.consentProblem, /not deployed/);
  assert.equal(standin.consentVersion, "standin");
});

test("a deployed CONSENT.md without its version marker (or marked standin) is refused like the stand-in", async () => {
  const serve = (consent) => async (url) => {
    const body = { "../CONSENT.md": consent, "standin/copy.json": "{}" }[url];
    return body === undefined ? { ok: false, status: 404 } : { ok: true, json: async () => JSON.parse(body), text: async () => body };
  };
  const unmarked = await loadCopy(serve("# Consent\n\nText."));
  assert.match(unmarked.consentProblem, /marker/);
  assert.equal(unmarked.consentVersion, "unmarked", "dev mode can still run; the bundle says so");
  const standin = await loadCopy(serve("<!-- consent: standin -->\n# Consent"));
  assert.match(standin.consentProblem, /stand-in/);
});

test("the copy keys added for R74, R77, R84, R90 and the reviews are present", () => {
  for (const key of [
    "background.script.label", "background.script.simplified", "background.script.traditional",
    "consent.declined", "card.finish_early", "card.finish_early_confirm", "share.again",
    "done.delete", "done.delete_confirm", "done.delete_confirm_unsent", "done.deleted", "error.in_app_browser",
  ]) assert.ok(COPY_KEYS.includes(key), key);
  assert.ok(!COPY_KEYS.includes("background.script.prefer_not"));
});

// --- R141: a copy and a consent per language ---------------------------------------------------

import { copyKeys } from "../../app/copy.js";
import { speakerQuestions } from "../../app/lects.js";

test("R141: copyKeys(cmn) is exactly the shared keys; Yoruba swaps the Mandarin questions for its own", () => {
  assert.deepEqual([...copyKeys("cmn")].sort(), [...COPY_KEYS].sort());
  const yor = copyKeys("yor");
  for (const key of yor) assert.ok(!/\.(script|reading)\.|grew_up_hearing\.(mainland|taiwan)/.test(key), key);
  for (const [question, values] of Object.entries(speakerQuestions("yor"))) {
    assert.ok(yor.includes(`background.${question}.label`));
    for (const v of values) assert.ok(yor.includes(optionKey(question, v)), optionKey(question, v));
  }
  const shared = COPY_KEYS.filter((k) => !k.startsWith("background.") || /^background\.(title|intro|next)$/.test(k));
  for (const key of shared) assert.ok(yor.includes(key), `${key}: every screen's words are needed in Yoruba too`);
});

test("R141: kit/copy.yor.json has exactly the Yoruba keys", () => {
  const real = JSON.parse(read("../../copy.yor.json"));
  assert.deepEqual(keysOf(real).sort(), [...copyKeys("yor")].sort());
});

test("R141: kit/CONSENT.yor.md starts with the version marker", () => {
  assert.match(read("../../CONSENT.yor.md").split("\n")[0], /^<!-- consent: v\d+(?:\.\d+)* -->$/);
});

test("R141: loadCopy(yor) reads the Yoruba files and names them when one is missing", async () => {
  const files = {
    "../copy.json": JSON.stringify({ "welcome.title": "Mandarin title" }),
    "../copy.yor.json": JSON.stringify({ "welcome.title": "Yoruba title" }),
    "../CONSENT.md": "<!-- consent: v2.0.0 -->\n# Mandarin",
    "../CONSENT.yor.md": "<!-- consent: v2.0.0 -->\n# Yoruba",
    "standin/copy.json": read("../../app/standin/copy.json"),
    "standin/CONSENT.md": read("../../app/standin/CONSENT.md"),
  };
  const serve = (omit = []) => async (url) => {
    const body = omit.includes(url) ? undefined : files[url];
    return body === undefined ? { ok: false, status: 404 } : { ok: true, json: async () => JSON.parse(body), text: async () => body };
  };
  const yor = await loadCopy(serve(), "yor");
  assert.equal(yor.t("welcome.title"), "Yoruba title");
  assert.equal(yor.consentHtml, "<h2>Yoruba</h2>");
  assert.equal(yor.consentProblem, null);
  assert.equal(yor.copyIsStandin, false);
  const cmn = await loadCopy(serve());
  assert.equal(cmn.t("welcome.title"), "Mandarin title", "the default is Mandarin");
  const noConsent = await loadCopy(serve(["../CONSENT.yor.md"]), "yor");
  assert.match(noConsent.consentProblem, /CONSENT\.yor\.md is not deployed/);
  assert.notEqual(noConsent.consentHtml, "<h2>Mandarin</h2>", "never another language's consent");
  const noCopy = await loadCopy(serve(["../copy.yor.json"]), "yor");
  assert.equal(noCopy.copyIsStandin, true);
  assert.notEqual(noCopy.t("welcome.title"), "Mandarin title", "never another language's words");
});
