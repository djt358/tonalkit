// The demo page: cards, the record button, the readout and the result chips, driven by the
// state machine in state.ts. The engine runs only in the worker (engine/worker.ts).

import { resample, TARGET_RATE } from "../../../kit/app/resample.js";
import { Recorder } from "../audio/recorder";
import { parseWav } from "../audio/wav";
import { EngineClient, type Source } from "../engine/client";
import type { FakeScenario } from "../engine/protocol";
import { buildRequest } from "../engine/request";
import { animateReadout, prefersReducedMotion } from "../readout/animate";
import { glyph, renderPreview, renderResult } from "../readout/render";
import { announce, describeSyllable } from "../readout/summary";
import { html } from "../readout/svg";
import {
  type Card,
  capFor,
  cardById,
  cardsFor,
  DEFAULT_CARD,
  firstCard,
  optionSub,
  romanLine,
  sayLine,
  syllableShape,
  TIERS,
  type Tier,
} from "./cards";
import { COPY } from "./copy";
import { LANGUAGES, type LangId, languageById, toneText } from "./languages";
import { type Held, press, release } from "./ptt";
import { type Event, type Phase, step } from "./state";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

const el = {
  cards: $<HTMLFieldSetElement>("cards"),
  hanzi: $("card-hanzi"),
  pinyin: $("card-pinyin"),
  gloss: $("card-gloss"),
  targets: $<HTMLOListElement>("card-targets"),
  readout: document.getElementById("readout") as unknown as SVGSVGElement,
  record: $<HTMLButtonElement>("record"),
  recordLabel: $("record-label"),
  ring: $("record-ring"),
  progress: document.getElementById("record-progress") as unknown as SVGCircleElement,
  status: $("status"),
  error: $("error"),
  errorText: $("error-text"),
  sample: $<HTMLButtonElement>("sample"),
  errorSample: $<HTMLButtonElement>("error-sample"),
  result: $("result"),
  resultNote: $("result-note"),
  chips: $<HTMLOListElement>("chips"),
  announcer: $("announcer"),
  langNote: html("p", { class: "lang-note", id: "lang-note" }),
};

const SAMPLE_CARD = "yi-bei-shui";
const recorder = new Recorder();
const client = new EngineClient(() => new Worker("/worker.js", { type: "module" }));
if (__FAKE_ENGINE__) {
  const fake = new URLSearchParams(location.search).get("fake");
  client.fake = (["good", "advice", "not-measured"].includes(fake ?? "") ? fake : "auto") as FakeScenario;
  const banner = html("p", { class: "dev-banner" }, "Dev build: fake engine. Results are canned, not measured.");
  document.getElementById("main")?.prepend(banner);
}

const envError = Recorder.environmentError();
let phase: Phase = envError ? { kind: "error", error: envError } : { kind: "idle" };
let card: Card = DEFAULT_CARD;
let analysedCard: Card = card;
let ticker = 0;
let stopLevel: (() => void) | null = null;
let shownResult: Phase | null = null;
/** The press of Record or Space being held, if any (push to talk, ptt.ts). */
let held: Held | null = null;
/** A mouse press already handled the click that follows it. */
let pointerPressed = false;
/** The sample playing aloud, if any: paused when a take starts, so the mic doesn't hear it. */
let sampleAudio: HTMLAudioElement | null = null;

function dispatch(e: Event): void {
  const prev = phase;
  phase = step(prev, e);
  if (phase === prev) return;
  effects(prev, phase);
  render();
}

function effects(prev: Phase, next: Phase): void {
  if (prev.kind === "recording" && next.kind !== "recording") {
    clearInterval(ticker);
    stopLevel?.();
    stopLevel = null;
  }
  if (prev.kind === "recording" && next.kind === "analysing") {
    analysedCard = card;
    recorder
      .stop()
      .then(({ pcm, silent }) => {
        dispatch({ type: "captured", silent });
        if (!silent) analyse(pcm, "voice");
      })
      .catch(() => dispatch({ type: "failed" }));
  }
  if (prev.kind === "recording" && next.kind === "idle") recorder.close();
  if (next.kind === "opening" && prev.kind !== "opening") {
    sampleAudio?.pause();
    sampleAudio = null;
  }
  if (prev.kind !== "recording" && next.kind === "recording") {
    stopLevel = recorder.onLevel((db) => dispatch({ type: "level", db, now: performance.now() }));
    ticker = window.setInterval(() => {
      dispatch({ type: "tick", now: performance.now() });
      meter();
    }, 50);
  }
}

