// Constants build.ts defines at bundle time.

/** True only in dev builds made with TONALKIT_FAKE_ENGINE=1: the fake engine is built in. */
declare const __FAKE_ENGINE__: boolean;
/** packs/cmn/cmn.toml and packs/cmn/cmn.calib.json, as text, for the engine worker. */
declare const __PACK_TOML__: string;
declare const __PACK_CALIB__: string;
