// Keeps the session and its kept takes in IndexedDB, so a closed tab resumes where it left off.
// Nothing here leaves the phone. Falls back to memory (persistent: false) where IndexedDB isn't
// available, and the app says progress won't survive a reload.

import { DEFAULT_LECT } from "./lects.js";

const DB_NAME = "tonekit-kit";
const DB_VERSION = 1;
const SESSIONS = "session"; // sessionKey(lect) -> the session record
const CLIPS = "clips"; // clipKey(lect, card id) -> Uint8Array (the kept take's WAV)
const CURRENT = "current";

const done = (request) =>
  new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

const committed = (tx) =>
  new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error ?? new Error("transaction aborted"));
  });

function openDb(idb) {
  const request = idb.open(DB_NAME, DB_VERSION);
  request.onupgradeneeded = () => {
    const db = request.result;
    if (!db.objectStoreNames.contains(SESSIONS)) db.createObjectStore(SESSIONS);
    if (!db.objectStoreNames.contains(CLIPS)) db.createObjectStore(CLIPS);
  };
  return done(request);
}

// R148: one session and its takes per language. Mandarin keeps the keys from before there was a
// second language, so a session already on a phone resumes; another language's carry its code. A
// card id has no "/" or ":" (deck.js), so no key can belong to two languages.
export const sessionKey = (lect) => (lect === DEFAULT_LECT ? CURRENT : `${CURRENT}:${lect}`);
export const clipKey = (lect, id) => (lect === DEFAULT_LECT ? id : `${lect}/${id}`);
export const ownsClip = (lect, key) => (lect === DEFAULT_LECT ? !key.includes("/") : key.startsWith(`${lect}/`));

function idbStore(db) {
  const loadSession = async (lect) =>
    (await done(db.transaction(SESSIONS).objectStore(SESSIONS).get(sessionKey(lect)))) ?? null;
  return {
    persistent: true,
    stored: (lects) => storedLects(lects, loadSession),
    slot: (lect) => ({
      loadSession: () => loadSession(lect),
      /** Saves the session, and a kept take with it in the same transaction. */
      async save(session, clip = null) {
        const tx = db.transaction([SESSIONS, CLIPS], "readwrite");
        if (clip) tx.objectStore(CLIPS).put(clip.wav, clipKey(lect, clip.id));
        tx.objectStore(SESSIONS).put(session, sessionKey(lect));
        await committed(tx);
      },
      async getClip(id) {
        return (await done(db.transaction(CLIPS).objectStore(CLIPS).get(clipKey(lect, id)))) ?? null;
      },
      /** Removes this language's session and takes, together. */
      async clear() {
        const tx = db.transaction([SESSIONS, CLIPS], "readwrite");
        const finished = committed(tx);
        const clips = tx.objectStore(CLIPS);
        tx.objectStore(SESSIONS).delete(sessionKey(lect));
        const keys = clips.getAllKeys();
        keys.onsuccess = () => {
          for (const key of keys.result) if (ownsClip(lect, key)) clips.delete(key);
        };
        await finished;
      },
    }),
  };
}

function memoryStore() {
  const sessions = new Map();
  const clips = new Map();
  const loadSession = async (lect) => (sessions.has(lect) ? structuredClone(sessions.get(lect)) : null);
  return {
    persistent: false,
    stored: (lects) => storedLects(lects, loadSession),
    slot: (lect) => ({
      loadSession: () => loadSession(lect),
      save: async (session, clip = null) => {
        if (clip) clips.set(clipKey(lect, clip.id), clip.wav);
        sessions.set(lect, structuredClone(session));
      },
      getClip: async (id) => clips.get(clipKey(lect, id)) ?? null,
      clear: async () => {
        sessions.delete(lect);
        for (const key of clips.keys()) if (ownsClip(lect, key)) clips.delete(key);
      },
    }),
  };
}

/** Which of `lects` have a session on this phone. */
async function storedLects(lects, loadSession) {
  const sessions = await Promise.all(lects.map(loadSession));
  return lects.filter((_, i) => sessions[i]);
}

/**
 * @returns {Promise<{persistent: boolean, stored: (lects: string[]) => Promise<string[]>,
 *   slot: (lect: string) => {loadSession, save, getClip, clear}}>}
 */
export async function openStore(idb = globalThis.indexedDB) {
  try {
    if (!idb) throw new Error("no IndexedDB");
    const store = idbStore(await openDb(idb));
    await store.stored([DEFAULT_LECT]); // fails early where storage is blocked
    globalThis.navigator?.storage?.persist?.().catch(() => {});
    return store;
  } catch {
    return memoryStore();
  }
}
