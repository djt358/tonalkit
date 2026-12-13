---
title: Privacy and scope
description: What tonalkit keeps, what it will never do, and why.
sidebar:
  order: 5
---

## What it keeps

Nothing. tonalkit takes samples, returns results and drops the samples. There is no network code
in the engine; the dependency policy (`deny.toml`) bans network and TLS crates outright. Apps
should discard recordings too, unless the user explicitly saves a clip.

The only state worth keeping between takes is a speaker's register: four pitch statistics, or with
`roll_register` a pool of pitch values. Neither is a voiceprint, and neither can identify anyone.

## What it will never do

Grading is always relative to targets and accents the caller supplies. tonalkit ships no API or
model, and accepts no contribution, for:

- identifying a speaker's first language, dialect, origin or nativeness;
- speaker embeddings or voice modelling;
- style profiles of named people.

Accent fit over a short list the learner chose, on the learner's own audio, on their own device, is
inside that line: it answers "which of the accents I'm learning am I closest to?", not "where are
you from?".