function analyse(pcm: Float32Array, source: Source): void {
  client
    .analyse(
      pcm,
      buildRequest(analysedCard),
      (stage) => dispatch({ type: "progress", stage }),
      source,
      analysedCard.lang,
    )
    .then((explanation) => dispatch({ type: "result", explanation }))
    .catch((e) => {
      console.warn("analysis failed:", e);
      dispatch({ type: "failed" });
    });
}

function toggle(): void {
  dispatch({ type: "toggle", now: performance.now() });
  if (phase.kind !== "opening") return;
  // open() creates and resumes the AudioContext before its first await: still inside the tap.
  recorder
    .open(() => dispatch({ type: "interrupted" }))
    .then(() => {
      recorder.start();
      dispatch({ type: "micReady", now: performance.now(), capMs: capFor(card) });
    })
    .catch((kind) => dispatch({ type: "micFailed", error: kind }));
}

function pressDown(): void {
  const a = press(held, phase.kind, performance.now());
  held = a.held;
  if (a.toggle) toggle();
  render();
}

function pressUp(): void {
  if (!held) return;
  const a = release(held, phase.kind, performance.now());
  held = a.held;
  if (a.toggle) toggle();
  render();
}

async function runSample(): Promise<void> {
  if (phase.kind === "recording" || phase.kind === "opening" || phase.kind === "analysing") return;
  if (!card.sample) selectCard(cardById(SAMPLE_CARD) as Card);
  const sample = card.sample;
  if (!sample) return;
  analysedCard = card;
  // Start playback now, inside the click gesture: iOS Safari blocks play() after an await.
  sampleAudio?.pause();
  const audio = new Audio(sample.url);
  sampleAudio = audio;
  audio.play().catch((e) => console.warn("sample playback was blocked", e));
  dispatch({ type: "sample" });
  try {
    const res = await fetch(sample.url);
    if (!res.ok) throw new Error(`sample: HTTP ${res.status}`);
    const buffer = await res.arrayBuffer();
    const { samples, rate } = parseWav(buffer);
    analyse(resample(samples, rate, TARGET_RATE), "sample");
  } catch (e) {
    console.warn(e);
    dispatch({ type: "failed" });
  }
}

function selectCard(next: Card): void {
  const listChanged = next.lang !== card.lang || next.tier !== card.tier;
  card = next;
  if (listChanged) buildCardList();
  for (const [name, value] of [
    ["lang", next.lang],
    ["tier", next.tier],
    ["card", next.id],
  ]) {
    const radio = el.cards.querySelector<HTMLInputElement>(`input[name="${name}"][value="${value}"]`);
    if (radio) radio.checked = true;
  }
  dispatch({ type: "card" });
  showCard();
}

function showCard(): void {
  const lang = languageById(card.lang);
  document.body.dataset.lang = card.lang;
  document.body.dataset.tier = card.tier;
  el.hanzi.textContent = card.text;
  el.hanzi.lang = lang.textLang;
  el.pinyin.textContent = romanLine(card);
  el.pinyin.lang = lang.romanLang;
  el.gloss.textContent = card.gloss;
  el.langNote.textContent = card.tier === "hard" ? `${lang.note} ${COPY.hardNote}` : lang.note;
  el.targets.replaceChildren(
    ...card.syllables.map((s, i) => {
      const li = html("li", { class: "target" });
      const tone = toneText(lang, s.tone);
      li.append(glyph(syllableShape(card, i), tone));
      const text = html("span", { class: "target-text" }, undefined, li);
      html("span", { class: "target-pinyin", lang: lang.romanLang }, s.roman, text);
      html("span", { class: "target-tone" }, tone, text);
      return li;
    }),
  );
  if (phase.kind !== "result") renderPreview(el.readout, card, chartWidth());
}

/** A row of radio pills: the language tabs or the level tabs. */
function pills<T extends string>(
  name: string,
  label: string,
  options: readonly { value: T; text: string }[],
  checked: T,
  pick: (value: T) => void,
): HTMLElement {
  const row = html("div", { class: `seg seg-${name}`, role: "radiogroup", "aria-label": label });
  for (const o of options) {
    const l = html("label", { class: "seg-option" }, undefined, row);
    const input = html("input", { type: "radio", name, value: o.value }, undefined, l);
    input.checked = o.value === checked;
    input.addEventListener("change", () => pick(o.value));
    html("span", {}, o.text, l);
  }
  return row;
}

