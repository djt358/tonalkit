---
title: Grade a word
description: Pronunciation feedback per syllable, with the speaker's register carried between takes.
sidebar:
  order: 1
---

The core loop of a pronunciation app: the learner sees a word, says it, and gets feedback per
syllable.

1. **Record** 16 kHz mono audio (resample if your platform records at 44.1 or 48 kHz). Keep it
   under 30 seconds; a word or short phrase is what the engine is tuned for.
2. **Analyse** it once with `analyze`. The analysis holds the pitch track, the syllable nuclei and
   the speaker's register.
3. **Assess** it with `assess`, naming the tones the learner aimed for as the `intended`
   candidate, one `ToneTarget` per syllable.
4. **Show** each syllable's `p_correct` and turn its `deltas` into advice.

## Advice

Each syllable can carry `deltas`, the shape changes that would move it toward the target:
`StartHigher`, `StartLower`, `EndHigher`, `EndLower`, `TurnEarlier`, `TurnLater`, `WiderRange`,
`NarrowerRange`. `amount` is in Chao units (a 1 to 5 pitch scale), or milliseconds for the `Turn*`
kinds. Show the largest one or two; more is noise.

## When a syllable is not measured

`measured` says how much to trust a syllable: `Full`, `Partial` (with the issues, such as
`ColdStartRegister`), or `NotMeasured` (with the reason). A `NotMeasured` syllable carries no
grade: say "we couldn't hear that one" and offer another take, rather than showing a score.
`overall` is `null` when nothing was measured.

## Carry the register between takes

The first take of a session knows nothing about the speaker's voice, so the engine grades it
against a cold-start register (that is the `ColdStartRegister` issue). Pass the previous result's
register into the next `analyze` call and grades improve as the session goes on:

- `register_update` in each assessment is the register after this take.
- `roll_register` keeps a time-weighted pool of the speaker's voiced speech, so the register follows
  them as they warm up or tire. `roll_register_lite` keeps only the register's four numbers, for
  apps that would rather store less. Both are in Rust, Swift and Python; in WebAssembly, pass
  `register_update` along.

A register is four pitch statistics (floor, median, ceiling, syllable count), not a voiceprint.
Store it only for as long as the session needs it.

## Distractors

Add the readings a learner is likely to confuse with the target as `distractors` (for 买 mǎi,
卖 mài). They compete with the intended reading; `intended_rank` and `margin_llr` tell you whether
the take sounded more like the target than like a likely mistake.
