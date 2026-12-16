// R131: the server's safety net. A bundle is stored only when it is, in every detail the kit
// controls, what the kit makes: so an upload is a volunteer's good-faith session, not a file.
import { describe, expect, test } from "bun:test";
import { checkBundle, readWav, readZip } from "../src/upload/bundle";
import { bundle, CODE, DECK, DECKS, NAME, session, wav, YOR_DECK, zip } from "./support/bundle";

const ok = (b: Uint8Array, name = NAME) => checkBundle(b, name, DECKS);
const refused = (b: Uint8Array, why: RegExp, status: 400 | 403 = 400, name = NAME) => {
  const r = checkBundle(b, name, DECKS);
  expect(r.ok).toBe(false);
  if (!r.ok) {
    expect(r.status).toBe(status);
    expect(r.reason).toMatch(why);
  }
};
const two = [
  { card: "r01", seconds: 0.5, amp: 0.3 },
  { card: "g01-c", seconds: 1.2, amp: 0.8 },
];

describe("a kit bundle is accepted", () => {
  test("one clip: quarantined by deck and code, with its consent version", () => {
    expect(ok(bundle())).toEqual({ ok: true, key: `quarantine/${DECK.id}/${CODE}.zip`, consent: "v2.0.0" });
  });

  test("several clips, the rest skipped", () => {
    expect(ok(bundle(session({}, two), two)).ok).toBe(true);
  });

  test("every card of the deck", () => {
    const all = DECK.cards.map((card) => ({ card, seconds: 0.4, amp: 0.2 }));
    expect(ok(bundle(session({}, all), all)).ok).toBe(true);
  });
});

describe("the zip", () => {
  test("readZip lists stored entries in order", () => {
    expect(readZip(bundle(session({}, two), two))?.map((e) => e.name)).toEqual([
      "session.json",
      "clips/r01.wav",
      "clips/g01-c.wav",
    ]);
  });

  test("not a zip", () => {
    refused(new TextEncoder().encode("PK but just text, nothing more to see here"), /not a kit bundle/);
    refused(new Uint8Array(0), /not a kit bundle/);
  });

  test("a compressed entry", () => {
    const b = zip([{ name: "session.json", data: new TextEncoder().encode(JSON.stringify(session())), method: 8 }]);
    refused(b, /not a kit bundle/);
  });

  test("sizes that run past the end", () => {
    const b = bundle();
    new DataView(b.buffer).setUint32(18, 1e9, true);
    new DataView(b.buffer).setUint32(22, 1e9, true);
    refused(b, /not a kit bundle/);
  });

  test("bytes after the end record", () => {
    const b = bundle();
    const longer = new Uint8Array(b.length + 4);
    longer.set(b);
    refused(longer, /not a kit bundle/);
  });

  test("session.json first", () => {
    refused(zip([{ name: "clips/r01.wav", data: wav() }]), /not a kit bundle/);
  });

  test("an extra file", () => {
    refused(bundle(session(), undefined, [{ name: "notes.txt", data: new Uint8Array([1]) }]), /unexpected file/);
    refused(bundle(session(), undefined, [{ name: "clips/r02.wav", data: wav() }]), /unexpected file/);
    refused(bundle(session(), undefined, [{ name: "../r01.wav", data: wav() }]), /unexpected file/);
  });

  test("a duplicate entry", () => {
    refused(bundle(session(), undefined, [{ name: "clips/r01.wav", data: wav() }]), /unexpected file|twice/);
  });

  test("a listed clip that is missing", () => {
    refused(bundle(session({}, two), [two[0] as (typeof two)[0]]), /missing/);
  });
});