let cardList: HTMLElement | null = null;

/** The card buttons for the chosen language and level. */
function buildCardList(): void {
  const lang = languageById(card.lang);
  const list = html("div", { class: "card-list" });
  for (const c of cardsFor(card.lang, card.tier)) {
    const label = html("label", { class: "card-option" }, undefined, list);
    const input = html("input", { type: "radio", name: "card", value: c.id }, undefined, label);
    input.checked = c === card;
    input.addEventListener("change", () => selectCard(c));
    html("span", { class: "card-option-hanzi", lang: lang.textLang }, c.text, label);
    html("span", { class: "card-option-pinyin" }, optionSub(c), label);
  }
  if (cardList) cardList.replaceWith(list);
  else el.cards.append(list);
  cardList = list;
}

function buildCards(): void {
  const row = html("div", { class: "pickers" }, undefined, el.cards);
  row.append(
    pills<LangId>(
      "lang",
      COPY.language,
      LANGUAGES.map((l) => ({ value: l.id, text: l.name })),
      card.lang,
      (id) => selectCard(firstCard(id, card.tier)),
    ),
    pills<Tier>(
      "tier",
      COPY.level,
      TIERS.map((t) => ({ value: t, text: COPY.tiers[t] })),
      card.tier,
      (t) => selectCard(firstCard(card.lang, t)),
    ),
  );
  // The note belongs to the card: it sits under the word, in the stage.
  document.querySelector(".card-head")?.after(el.langNote);
  buildCardList();
}

function statusText(p: Phase): string {
  switch (p.kind) {
    case "idle":
      return matchMedia("(hover: hover) and (pointer: fine)").matches ? COPY.hint : COPY.hintTouch;
    case "opening":
      return COPY.opening;
    case "recording":
      return `${COPY.listening}: say ${sayLine(card)}`;
    case "analysing":
      return COPY.stages[p.stage];
    case "result":
      return "";
    case "error":
      return "";
  }
}

function renderChips(): HTMLElement[] {
  if (phase.kind !== "result") return [];
  const { syllables } = phase.explanation;
  const lang = languageById(analysedCard.lang);
  const chips = syllables.map((s, i) => {
    const v = describeSyllable(s, analysedCard.syllables[i], syllables.length, lang);
    const li = html("li", { class: `chip${v.measured ? "" : " not-measured"}` });
    const head = html("p", { class: "chip-head" }, undefined, li);
    html("span", { class: "chip-hanzi", lang: lang.textLang }, v.text, head);
    if (v.roman !== v.text) html("span", { class: "chip-pinyin", lang: lang.romanLang }, v.roman, head);
    html("p", { class: "chip-target" }, v.target, li);
    html("p", { class: "chip-heard" }, v.heard, li);
    if (v.match) {
      const m = html("div", { class: "meter-row" }, undefined, li);
      const bar = html("span", { class: "meter", "aria-hidden": "true" }, undefined, m);
      const fill = html("span", { class: "meter-fill" }, undefined, bar);
      fill.style.transform = `scaleX(${v.match.p})`;
      html("span", { class: "meter-label" }, v.match.label, m);
    }
    if (v.advice.length) {
      const ul = html("ul", { class: "advice" }, undefined, li);
      for (const a of v.advice) {
        const item = html("li", {}, undefined, ul);
        html("span", { class: "advice-icon", "aria-hidden": "true" }, a.icon, item);
        html("span", {}, a.text, item);
      }
    }
    return li;
  });
  el.chips.replaceChildren(...chips);
  return chips;
}

function chartWidth(): number {
  return el.readout.parentElement?.clientWidth ?? 640;
}

/** Redraws the chart, without animation, when its width changes (rotation, resizing). */
function redrawChart(): void {
  if (phase.kind === "result") renderResult(el.readout, phase.explanation, analysedCard, chartWidth());
  else renderPreview(el.readout, card, chartWidth());
}

/** The level ring and the cap's progress around the record button. */
function meter(): void {
  const p = phase;
  if (p.kind === "recording") {
    el.ring.style.transform = `scale(${1 + 0.5 * p.level})`;
    const done = Math.min(1, (performance.now() - p.startedAt) / p.capMs);
    el.progress.style.strokeDashoffset = String(1 - done);
  } else {
    el.ring.style.transform = "";
    el.progress.style.strokeDashoffset = "1";
  }
}

