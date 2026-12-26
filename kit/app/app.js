// The flow: welcome -> consent -> background -> microphone check -> cards -> done -> share.
// Progress is saved after every step, so a closed tab resumes where it left off. The recordings
// stay on the phone until the person deletes them (R77), even after sharing.
import { $, show, applyCopy, fillLanguages, setMeter, setText, choiceGroup, selectChoice, currentScreen, onTap } from "./ui.js";
import { loadCopy, optionKey } from "./copy.js";
import { loadDeck, deckFromStored } from "./deck.js";
import { createSession, isoUtc, defaultScript, sessionDevice, deleteConfirmKey, canUpload } from "./session.js";
import { LECTS, lectOf, lectHint, deckId, speakerQuestions, defaultSpeaker } from "./lects.js";
import { languageList, landing, languageHref, languageLabel } from "./languages.js";
import { Capture, captureSupported } from "./capture.js";
import { isInAppBrowser } from "./browser.js";
import { watchMic } from "./micwatch.js";
import { openStore } from "./store.js";
import { buildBundle, shareBundle, uploadBundle, bundleName } from "./export.js";
import { cardScreen } from "./cards.js";

const VERDICT_COPY = { ok: "mic.level_ok", noisy: "mic.noisy", low: "mic.level_low" };

const params = new URLSearchParams(location.search);
const dev = params.get("dev") === "1";

const app = {
  t: (key) => key,
  copy: null,
  store: null, // this language's slot (R148)
  languages: [], // the switch's tabs (R148)
  deck: null,
  lect: "cmn", // R143: the deck's language; picks the copy, consent and questions
  session: null,
  capture: new Capture(),
  cards: null,
  paused: false,
  bundle: null,
  clips: new Map(), // kept takes of this page's lifetime: export still works if storage fails
  save,
  readClip,
  finish,
  pause,
};

function fatal(key, detail = "") {
  $("error-text").textContent = app.t(key);
  $("error-detail").textContent = detail;
  show("error");
}

function banner(text) {
  setText($("error-banner"), text);
}

/** Saves the session (and a kept take with it); a storage failure keeps going in memory. */
async function save(clip = null) {
  if (clip) app.clips.set(clip.id, clip.wav);
  try {
    await app.store.save(app.session, clip);
  } catch (e) {
    console.error(e);
    banner(app.t("error.storage"));
  }
}

async function readClip(id) {
  return app.clips.get(id) ?? (await app.store.getClip(id));
}

function micErrorText(e) {
  const key = { blocked: "error.mic_blocked", unsupported: "error.unsupported" }[e?.kind] ?? "error.generic";
  return app.t(key);
}

// --- screens ---------------------------------------------------------------------------------

function showConsent() {
  $("consent-text").innerHTML = app.copy.consentHtml; // escaped by the renderer
  show("consent");
}

// Until the person taps a script, it follows where they grew up hearing Mandarin (R74). Only the
// lects that ask about the script (Mandarin) do this.
function pickAnswer(name, value) {
  const { session } = app;
  session.speaker[name] = value;
  if (name === "script") session.script_chosen = true;
  if (name === "grew_up_hearing" && !session.script_chosen && "script" in speakerQuestions(app.lect)) {
    session.speaker.script = defaultScript(value);
    selectChoice("script", session.speaker.script);
  }
}

function showBackground() {
  const box = $("background-questions");
  box.replaceChildren(
    ...Object.entries(speakerQuestions(app.lect)).map(([name, values]) =>
      choiceGroup({
        name,
        label: app.t(`background.${name}.label`),
        options: values.map((value) => ({ value, label: app.t(optionKey(name, value)) })),
        selected: app.session.speaker[name],
        onPick: (value) => pickAnswer(name, value),
      }),
    ),
  );
  show("background");
}

let stopMicCheck = () => {};

function showMic() {
  stopMicCheck();
  $("mic-allow").hidden = false;
  $("mic-allow").disabled = false;
  $("mic-continue").hidden = true;
  setText($("mic-status"), "");
  setText($("mic-error"), "");
  show("mic");
}

async function openMic() {
  await app.capture.open();
  const { device, change } = sessionDevice(app.session.device, app.capture.device);
  // session.json has one device: the first microphone's. Takes are resampled from whatever rate
  // they were captured at, so a change (AirPods) only needs noting.
  if (change) console.info(`microphone changed mid-session (kept the first values): ${change}`);
  app.session.device = device;
  await save();
}

function showCards() {
  app.cards ??= cardScreen(app);
  app.cards.render();
  show("cards");
}

function markShared() {
  $("share-button").textContent = app.t("share.again");
  setText($("share-status"), app.t("share.done"));
}

function markSent() {
  $("send-button").textContent = app.t("send.again");
  setText($("share-status"), app.t("send.done"));
}

