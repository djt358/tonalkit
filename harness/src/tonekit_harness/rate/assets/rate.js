// The rater page (tkh rate, ruling R133): one clip at a time, a tone for each syllable, answers
// kept in this browser (localStorage, per batch) until saved as answers-<batch>.json.
"use strict";
(() => {
  const DATA = JSON.parse(document.getElementById("rate-data").textContent);
  const KEY = `tonekit-rate:${DATA.batch}`;
  const CANT = "?";
  const $ = (id) => document.getElementById(id);
  const audio = $("audio");

  const blank = () => Object.fromEntries(DATA.clips.map((c) => [c.n, c.syllables.map(() => null)]));
  function load() {
    try {
      const s = JSON.parse(window.localStorage.getItem(KEY) || "null");
      if (s && s.answers) {
        const answers = blank();
        for (const c of DATA.clips) {
          const saved = s.answers[c.n];
          if (Array.isArray(saved) && saved.length === c.syllables.length) answers[c.n] = saved;
        }
        return { answers, at: Math.min(Math.max(0, s.at | 0), DATA.clips.length - 1) };
      }
    } catch (_) {
      /* a broken store starts afresh */
    }
    return { answers: blank(), at: 0 };
  }
  const state = load();
  let focus = 0;
  let interacted = false;

  function persist() {
    try {
      window.localStorage.setItem(KEY, JSON.stringify(state));
    } catch (_) {
      /* private browsing: answers live until the page closes */
    }
  }

  const clip = () => DATA.clips[state.at];
  const answered = () => DATA.clips.filter((c) => state.answers[c.n].every((t) => t !== null)).length;

  function play() {
    interacted = true;
    audio.currentTime = 0;
    audio.play().catch(() => {});
  }

  function choose(i, tone) {
    const a = state.answers[clip().n];
    a[i] = a[i] === tone ? null : tone;
    if (a[i] !== null && i + 1 < a.length) focus = i + 1;
    persist();
    render();
  }

  function button(text, pressed, onClick, title) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = text;
    b.setAttribute("aria-pressed", String(pressed));
    if (title) b.title = title;
    b.addEventListener("click", onClick);
    return b;
  }

  function render() {
    const c = clip();
    const all = DATA.clips.length;
    const done = answered();
    $("progress").textContent = `Clip ${state.at + 1} of ${all} · ${done} answered`;
    const list = $("syllables");
    list.replaceChildren();
    c.syllables.forEach((label, i) => {
      const li = document.createElement("li");
      if (i === focus) li.className = "focus";
      const head = document.createElement("span");
      head.className = "label";
      head.textContent = label || `syllable ${i + 1}`;
      const of = document.createElement("span");
      of.textContent = c.syllables.length > 1 ? `(${i + 1} of ${c.syllables.length})` : "";
      const choices = document.createElement("div");
      choices.className = "choices";
      const current = state.answers[c.n][i];
      for (const t of DATA.tones) {
        choices.append(button(t.name ? `${t.id} · ${t.name}` : t.id, current === t.id, () => { focus = i; choose(i, t.id); }));
      }
      choices.append(button("Can't tell", current === CANT, () => { focus = i; choose(i, CANT); }));
      li.append(head, of, choices);
      li.addEventListener("click", () => { if (focus !== i) { focus = i; render(); } });
      list.append(li);
    });
    $("back").disabled = state.at === 0;
    $("next").textContent = state.at + 1 === all ? "Finish" : "Next →";
    $("done").hidden = !(done === all);
  }

  function go(to) {
    if (to < 0) return;
    if (to >= DATA.clips.length) {
      $("done").hidden = false;
      $("done").scrollIntoView({ behavior: "smooth" });
      return;
    }
    state.at = to;
    focus = 0;
    audio.src = clip().audio;
    persist();
    render();
    if (interacted) play();
  }

  function save() {
    const doc = {
      schema: "tonekit.rater-answers.v1",
      batch: DATA.batch,
      rater: DATA.rater,
      saved_at: new Date().toISOString(),
      answers: DATA.clips.map((c) => ({ n: c.n, tones: state.answers[c.n] })),
    };
    const url = URL.createObjectURL(new Blob([`${JSON.stringify(doc, null, 1)}\n`], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `answers-${DATA.batch}.json`;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    $("saved").textContent = `Saved answers-${DATA.batch}.json (${answered()} of ${DATA.clips.length} clips answered). Send that file back.`;
  }

  $("play").addEventListener("click", play);
  $("back").addEventListener("click", () => go(state.at - 1));
  $("next").addEventListener("click", () => go(state.at + 1));
  $("save").addEventListener("click", save);
  document.addEventListener("keydown", (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const tones = DATA.tones.map((t) => t.id);
    if (e.key === " ") { e.preventDefault(); play(); }
    else if (e.key === "ArrowRight") go(state.at + 1);
    else if (e.key === "ArrowLeft") go(state.at - 1);
    else if (e.key === "0" || e.key === "?") choose(focus, CANT);
    else if (tones.includes(e.key)) choose(focus, e.key);
    else return;
    e.preventDefault();
  });

  // The guide starts open on a first visit and closed once the rater has answered anything.
  if (answered() > 0 || state.at > 0) $("guide").open = false;
  audio.src = clip().audio;
  render();
})();