function render(): void {
  const p = phase;
  document.body.dataset.phase = p.kind;
  // For tests and styling: why the last take stopped, and which error is showing.
  if (p.kind === "analysing" && p.stopReason) document.body.dataset.stop = p.stopReason;
  document.body.dataset.error = p.kind === "error" ? p.error : "";
  const busy = p.kind === "recording" || p.kind === "opening" || p.kind === "analysing";
  el.cards.disabled = busy;
  el.sample.disabled = busy;

  const sticky = p.kind === "error" && (p.error === "unsupported" || p.error === "in-app");
  el.record.hidden = sticky;
  // aria-disabled, not disabled: a disabled button drops keyboard focus mid-analysis. Taps then
  // do nothing because the state machine ignores them while opening or analysing.
  el.record.setAttribute("aria-disabled", String(p.kind === "opening" || p.kind === "analysing"));
  el.record.classList.toggle("recording", p.kind === "recording");
  const holding = p.kind === "recording" && held?.started === true;
  document.body.dataset.held = String(holding);
  el.recordLabel.textContent = holding
    ? COPY.release
    : p.kind === "recording"
      ? COPY.stop
      : p.kind === "result"
        ? COPY.recordAgain
        : COPY.record;
  meter();

  el.status.textContent = statusText(p);
  el.status.hidden = p.kind === "result" || p.kind === "error";

  el.error.hidden = p.kind !== "error";
  if (p.kind === "error") el.errorText.textContent = COPY.errors[p.error];

  el.result.hidden = p.kind !== "result";
  if (p.kind === "result" && shownResult !== p) {
    shownResult = p;
    el.resultNote.hidden = p.source !== "sample";
    el.resultNote.textContent = COPY.sampleCaption;
    const readout = renderResult(el.readout, p.explanation, analysedCard, chartWidth());
    const chips = renderChips();
    animateReadout(readout, chips, prefersReducedMotion());
    el.announcer.textContent = announce(p.explanation, analysedCard);
  } else if (p.kind !== "result" && shownResult) {
    shownResult = null;
    el.chips.replaceChildren();
    el.announcer.textContent = "";
    renderPreview(el.readout, card, chartWidth());
  }
}

// Mouse: press to start, release after a hold to stop (push to talk); a quick click toggles.
// Touch and Enter keep the click: a touch press isn't a user gesture for audio on every browser.
el.record.addEventListener("pointerdown", (ev) => {
  if (ev.pointerType !== "mouse" || ev.button !== 0) return;
  pointerPressed = true;
  el.record.setPointerCapture(ev.pointerId);
  pressDown();
});
for (const type of ["pointerup", "pointercancel"] as const)
  el.record.addEventListener(type, (ev) => {
    if (ev.pointerType === "mouse") pressUp();
  });
el.record.addEventListener("click", () => {
  if (pointerPressed) {
    pointerPressed = false;
    return;
  }
  toggle();
});
el.sample.addEventListener("click", () => void runSample());
el.errorSample.addEventListener("click", () => void runSample());

/** Whether Space on this target is push to talk, rather than the element's own Space. */
function spaceTalks(t: EventTarget | null): boolean {
  const e = t as HTMLElement | null;
  if (e === el.record) return true;
  // The focused card radio is where focus lands after picking a card, so Space still records there.
  if (e?.matches("input[type=radio][name=card]")) return true;
  // Buttons, links and other inputs keep their own Space behaviour.
  return !e?.closest("button, a, input, select, textarea, summary, [contenteditable]");
}

document.addEventListener("keydown", (ev) => {
  if (ev.key !== " " || ev.metaKey || ev.ctrlKey || ev.altKey || !spaceTalks(ev.target)) return;
  ev.preventDefault();
  if (ev.repeat || el.record.hidden) return;
  pressDown();
});
document.addEventListener("keyup", (ev) => {
  if (ev.key !== " ") return;
  // Stops the record button's own click on Space, which would toggle a second time.
  if (held || spaceTalks(ev.target)) ev.preventDefault();
  pressUp();
});
// A press can't end while the page is in the background: count leaving it as letting go.
window.addEventListener("blur", pressUp);

let drawnWidth = 0;
new ResizeObserver(() => {
  const w = chartWidth();
  if (Math.abs(w - drawnWidth) < 8) return;
  drawnWidth = w;
  redrawChart();
}).observe(el.readout.parentElement as HTMLElement);

buildCards();
showCard();
render();
setTimeout(() => client.warm(), 800);