async function showDone() {
  // R131: Send (upload) only for a session agreed under consent v2 or later; Share stays.
  const send = canUpload(app.session);
  $("done-code").textContent = app.session.code;
  $("done-body").textContent = app.t(send ? "done.body_send" : "done.body");
  $("send-button").hidden = !send;
  $("send-button").disabled = true;
  $("share-button").classList.toggle("primary", !send);
  $("share-button").classList.toggle("quiet", send);
  $("share-button").disabled = true;
  $("share-button").hidden = false;
  $("share-fallback").hidden = true;
  $("done-delete").hidden = false;
  setText($("share-status"), "");
  if (app.session.shared) markShared();
  if (app.session.sent) markSent();
  show("done");
  app.capture.close(); // the recording indicator goes off: nothing more is recorded
  try {
    app.bundle = await buildBundle(app.session, async (id) => {
      const wav = await readClip(id);
      if (!wav) throw new Error(`clip ${id} missing from storage`);
      return wav;
    });
  } catch (e) {
    console.error(e);
    return banner(app.t("error.generic"));
  }
  if (send) $("send-button").disabled = false;
  if (navigator.canShare?.({ files: [app.bundle] })) $("share-button").disabled = false;
  else showDownload();
}

function showDownload() {
  const link = $("share-fallback");
  if (!link.href) link.href = URL.createObjectURL(app.bundle);
  link.download = app.bundle.name ?? bundleName(app.session);
  link.classList.toggle("primary", !canUpload(app.session));
  link.classList.toggle("quiet", canUpload(app.session));
  link.hidden = false;
  $("share-button").hidden = true;
}

/** "Delete from this phone": the only way, short of ?new=1, that the recordings are removed. */
async function deleteFromPhone() {
  if (!confirm(app.t(deleteConfirmKey(app.session)))) return; // R90: unsent says so
  await app.store.clear();
  app.clips.clear();
  const link = $("share-fallback");
  if (link.href) URL.revokeObjectURL(link.href);
  link.removeAttribute("href");
  app.session = null;
  app.bundle = null;
  for (const id of ["send-button", "share-button", "share-fallback", "done-delete", "done-body"]) $(id).hidden = true;
  setText($("share-status"), app.t("done.deleted"));
}

function pause() {
  if (app.paused) return;
  app.cards?.abort();
  app.paused = true;
  setText($("pause-error"), "");
  show("pause");
}

function route() {
  if (!app.session) return show("welcome");
  const step = app.session.step;
  if (step === "consent") return showConsent();
  if (step === "background") return showBackground();
  if (step === "mic") return showMic();
  if (step === "cards") return pause(); // the microphone needs a tap to reopen
  return showDone();
}

async function finish() {
  app.session.finished_at = isoUtc();
  app.session.step = "done";
  await save();
  showDone();
}

/** Fills the switch (R148); `here` is the language on screen, or null while none is chosen. */
function showLanguageTabs(here) {
  fillLanguages(
    app.t("language.label"),
    app.languages.map((l) => ({
      href: languageHref(location.search, l),
      current: l.lect === here,
      parts: languageLabel(l),
      note: l.state === "checking" ? app.t("language.checking") : "",
    })),
  );
}

function showLanguageChoice() {
  document.title = app.t("language.title");
  showLanguageTabs(null);
  $("screen-language").append($("languages")); // the question first, then its answers
  show("language");
}

// --- wiring ----------------------------------------------------------------------------------