describe("session.json", () => {
  test("not JSON, not an object, the wrong schema", () => {
    refused(zip([{ name: "session.json", data: new TextEncoder().encode("{nope") }]), /not JSON/);
    refused(bundle([1, 2] as unknown), /not an object/);
    refused(bundle(session({ schema: "tonekit.session.v2" })), /schema/);
  });

  test("the name must match the session inside", () => {
    refused(bundle(session({ session: "XYZ234" })), /match/);
    refused(bundle(), /match/, 400, `tonekit-${DECK.id}-XYZ234.zip`);
  });

  test("an unknown deck, or the stand-in", () => {
    refused(
      bundle(session({ deck: { id: "s06-v1", sha256: DECK.sha256 } })),
      /deck/,
      400,
      `tonekit-s06-v1-${CODE}.zip`,
    );
    refused(
      bundle(session({ deck: { id: "standin", sha256: DECK.sha256 } })),
      /deck/,
      400,
      `tonekit-standin-${CODE}.zip`,
    );
  });

  test("the deck's bytes must be the deck we published", () => {
    refused(bundle(session({ deck: { id: DECK.id, sha256: "b".repeat(64) } })), /deck/);
  });

  test("consent older than v2 is refused as forbidden", () => {
    refused(bundle(session({ consent: { version: "v1.0.1", agreed_at: "2026-12-14T00:00:01Z" } })), /consent/, 403);
    refused(bundle(session({ consent: undefined })), /consent/, 403);
  });

  test("no clips at all", () => {
    refused(bundle(session({}, []), []), /no clips/);
  });

  test("a clip for a card the deck doesn't have", () => {
    const bad = [{ card: "zz99", seconds: 0.5, amp: 0.3 }];
    refused(bundle(session({}, bad), bad), /card/);
  });

  test("a clip whose file isn't clips/<card>.wav", () => {
    const s = session();
    (s.clips[0] as { file: string }).file = "clips/other.wav";
    refused(bundle(s), /file/);
  });

  test("the same card twice", () => {
    const s = session();
    s.clips.push({ ...(s.clips[0] as (typeof s.clips)[0]) });
    refused(bundle(s), /twice/);
  });

  test("a card both kept and skipped, or a skipped card the deck doesn't have", () => {
    refused(bundle(session({ skipped: ["r01", "r02", "r03", "g01-c"] })), /skipped/);
    refused(bundle(session({ skipped: ["nope"] })), /skipped/);
    refused(bundle(session({ skipped: "r02" })), /skipped/);
  });

  test("takes, duration and peak of the wrong kind", () => {
    for (const [field, value] of [
      ["takes", 0],
      ["takes", 1.5],
      ["duration_s", 0],
      ["duration_s", "1"],
      ["peak", -0.1],
      ["peak", 1.5],
    ] as const) {
      const s = session();
      (s.clips[0] as Record<string, unknown>)[field] = value;
      refused(bundle(s), /clip/);
    }
  });

  test("fields the kit never writes, at the top or in a clip", () => {
    refused(bundle(session({ email: "a@b.c" })), /unexpected field/);
    const s = session();
    (s.clips[0] as Record<string, unknown>).name = "Ada";
    refused(bundle(s), /unexpected field/);
  });

  test("speaker answers are only the fixed options, and speaker and device carry nothing else", () => {
    const sp = { background: "native", grew_up_hearing: "mainland", reading: "hanzi", script: "simplified" };
    refused(bundle(session({ speaker: { ...sp, name: "Ada" } })), /speaker/);
    refused(bundle(session({ speaker: { ...sp, background: "fluent" } })), /speaker/);
    refused(bundle(session({ speaker: { ...sp, script: undefined } })), /speaker/);
    refused(bundle(session({ speaker: "native" })), /speaker/);
    refused(
      bundle(session({ device: { user_agent: "x", input_sample_rate: 1, constraints: {}, id: "abc" } })),
      /device/,
    );
    refused(bundle(session({ device: null })), /device/);
  });
});

describe("R141: the answers must be the options of the deck's language", () => {
  const yorName = `tonekit-${YOR_DECK.id}-${CODE}.zip`;
  const yorSession = (speaker: Record<string, unknown>) =>
    session({ deck: { id: YOR_DECK.id, sha256: YOR_DECK.sha256 }, speaker, skipped: ["m01-a"] });
  const yorSpeaker = { background: "native", grew_up_hearing: "nigeria", reading: "tone_marks", script: "latin" };

  test("a Yoruba session with Yoruba answers is accepted", () => {
    for (const grew of ["nigeria", "benin_togo", "other", "prefer_not"]) {
      const r = checkBundle(bundle(yorSession({ ...yorSpeaker, grew_up_hearing: grew })), yorName, DECKS);
      expect(r).toEqual({ ok: true, key: `quarantine/${YOR_DECK.id}/${CODE}.zip`, consent: "v2.0.0" });
    }
  });

  test("Mandarin answers on a Yoruba deck, and Yoruba answers on a Mandarin deck, are refused", () => {
    const check = (s: unknown, name: string) => checkBundle(bundle(s), name, DECKS);
    expect(check(yorSession({ ...yorSpeaker, grew_up_hearing: "taiwan" }), yorName)).toMatchObject({
      ok: false,
      reason: "speaker: bad grew_up_hearing",
    });
    expect(check(yorSession({ ...yorSpeaker, script: "simplified" }), yorName)).toMatchObject({
      ok: false,
      reason: "speaker: bad script",
    });
    expect(check(yorSession({ ...yorSpeaker, reading: "hanzi" }), yorName)).toMatchObject({
      ok: false,
      reason: "speaker: bad reading",
    });
    const sp = { background: "native", grew_up_hearing: "nigeria", reading: "hanzi", script: "simplified" };
    expect(check(session({ speaker: sp }), NAME)).toMatchObject({ ok: false, reason: "speaker: bad grew_up_hearing" });
    expect(check(session({ speaker: { ...sp, grew_up_hearing: "mainland", script: "latin" } }), NAME)).toMatchObject({
      ok: false,
      reason: "speaker: bad script",
    });
  });

  test("a deck of a language the server has no options for is refused", () => {
    const odd = { ...YOR_DECK, id: "zzz-v1", lect: "zzz" };
    const s = session({ deck: { id: odd.id, sha256: odd.sha256 }, speaker: yorSpeaker, skipped: ["m01-a"] });
    expect(checkBundle(bundle(s), `tonekit-${odd.id}-${CODE}.zip`, { [odd.id]: odd })).toMatchObject({ ok: false });
  });
});

