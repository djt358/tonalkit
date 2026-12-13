// Constants build.ts defines at bundle time.

/** True only in dev builds made with TONALKIT_FAKE_ENGINE=1: the fake engine is built in. */
declare const __FAKE_ENGINE__: boolean;
/** Every language's pack (packs/<id>/<id>.toml, and <id>.calib.json or null), as text, for the engine worker. */
declare const __PACKS__: Readonly<Record<string, { toml: string; calib: string | null }>>;