function wire() {
  onTap("welcome-start", async () => {
    const { id, sha256, text, cards } = app.deck;
    const { lect } = app;
    app.session = createSession({ deck: { id, sha256, text }, cards, dev, lect, speaker: defaultSpeaker(lect) });
    await save();
    showConsent();
  });

  onTap("consent-agree", async () => {
    app.session.consent = { version: app.copy.consentVersion, agreed_at: isoUtc() };
    app.session.step = "background";
    await save();
    showBackground();
  });

  // Declining ends the session politely: nothing was recorded, nothing is kept.
  onTap("consent-decline", async () => {
    await app.store.clear();
    app.session = null;
    show("declined");
  });

  onTap("background-next", async () => {
    app.session.step = "mic";
    await save();
    showMic();
  });

  onTap("mic-allow", async () => {
    const allow = $("mic-allow");
    allow.disabled = true;
    setText($("mic-error"), "");
    try {
      await openMic();
    } catch (e) {
      console.warn(e); // handled: the message tells the volunteer what to do
      setText($("mic-error"), micErrorText(e));
      allow.disabled = false;
      return;
    }
    allow.hidden = true;
    setText($("mic-status"), app.t("mic.checking"));
    stopMicCheck();
    stopMicCheck = watchMic(app.capture, ({ verdict, floor, speech }) => {
      if (verdict === "checking") return;
      const status = $("mic-status");
      Object.assign(status.dataset, { verdict, floor: floor.toFixed(1), speech: speech.toFixed(1) });
      if (status.textContent !== app.t(VERDICT_COPY[verdict])) setText(status, app.t(VERDICT_COPY[verdict]));
      $("mic-continue").hidden = false;
    });
  });

  onTap("mic-continue", async () => {
    stopMicCheck();
    app.capture.resume();
    app.session.step = "cards";
    await save();
    showCards();
  });

  onTap("pause-resume", async () => {
    const button = $("pause-resume");
    button.disabled = true;
    setText($("pause-error"), "");
    try {
      await openMic();
    } catch (e) {
      console.warn(e); // handled: the message tells the volunteer what to do
      setText($("pause-error"), micErrorText(e));
      return;
    } finally {
      button.disabled = false;
    }
    app.paused = false;
    if (app.session.step === "mic") showMic();
    else showCards();
  });

  // A share iOS calls a success may be Copy, Save to Files or a send that fails later, so the
  // recordings stay and the button offers to send again (R77). The page says "Send again" only
  // once the store holds that the bundle was shared: a reload right after must agree with it.
  onTap("share-button", async () => {
    if (!app.bundle) return;
    const result = await shareBundle(app.bundle); // first thing in the tap (iOS)
    if (result === "shared") {
      app.session.shared = true;
      await save();
      markShared();
    } else if (result !== "cancelled") {
      showDownload();
    }
  });

  // R131: Send posts the bundle to the site. Sending again replaces what the server holds, so a
  // retry after any outcome is safe; "Send again" shows only once the store holds that it was sent.
  onTap("send-button", async () => {
    const button = $("send-button");
    if (!app.bundle || button.disabled) return;
    button.disabled = true;
    setText($("share-status"), app.t("send.sending"));
    const result = await uploadBundle(app.bundle);
    if (result === "sent") {
      app.session.sent = true;
      await save();
      markSent();
      button.disabled = false;
    } else if (result === "refused") {
      setText($("share-status"), app.t("send.refused"));
      button.hidden = true;
    } else {
      setText($("share-status"), app.t("send.failed"));
      button.disabled = false;
    }
  });

  // A tap on the fallback link starts a download the page can't follow; from then on a delete
  // must not say nothing has been sent (R90).
  $("share-fallback").addEventListener("click", async () => {
    if (!app.session) return;
    app.session.downloaded = true;
    await save();
  });

  onTap("done-delete", deleteFromPhone);

  app.capture.onLevel((db) => setMeter(db));
  // Leaving the page (screen lock, another app, a call) while the microphone is open pauses
  // the kit; the take in progress, if any, is dropped.
  const micOpen = () => app.capture.ctx && ["mic", "cards"].includes(currentScreen());
  app.capture.onInterrupt = () => micOpen() && pause();
  document.addEventListener("visibilitychange", () => document.hidden && micOpen() && pause());
  window.addEventListener("pagehide", () => app.cards?.abort());
}

// --- start -----------------------------------------------------------------------------------

async function useCopy(lect) {
  app.lect = lect;
  app.copy = await loadCopy(fetch, lect);
  app.t = app.copy.t;
  applyCopy(app.t);
  document.title = app.t("welcome.title");
}

async function boot() {
  window.addEventListener("error", () => banner(app.t("error.generic")));
  window.addEventListener("unhandledrejection", (e) => {
    console.error(e.reason);
    banner(app.t("error.generic"));
  });

  // R143: the link's ?deck= hints the language, so even the first screens speak it.
  [app.languages] = await Promise.all([languageList(fetch, dev), useCopy(lectHint(params.get("deck")))]);
  // R84: WeChat and friends stop here, before consent and before anything is stored.
  if (isInAppBrowser(navigator.userAgent)) return fatal("error.in_app_browser");
  if (!captureSupported()) return fatal("error.unsupported");

  const phone = await openStore();
  if (!phone.persistent) banner(app.t("error.storage"));
  // R148: which language. Several to choose from and none named: ask, never assume one.
  const chosen = landing({ deck: params.get("deck"), stored: await phone.stored(Object.keys(LECTS)), languages: app.languages });
  if (chosen === null) return showLanguageChoice();
  if (chosen !== app.lect) await useCopy(chosen);
  app.store = phone.slot(chosen);
  if (params.get("new") === "1") {
    await app.store.clear();
    params.delete("new");
    const query = params.toString();
    history.replaceState(null, "", `${location.pathname}${query ? `?${query}` : ""}`);
  }
  app.session = await app.store.loadSession();
  const id = params.get("deck") ?? deckId(chosen);
  const language = app.languages.find((l) => l.deck === id);
  if (!app.session && language?.state === "checking") {
    showLanguageTabs(chosen);
    return show("checking");
  }
  try {
    app.deck = app.session
      ? deckFromStored(app.session.deck, app.session.dev)
      : await loadDeck({ id, dev });
  } catch (e) {
    return fatal("error.generic", e.message);
  }
  // The deck decides (a resumed session's deck may not be the link's): reload the words if needed.
  const lect = lectOf(app.deck.meta);
  if (lect !== app.lect) await useCopy(lect);
  if (!dev && app.copy.consentProblem) return fatal("error.generic", app.copy.consentProblem);
  $("dev-banner").hidden = !(dev || app.session?.dev);
  showLanguageTabs(app.lect);
  wire();
  route();
}

boot().catch((e) => {
  console.error(e);
  fatal("error.generic", String(e?.message ?? e));
});