describe("the audio", () => {
  test("readWav reads the kit's header and the peak", () => {
    const w = readWav(wav(0.5, 0.3));
    expect(w?.rate).toBe(16000);
    expect(w?.duration_s).toBeCloseTo(0.5, 3);
    expect(w?.peak).toBeCloseTo(0.3, 2);
  });

  const withClip = (data: Uint8Array, declared = { seconds: 0.5, amp: 0.3 }) =>
    zip([
      {
        name: "session.json",
        data: new TextEncoder().encode(JSON.stringify(session({}, [{ card: "r01", ...declared }]))),
      },
      { name: "clips/r01.wav", data },
    ]);

  test("not a WAV, or not 16 kHz mono 16-bit PCM", () => {
    refused(withClip(new Uint8Array(100)), /audio/);
    refused(withClip(wav(0.5, 0.3, { rate: 44100 })), /audio/);
    refused(withClip(wav(0.5, 0.3, { channels: 2 })), /audio/);
    refused(withClip(wav(0.5, 0.3, { bits: 8 })), /audio/);
  });

  test("a header whose data length doesn't match the file", () => {
    const w = wav();
    new DataView(w.buffer).setUint32(40, 999, true);
    refused(withClip(w), /audio/);
  });

  test("silence: nothing louder than -60 dBFS", () => {
    refused(withClip(wav(0.5, 0.0005), { seconds: 0.5, amp: 0.0005 }), /silent/);
    refused(withClip(wav(0.5, 0), { seconds: 0.5, amp: 0 }), /silent/);
  });

  test("too short or longer than the kit ever keeps", () => {
    refused(withClip(wav(0.02, 0.3), { seconds: 0.02, amp: 0.3 }), /length/);
    refused(withClip(wav(31, 0.3), { seconds: 31, amp: 0.3 }), /length/);
  });

  test("audio that doesn't match what session.json says about it", () => {
    refused(withClip(wav(0.5, 0.3), { seconds: 0.9, amp: 0.3 }), /match/);
    refused(withClip(wav(0.5, 0.3), { seconds: 0.5, amp: 0.6 }), /match/);
  });
});

describe("what the kit itself makes passes (kit/app/export.js and take.js, the real deck)", async () => {
  const { buildBundle, bundleName } = await import("../../kit/app/export.js");
  const { processTake } = await import("../../kit/app/take.js");
  const { KNOWN_DECKS } = await import("../src/upload/known-decks");
  const deck = KNOWN_DECKS["s05-v1"] as (typeof KNOWN_DECKS)[string];
  const rate = 48000;
  const take = (seconds: number) => {
    const x = new Float32Array(Math.round(rate * (seconds + 0.6)));
    for (let i = Math.round(rate * 0.3); i < x.length - rate * 0.3; i++)
      x[i] = 0.4 * Math.sin((2 * Math.PI * 200 * i) / rate);
    return processTake(x, rate);
  };
  const kept = [deck.cards[0], deck.cards[3]] as string[];
  const clips = new Map(kept.map((id, n) => [id, take(0.6 + n * 0.4)]));
  const s = {
    code: "K2M9PQ",
    deck: { id: deck.id, sha256: deck.sha256 },
    order: deck.cards,
    cards: Object.fromEntries(
      deck.cards.map((id) => {
        const c = clips.get(id);
        return [id, c ? { takes: 2, kept: true, duration_s: c.duration_s, peak: c.peak } : { skipped: true }];
      }),
    ),
    started_at: "2026-12-14T00:00:00Z",
    finished_at: "2026-12-14T00:20:00Z",
    consent: { version: "v2.0.0", agreed_at: "2026-12-14T00:00:01Z" },
    speaker: { background: "heritage", grew_up_hearing: "taiwan", reading: "hanzi+pinyin", script: "traditional" },
    device: {
      user_agent: "Mozilla/5.0 (iPhone)",
      input_sample_rate: rate,
      constraints: { echoCancellation: false, noiseSuppression: null, autoGainControl: null },
    },
  };
  const file = await buildBundle(s, async (id: string) => clips.get(id)?.wav as Uint8Array);
  const bytes = new Uint8Array(await file.arrayBuffer());

  test("accepted, quarantined under its own deck and code", () => {
    expect(checkBundle(bytes, bundleName(s), KNOWN_DECKS)).toEqual({
      ok: true,
      key: "quarantine/s05-v1/K2M9PQ.zip",
      consent: "v2.0.0",
    });
  });

  test("and refused once its consent is v1", async () => {
    const v1 = await buildBundle(
      { ...s, consent: { version: "v1.0.1", agreed_at: s.consent.agreed_at } },
      async (id: string) => clips.get(id)?.wav as Uint8Array,
    );
    expect(checkBundle(new Uint8Array(await v1.arrayBuffer()), bundleName(s), KNOWN_DECKS)).toMatchObject({
      ok: false,
      status: 403,
    });
  });
});
