# Decisions

The choices that shaped tonalkit's behaviour, data and build, numbered `R1` to `R154`. Code comments
and tests cite them as "ruling R27" or just `R27`; this is where they are written down. Each entry
says what was decided, why, and what it costs if it turns out wrong. The spec
([`docs/superpowers/specs/`](superpowers/specs/2026-09-28-tone-assessment-design.md)) says what
tonalkit is meant to do; these entries are the places where the spec was ambiguous, contradicted
itself or could not be built as written, and the answer is now fixed. Entries written before R126
name the library `tonekit` (its crates were `tonekit-*`); they are kept as written.

An entry can amend an earlier one (R48 amends R47, R50 supersedes part of R33). The latest entry
on a point wins. Entries about how the work was organised are one line each under
[Process](#process).

## Build and repository

### R1: Workspace layout

**Decision.** The workspace `Cargo.toml` uses `members = ["crates/*"]` and sets
`[profile.dev.package."*"] opt-level = 3`. No change adds a crate by editing `members`.
**Why.** A glob means a new crate never touches a shared file, and optimised dependencies keep the
DSP tests fast in debug builds. **Cost if wrong.** None: the glob is standard. Debug builds compile
dependencies more slowly.

### R2: Separate CI jobs for the Python pieces

**Decision.** The evaluation harness (`harness`) and the Python bindings (`python-bindings`) have
their own CI jobs, not one shared Python job. **Why.** They were built at different times and fail
independently. **Cost if wrong.** Two jobs, and two `uv sync` builds, instead of one; they are
trivially merged later.

### R21: One ignored advisory

**Decision.** `deny.toml` ignores RUSTSEC-2024-0436 (the `paste` crate is unmaintained), with the
reason written beside it. `paste` is a build-time proc macro reached through
`pyin → statrs → nalgebra → simba`; it is not a vulnerability. Revisit when pyin's dependencies
move. **Why.** The alternative is a failing policy check for something that cannot be acted on.
**Cost if wrong.** An unmaintained build-time macro stays in the dependency tree.

### R22: Optimised `tonekit-f0` in debug builds

**Decision.** The workspace `Cargo.toml` adds `[profile.dev.package.tonekit-f0] opt-level = 3`.
**Why.** pYIN is generic, so it compiles inside `tonekit-f0` and not inside the optimised `pyin`
dependency; unoptimised it is about ten times slower, which made the test suite crawl. **Cost if
wrong.** Stepping through `tonekit-f0` in a debugger is harder.

### R42: Minimum supported Rust is 1.85

**Decision.** The workspace `rust-version` is 1.85, and CI builds the workspace on exactly that
toolchain (the `msrv` job). **Why.** Several dependencies (proptest, indexmap, clap) already need
1.85, so the declared floor of 1.82 was false. **Cost if wrong.** None.

### R44: One licence exception for `target-lexicon`

**Decision.** `deny.toml` gets a crate-scoped exception allowing `target-lexicon` under
`Apache-2.0 WITH LLVM-exception`. **Why.** It is used only at build time (by `pyo3-build-config`),
is never linked into the iOS library, and the LLVM exception only relaxes Apache-2.0. The
exception is scoped to the crate, like the UniFFI ones, rather than allowing the expression
globally. **Cost if wrong.** None that matters.

### R127: pyin is vendored for WebAssembly

**Decision.** pyin 1.2.0 is vendored in `third_party/pyin` (the crates.io release, its MIT
licence kept) and replaces the registry crate through `[patch.crates-io]`. The one change gates
its C FFI (`pyin()`, which allocates with `libc::malloc`, and its imports) behind
`#[cfg(not(target_arch = "wasm32"))]`. The second change (R145) makes its `crate-type` just
`rlib`: the release's `cdylib` is never used, yet Cargo linked one on every build, which needs an
Apple linker when cross-compiling for iOS. Nothing else differs, so native builds compile the same
code as before. The directory is excluded from the workspace, so it is not formatted, linted or
tested as ours. We plan to send the gate upstream (Sytronik/pyin-rs) and drop the fork when a
release carries it. **Why.** `wasm32-unknown-unknown` has no libc allocator, so the release does
not build for the browser, and the tonalkit.tech demo must run the real engine there. A spike
reproduced the shared fixture in Node with zero diffs once the FFI was gated. **Cost if wrong.**
A fork to keep in step: a pyin upgrade means re-vendoring and re-applying a six-line patch (and the `crate-type`), and
security advisories against pyin need checking by hand, since cargo-deny no longer sees it as a
registry crate.

### R145: The iOS library links as one unit, and its budget is measured as payload

**Decision.** `scripts/build-xcframework.sh` builds with `[profile.ios]`: release (opt-level 3)
plus fat LTO and one codegen unit. The spec's "stripped static library <= 2 MB" (section 10) is
measured as the device library's *payload*: the summed sizes of the Mach-O sections an app can link
from it, read with rustc's `llvm-size -A` (`scripts/check-lib-size.sh`), leaving out what no app
ships: symbol tables, DWARF and Apple accelerator tables, the address-significance table, and the
`__bitcode` the prebuilt compiler_builtins embeds (Xcode 14 and later link no bitcode). The CI job
`lib-size` cross-builds the device library on Linux and fails over 2 MiB, and the XCFramework build
fails too. **Why.** Measured on the device slice at e27fcfa (rustc 1.97): without LTO the archive
carries every function of every dependency and of std whether reachable or not, payload 4.21 MiB
(and `strip -S -x` leaves ~10 MB on a Mac, ~19 MB with llvm-strip, mostly symbol names an app link
discards). With fat LTO, rustc drops what the exported UniFFI API can't reach before writing the
archive: payload 1.82 MiB, the UniFFI metadata and all 183 exported functions intact, and Swift
bindings generated from it byte-identical to the host build's. opt-level `s` would give 1.46 MiB
but the CLI's assess on the fixture took ~25% longer (0.28 s against 0.22 s on the Linux dev box,
same output), and latency is the scarcer budget on a phone. `panic = "abort"` is ruled out: UniFFI
turns a Rust panic into a Swift error by catching the unwind. Release keeps its defaults, so the
CLI, Python and test builds don't pay LTO's link time. **Cost if wrong.** The payload is an upper
bound on what an app links from the library, not the app's growth (the app linker still drops
unused compiler_builtins members and adds the Swift glue); if the 2 MB figure was meant as file
bytes on disk, it is not met. 1.82 MiB leaves ~0.18 MiB of headroom: opt-level `s` is the next lever
if a feature (SwiftF0, phone model) pushes past it.

### R146: The simulator slice is universal (arm64 + x86_64)

**Decision.** The XCFramework's simulator slice is one `lipo`-merged library of
`aarch64-apple-ios-sim` and `x86_64-apple-ios`, so apps that use the Swift package build for the
Simulator on Intel Macs and in Xcode configurations that still build x86_64 for it. The device
slice stays arm64 only. **Why.** Bendy had to exclude x86_64 from its Simulator builds to link
0.1.0. Both targets cross-build from Linux (lib-size proves the device one in CI), and the
bindings are generated from the arm64 simulator library as before. **Cost if wrong.** A third
Rust build in the XCFramework script (about a minute with LTO) and a simulator slice about twice
the size, which only Simulator builds download.

## Signal, shape and scoring

### R3: What "energy" measures

**Decision.** Frame energy is `10·log10(Σ w²x² / Σ w²)` over a 400-sample Hann window centred on
each 160-sample hop, floored at −100 dB. A full-scale sine reads −3.0 dB. **Why.** Dividing by the
window's energy makes the level independent of the window shape, so a full-scale sine reads the
familiar −3.0 dB; without it the reading is −4.3 dB. **Cost if wrong.** Absolute dB offsets differ
from other tools. Every use in tonekit is relative (thresholds are taken against the p10 frame
level), so the effect is small.

### R4: The turning point of a contour

**Decision.** `turning_point` is the position (0 to 1) of the interior minimum or maximum of the
3-frame-smoothed voiced semitone curve, reported only when it lies in (0.1, 0.9) and stands at
least 0.5 Chao units beyond both endpoints (if both a minimum and a maximum qualify, the larger
excursion). `curvature` stays the quadratic coefficient of a least-squares fit. **Why.** The spec
says "interior min/max only". The quadratic's vertex, which the first plan used, sits at 0.366 for a
[2, 1, 4] dip, where the lowest point is at the middle. **Cost if wrong.** Turning-point advice
shifts slightly; it is easy to swap.

### R5: A register with nothing to learn from

**Decision.** `cold_register` on empty input returns floor 90 Hz, median 150 Hz, ceiling 250 Hz
(as semitones re 55 Hz) with `n_syllables` 0; `merge_register` with nothing to merge returns the
register as it was (R38 sharpens what counts). **Why.** This is only reachable when nothing is
voiced, where shapes are unmeasured anyway. **Cost if wrong.** None observable.

### R7: The creak test compares like with like

**Decision.** In the pack crate's test that a creaky gap is not penalised, the clean baseline is
judged in the same context (final position, preceding tone 1) as the creaky shape. **Why.** The
first version compared a clean shape in a default context with a creaky one in a final context,
which is not a comparison of creak. **Cost if wrong.** None.

### R8: How the tests speak tones

**Decision.** Tests that need spoken tones use one convention: tone 1 is [5, 5], tone 2 is [3, 5],
tone 4 is [5, 1], and tone 3 is [2, 1] when not phrase-final and the full dip [2, 1, 4] when
phrase-final. **Why.** The spec realises a non-final third tone as a half third; a test that spoke a
full dip in the middle of a phrase would be testing the wrong thing. **Cost if wrong.** None: the
intent of the tests (tone-minimal discrimination) is unchanged.

### R9: Thresholds in the end-to-end test

**Decision.** The facade's correct-versus-wrong test analyses with a warm register and asserts
correct overall > 0.6, wrong overall < 0.3 and a gap above 0.4. **Why.** With the seed calibration
`p_correct` cannot exceed `1 / (1 + prior_target)`, so the original "> 0.7" was unreachable for a
tone-4 target; fitting the calibration in P1 stretches the range. **Cost if wrong.** A weaker P0
unit test. The gate uses leave-one-pair-out thresholds, so it is unaffected.

### R12: Every number crossing JSON is finite

**Decision.** All log-likelihoods, log-likelihood ratios and posteriors that leave the library are
finite: log values are clamped to −1.0e6 and NaN or infinity is never emitted. **Why.** `serde_json`
writes a non-finite float as `null`, which then fails to deserialise on the other side. **Cost if
wrong.** A clamp that hides a true −∞, visible as −1e6 in the output.

### R14: How loud the test-voice noise is

**Decision.** The synthetic test voice adds Gaussian noise with σ equal to 0.1 (or 0.05) of the
peak of its harmonic layer, before normalising. **Why.** The wording "amplitude 0.1/0.05 of the
voiced peak" was ambiguous; only the relative levels matter to the tests that use it. **Cost if
wrong.** Whisper and creak noise are about 1.8 times louder than a nominal-peak reading would
give; the tests re-tune trivially.

### R19: What `overall` means

**Decision.** `overall` is the minimum `p_correct` over the syllables that were measured or that
carry a confusion-set hit, and is `None` only when no syllable has either. A whispered syllable
that hits the confusion set therefore counts as a miss. **Why.** "Tone not checked" is reserved for
syllables with no tone evidence at all. A confusion hit on a whispered syllable is still a miss, as
in a transcript-plus-confusion-set check. **Cost if wrong.** A whispered utterance with a hit
fails where the older rule said "not checked"; that is the intended product behaviour.

### R23: How tight a shape match can be

**Decision.** Tests on shapes extracted from audio allow about 0.15 Chao units of contour jitter on
steep tones, and the time-stretch invariance test scales its bound with the slope of the contour
(about 0.036 × slope per unit of time). Hand-built shapes in tests are exact. **Why.** On a 10 ms
frame grid a 5→1 fall cannot hold ±0.1 under a 10% time stretch (it moves by 0.144); a 2→1→4 dip
moves by 0.217. The gap is a sampling limit, not a bug. **Cost if wrong.** A looser invariant than
originally written.

### R24: pYIN's pitch is aligned to the frame grid

**Decision.** `Pyin::track` advances the signal by 200 samples (drops the first 200, zero-appends
200) before running pYIN, which leaves at most about ±0.3 frame of residual lag over 80 to 300 Hz.
The documentation's claims about alignment were corrected to match. **Why.** The YIN template is
the first 512 samples of the 1024-sample frame, so pitch lagged about 1.3 frames (13 ms) behind
the energy track, which is exactly centred; the contract is that frame *i* is centred on sample
*i*·160. **Cost if wrong.** About ±3 ms of misalignment at the extremes of pitch.

### R25: Contour windows at the ends of the voiced part

**Decision.** The windows that read a contour's ends narrow to one frame at each end of the voiced
part, instead of a ±5% window clipped on one side. **Why.** It is unbiased on slopes. **Cost if
wrong.** Onset and offset readings are noisier on real pYIN edges; revisit when calibration is
fitted on real recordings, where it would show as wider calibrated σ.

### R26: Very short syllables are compared on onset and offset only

**Decision.** Under the `TooShort` issue, shape deltas are limited to the start and end terms; no
turning-point or range advice. **Why.** The spec (§12) says onset and offset only, and advice must
not come from a contour the scorer does not trust. **Cost if wrong.** Less feedback on very short
syllables.

### R37: The margin is measured against the same null as the posterior

**Decision.** `margin_llr` is the intended reading's log-likelihood ratio minus the larger of the
best other candidate's and `null_llr + null_bias`. **Why.** The raw null (the best free tone at
every nucleus) is at least as good as any candidate by construction, so the spec's first definition
made the margin zero or negative even for correct readings. Using the biased null, which the
posterior softmax already uses, puts both on one scale. **Cost if wrong.** The margin shifts by a
constant (`null_bias`); rank is unaffected.

### R38: What updates the register

**Decision.** `register_update` merges only syllables that were actually measured, with `u` equal to
their count. If `u` is 0 the given register comes back unchanged (its `n_syllables` is not
incremented), and a cold start returns the fallback register with `n_syllables` 0. Apps persist a
register only when `n_syllables > 0`. **Why.** Whispered or silent casts must not advance the
cold-start counter. **Cost if wrong.** Warm-up takes a few more voiced casts.

### R60: A pitch the signal repeats at half the period of is doubled

**Decision.** Before octave repair, every voiced frame's pitch is doubled when the 512 samples
around it repeat at half the tracked period at least as well as at the period itself: the
normalised square-difference function at half the period, best over integer lags within 2 samples,
is at least 0.5 and at least the full period's minus 0.05; and twice the pitch is within pYIN's
600 Hz ceiling. It applies to pYIN and external tracks alike (`repair_subharmonics`, then
`repair_octaves`). **Why.** pYIN carries its pitch across a short unvoiced stretch, so when a tone 4
ending at the floor runs into a tone 1 an octave higher it can track the whole tone 1 on the
subharmonic (a 110-260 Hz speaker's tone 1 read at 129.7 Hz, graded 0.000). Every frame of that run
agrees with its neighbours, so run-local octave repair (R32) cannot see it; the signal can. **Cost if
wrong.** A voice with most of its energy in even harmonics could be doubled; a second harmonic at
twice the first's amplitude repeats at 0.6 against 1.0, well clear of the rule. About ten
512-sample lags per voiced frame. Applying it to external tracks is deliberate (fix round 1): the
check reads the signal, not the tracker, and any tracker can lock onto half the pitch for a whole
syllable (`an_external_track_locked_on_the_subharmonic_is_doubled`); an external model whose
estimates are better than this check would be overruled where the signal repeats at half its
period. It can change frames in runs of any length, so spec §12's "runs under 5 frames untouched"
now holds for octave repair only.

### R105: pYIN repairs: recovered islands and dropped creak

**Decision.** A pitch is recovered for islands of loud, vowel-like, clearly periodic speech that
pYIN left unvoiced (NSDF at least 0.6, 70-500 Hz, at least 3 frames, clear of pYIN's own pitch), and
pYIN pitches under 70 Hz at which the signal repeats worse than NSDF 0.5 (creak, or noise at the
floor) are dropped. External tracks are not touched. **Why.** pYIN's HMM drops whole quiet syllables
and tracks noise at 50 to 65 Hz. **Cost if wrong.** A speaker whose modal voice goes below 70 Hz and
is aperiodic loses those frames.

### R106: Registers read speech frames only

**Decision.** The cold-start register and `voiced_st` (what `register_update` and the rolling
registers read) count only the voiced frames that are speech. **Why.** Even after R105, 10% of
voiced frames were not speech, and in 30 of 214 clips they pulled the floor down by more than 1 st
(24 st at most). **Cost if wrong.** The fixture moved by 5e-3 st. A clip with no speech frame gets
the fixed fallback register.

### R108: A creaky tail is evidence for the tone

**Decision.** A pitched syllable whose last pitched frame is followed by at least 5 frames (50 ms)
of unpitched vowel-like speech is flagged `CreakyTail`, unless that run goes on into the next
syllable's pitch or anchor (a dropout at the join). The calibration's `creaky_tail` table (`ln
P(tail|tone,place)`) is then added to every tone's log-likelihood; without a tail nothing is added.
**Why.** In the calibration speakers' correct readings under this rule, a tail follows phrase-final
tone 4 in 17 of 29, tone 3 in 8 of 25, tone 2 in 4 of 21 and tone 1 in 1 of 20; elsewhere tone 4 in
9 of 48, nearly all from the non-native speaker. The native speaker's creaky tone 4s measure as
level-high, and the tail is the evidence that remains. **Cost if wrong.** Two speakers. A speaker
who creaks on every syllable shifts toward tones 3 and 4, and breath or whisper after a syllable
reads as a tail. A 30 ms rule made the fluent sweep test grade 4-1-3 as 4-2-3 too well, hence 50 ms
and no join. The spec reserves `ToneShape.phonation` behind a `phonation` capability, where this may
move.

### R111: A rolling register follows the learner

**Decision.** tonekit has a rolling register (`RollingRegister`, `tonekit::roll_register`, Swift
`rollRegister`, Python `roll_register`) that an app carries between utterances. It pools each graded
utterance's speech-only voiced semitones (R106) in 0.1 st bins (540, from -6 st). An utterance
counts as its voiced seconds, capped at `-H·log2(1-max_share)`; older evidence decays with half-life
H in seconds of voiced speech, and the clock runs on counted speech. Floor, median and ceiling are
the pool's weighted p5, p50 and p95, widened by `2 st·(1-n/30)` while cold, at least 4 st wide. The
default is H = 30 s and max_share = 0.03 (1.32 s); the calibration's optional `rolling_register`
sets them (both keys required when present), and so can a per-call override. With no decay and no
cap it is R107's pooling, and `register_update` is unchanged. `tkh eval --register-from rolling` is
causal: the drill first, then reading order from `sessions/<CODE>.json`, each clip graded with the
register of earlier clips only. **Why.** Learners drift: they often start higher and more variable
and settle (DJ). A 30 s half-life follows a simulated 3 st settle to 0.36 st within 150 phrases,
where pooling stays 1.8 st off and the drill 5.7 st. On the calibration corpus causal rolling ranks
gate pairs 0.700, against 0.625 for the drill and 0.725 for non-causal pooling (0.762, 0.688 and
0.738 after R119). Shorter half-lives followed tone content and ranked worse. A 3% share keeps one
shout or creaky run within about 1 st of a full register's ceiling or floor. **Cost if wrong.** The
half-life is chosen on synthetic drift and two single-session speakers; it is a calibration field,
refitted without code. Until the pool holds about a half-life of speech, one odd take can hold more
than 5% of it. The persisted register grows from 4 numbers to 4 + 540, a histogram of the user's
pitch kept on the device (spec §11.3; R120 is the four-number alternative).

### R120: A lite rolling register keeps four numbers

**Decision.** Beside the full rolling register, `roll_register_lite` (Swift `rollRegisterLite`,
Python `roll_register_lite`, `tkh eval --register-from rolling-lite`) rolls a plain `Register` under
the same parameters: each utterance moves floor, median and ceiling `w` of the way to its own p5,
p50 and p95, where `w` is the larger of `u/(n+u)` and `1-2^(-counted/H)`, at most 0.5, and `counted`
is its voiced seconds capped as in R111. Once `u/(n+u)` falls below `max_share` (after about
`u/max_share` syllables, some 100 for three-syllable phrases), no utterance moves a number more than
max_share of the way, and once the decay term is the larger an older utterance halves in weight
after H seconds of newer speech; before that, and always with no decay or cap, it is
`register_update`'s merge. A stored register `analyze` would refuse is started afresh. **Why.** DJ:
the full register's 540-bin histogram is fine on Bendy (the user's own data), but other applications
may want only the 4 numbers. The lite form tracks the simulated learner (0.28 st off after settling,
against 0.71 for today's merge). On the calibration corpus it ranks gate pairs 0.713 against the
full register's 0.762, with CA/WA 0.450/0.275 against 0.450/0.300. **Cost if wrong.** It averages
per-utterance percentiles, so it is narrower than the pooled register (about 1 st on the calibration
corpus) and short utterances narrow it more. Its outlier bound is weaker: one far-off utterance
moves all three numbers by up to max_share of its distance (a 5 s shout an octave up moved floor,
median and ceiling 0.3 to 0.4 st, where the pool's ceiling moved 1 st and its median 0.1). While
cold one utterance can move it half way.

### R137: A cold register is graded with the take's own range blended in

**Decision.** When the caller gives a register that is still cold (fewer than 30 syllables), the
syllables are graded, and `explain`'s pitch trace drawn, against that register moved toward the
take's own p5, p50 and p95 (speech-only voiced frames, R106) by `w = u/(n+u) · (1 − n/30)`, `n`
the register's syllables and `u` the take's nuclei, at least 4 st wide
(`tonalkit_shape::grading_register`, `tonalkit::grading_register`). A warm register is used as
given, and so is a cold start (R38). `Analysis.register` stays what the caller gave, so
`register_update` and the rolling registers (R111, R120) learn from the take once. **Why.** A
one-syllable first take sets the register on its own: a lone tone 1 leaves a 4 st band around one
pitch, and every later take is graded against it until the merge catches up. On the fluent synthetic
voices (`first_take.rs`, `first_take_sweep`), a three-syllable second take after a lone tone 1
graded 0.333 on average (0.809 warm, 0.751 from a cold start) with 36 of 99 wrong tones graded too
well; now 0.783 and 9. Over the four single-tone first takes, wrong tones heard at 0.6 or more fell
from 52 to 3 (`register_update`; the same with the rolling register). Blending toward the take's
cold-start register (with its 2 st margins) instead of its raw percentiles, and the merge's own
`min(0.5, u/(n+u))` weight, both did worse; the fade makes the pull continuous at 30 syllables.
`tkh eval --register-from rolling` stays causal: a clip uses earlier clips and its own audio, as
a cold start always has. **Cost if wrong.** A good cold register (a proper drill) is pulled toward
whatever the take spans, so a take said all high or all low is partly normalised to itself until
the register warms. After a lone tone 4, wrong tones graded at 0.5 or more rose from 7 to 11 of 99
(none reaches 0.6, against 2 before). The weights are chosen on synthetic voices; real speech is
`tkh eval`'s to judge.

## Decoding

### R27: Nuclei look at periodicity, and pauses are boundaries

**Decision.** A syllable nucleus counts as voiced when any frame within ±2 of its energy peak has
`hz.is_some()` (periodicity), not when `voiced_p ≥ 0.5`. Candidate boundaries also include the
crossings of the speech threshold (interior pauses). When there are too many, the cap keeps them in
this order: edges, inter-nucleus minima, threshold crossings, voicing edges, interior minima.
**Why.** Real pYIN leaves accurate pitch on frames whose confidence is 0.24 to 0.62 (a fast
falling [5, 1] syllable), so a confidence test lost whole syllables. The decoder can only place a
syllable on a candidate boundary, so a missed edge cannot be recovered downstream. **Cost if
wrong.** More spurious nuclei on noisy periodic non-speech such as café noise with music, bounded
by the cap.

### R28: Pause edges come from raw frame levels

**Decision.** The pause tier of boundaries uses crossings of the raw frame dB against the speech
threshold (the signal `speech_region` uses), not the smoothed dB. `boundaries_with` takes explicit
segmentation parameters and `boundaries` delegates with the defaults. **Why.** The 5-frame smoothing
smeared edges 2 to 3 frames into 6-frame gaps, and de-duplication then dropped real edges. **Cost
if wrong.** Raw crossings can flicker on noisy input; de-duplication and the cap bound it.

### R30: The pack crate exports its log-sum-exp

**Decision.** `tonekit-pack` exports `logsumexp` (with a unit test) and the decoder uses it rather
than a private copy. **Why.** One numerically stable implementation shared by scoring and decoding.
**Cost if wrong.** None.

### R32: A voiced frame is a frame with a pitch

**Decision.** A voiced frame is `hz.is_some()` everywhere: shape extraction, `voiced_semitones`,
register estimation and octave repair. `voiced_p` stays a confidence weight. Octave repair takes its
neighbour median only within the frame's own voiced run (contiguous voiced frames, bridging gaps of
up to 2), and leaves runs of fewer than 5 voiced frames alone. **Why.** pYIN's own voicing decision
is the pitch track's ground truth, and R27 already relies on it for nuclei. A median taken across
syllables let a legitimate 4→1 jump between syllables anchor a wrong correction and missed a clean
octave error. **Cost if wrong.** Noisy periodic frames enter contours; octave repair and the pack's
σ absorb isolated ones.

### R33: Closed-set decoding cannot hide a nucleus

**Decision.** (1) A closed-set syllable edge must contain exactly one nucleus. (2) A gap edge that
covers a nucleus pays `insertion_llr` (seed −2.0) on top of the per-frame filler. (3) If no strict
path exists and the analysis has at least one nucleus, a relaxed pass allows at most one nucleus
per syllable, and a nucleus-less syllable scores `unvoiced_syllable_llr` and is reported as
`Partial { [Unvoiced] }`, so it counts toward `overall` as a likely miss. (4) The all-`NotMeasured`
fallback ("tone not checked") is reserved for utterances with zero nuclei. **Why.** "Not checked"
must mean "no voiced speech", never "the wrong tone was hidden by the segmentation". **Cost if
wrong.** A dropped or merged syllable in voiced speech reads as a miss instead of "not checked";
that is the intended gate behaviour. R50 changes where the evidence comes from, not these rules.

### R34: Boundary voicing edges follow pitch, not confidence

**Decision.** Boundary candidates at voicing edges sit at `hz.is_some()` transitions rather than
where `voiced_p` crosses 0.5. **Why.** R32 says "everywhere", and `voiced_p` flicker otherwise cut
boundaries inside syllables. **Cost if wrong.** One hunk in `boundaries.rs`; the segment tests do
not change.

### R35: How R33 is applied at the edges

**Decision.** `insertion_llr` is charged per uncovered nucleus, leading and trailing ones included.
When there is no path at all but nuclei exist, all K syllables are `Partial { [Unvoiced] }`.
"Fewer than 5 voiced frames" is the definition of a short run in R32. The spec's "whisper" row
means "no nucleus in the speech region". **Why.** Each follows the intent of R33 and R32. **Cost if
wrong.** Small, and visible in spec §7.2 and §12.

### R36: Hesitations lose to the null competitor (open)

**Decision.** With `insertion_llr` −2 and `null_bias` −2, a hesitation ("嗯") before a spell loses
to the null competitor (posterior about 0.05 against 0.95). P0 grading uses `overall` and the
intended reading's rank among the candidates, not the null posterior, so this is left as it is; P1
fits `insertion_llr` and `null_bias` on hesitation clips and re-measures after R50. **Why.** The
seeds are unfitted, and fitting them on synthetic audio is not allowed (spec §9). **Cost if wrong.**
Consumers that read the candidate posterior in P0 see hesitations as "something else".

### R39: Optional request fields

**Decision.** `AssessRequest` fields `distractors`, `external` and `compare_accents` default when
omitted (`#[serde(default)]`). **Why.** JSON callers (the CLI, Python) should not have to send empty
lists. **Cost if wrong.** None.

### R50: Syllable tone evidence does not depend on the candidate

**Decision.** Each nucleus's shape is extracted once, on its own tone-bearing unit (TBU) span (the
nearest boundaries around the nucleus, with the voiced part restricted to the nucleus's own voiced
run), and the closed-set decoder scores a syllable segment containing nucleus *n* with the
likelihood ratio of that one shape against the candidate's target and context. Boundary pairs keep
only the duration prior and the filler, insertion and null accounting. The open lattice uses the
same per-nucleus shapes. This replaces extracting a shape per candidate on the boundary pair the
search chose for it (amending spec §7.2 and the scoring of R33). **Why.** The spec grades the tone the speaker
produced. When each candidate chose its own span, a wrong target could pick a span reaching into the
gap (pYIN reports "voiced" frames next to syllable edges, even in digital silence), bend the contour
and score as high as the correct reading: intended "4 2 3" on a spoken 4-1-3 scored 0.795 on the
middle syllable against 0.734 for the correct reading. Shared evidence also makes the closed-set
and lattice results identical. **Cost if wrong.** A mis-segmented boundary can no longer be absorbed
per candidate, so segmentation errors surface as tone errors, bounded by R33's one-nucleus-per-
syllable anchoring. A substitution sweep in CI measures it. R55 says which span a syllable then
reports.

### R51: R47 and R48 stand after R50

**Decision.** Keep the R47 mixture and the R48 direction-with-margin tests, re-measure both on the
corrected decoder with the shipped pack and the earlier pack, and require the committed tests to
hold. **Why.** Much of R47's motivation was the span-shopping defect of R50. **Cost if wrong.**
Non-final tone 3 is slightly lenient to full dips, as before.

### R55: A syllable reports where its tone was measured

**Decision.** After R50, `SyllableFit.span` is the nucleus's TBU span, the stretch the tone evidence
was measured on, and not the boundary pair the decoder chose. The closed-set spans therefore equal
the lattice spans. **Why.** The boundary pair is now chosen by the duration prior and the filler
accounting alone, so it drifts into the gaps between syllables; consumers such as the harness
perturbations and Bendy's highlighting need to know where the syllable's tone is. **Cost if wrong.**
A consumer that wants the decoder's segmentation for a duration display loses it; nothing uses it
yet.

### R56: The CI substitution sweep runs on a warm register

**Decision.** The sweep asserts on a warm register, which is the condition of gate S1 (R46). On a
cold register a tone 2 target on a spoken tone 1 scores 0.63 to 0.67 (5 of the sweep's 54 cases per
condition reach 0.5), always below the spoken tone's 0.70 to 0.72; that compression is left to the
P1 calibration of the temperature and β on the owner's data, not treated as a decoder defect.
**Why.** The seeds are unfitted, and fitting them on synthetic audio is not allowed (spec §9).
**Cost if wrong.** Bendy's first-session feedback, given on a cold register, is lenient on tones 1
and 2 until the register warms at 30 syllables.

### R58: Every long voiced run holds a nucleus; a pitch break makes two syllables

**Decision.** A long voiced run (at least 5 voiced frames, gaps of up to 2 bridged: R32, R35) inside
the speech region with no energy peak adds a nucleus candidate at its highest smoothed level, unless
some frame within 2 of that is more than `dip_db` louder (the flank of a louder unvoiced peak). A
candidate within 2 frames outside a long run moves onto the run's nearest frame. Consecutive long
runs form one *syllable run* unless the pitch moves 3 semitones or more across the gap between them
(from the last voiced frame before it to the first after it). Two candidates in different syllable
runs merge only when they are closer than `min_nucleus_gap`, never on a shallow valley alone. Inside
a gap of one syllable run whose frames are all speech, boundary rules 4 (voicing edges) and 5
(interior minima) add nothing, and a nucleus's voiced part is its whole syllable run, not only its
own long run (amending R50): the gap is filled and weighted like any unvoiced frame inside a run, so
the pack's `unvoiced_ok` region for tone 3 (0.3 to 0.8) can excuse it. One definition of a voiced
run (`voiced_runs`, `MIN_RUN_FRAMES`) and of a syllable run (`syllable_runs`, `PITCH_BREAK_ST`) in
`tonekit-core` serves octave repair, nuclei, boundaries and shape extraction. **Why.** Fluent speech
joins syllables with no dip in level; where the voice moves fast from one tone to the next, pYIN
loses the pitch for a few frames, and that pitch break (6 to 15 semitones at the sweep's tone 4 into
tone 1, tone 3 into tone 4 and tone 2 into tone 3 joins) is then the only sign of the join. Under
R50 a run without a nucleus is evidence nobody measures. On the fluent sweep at 0 dB every clip was
one nucleus; now only joins with no pitch break are missed (R62). The pitch-break condition was added
in fix round 1: splitting at any gap of 3 or more frames made a creaky phrase-final tone 3 (pYIN
losing the pitch at its bottom while the level barely moves) two nuclei, and the closed-set decoder
spent the extra one as an insertion that let a wrong tone outrank the spoken one (`creak.rs`, 72
clips at dips of 0 to 1.5 dB: 72 split, a wrong tone at up to 0.860); and a nucleus inside the
dropout had a TBU with no voiced frame, an all-0.500 tie (on main too). Now all 72 rank the spoken
tone first, with no wrong tone above 0.184. **Cost if wrong.** The threshold is in absolute
semitones: a speaker with a narrow range (under about 6 semitones) moves less than 3 across a 2-Chao
join (tone 1 into tone 2), so such a join is one syllable run, and at a flat level with a pYIN
dropout but no dip it is not split. A creaky dropout that the pitch comes back from 3 semitones or
more away (a creak spanning the bottom and part of the rise of a wide speaker's tone 3) still
splits, as does any creak with a level dip over 2 dB (the energy rule, as on main). Two voiced
stretches in one TBU that the pitch is continuous across are measured as one contour.

### R59: Between nuclei on a level, the boundary is the pitch break

**Decision.** When two adjacent nuclei lie in different syllable runs (R58) and the smoothed level
between them dips by no more than `dip_db`, their inter-nucleus boundary candidates are the pitch
break's edges (the frame after the first run's last voiced frame, and the second run's first voiced
frame) instead of the level's minimum. **Why.** The minimum of a flat level is noise, and as a TBU
edge (R50) it cut a syllable's own voiced run short. **Cost if wrong.** None seen: with a real dip
(any gapped speech) the minimum stands as before, and the fixture did not move.

### R61: A coarticulated join is transition, not tone

**Decision.** At a TBU edge where the voice runs on (the 3 frames on either side of the edge, frames
`edge − 3 .. edge + 3`, are all above the quiet level by half the speech margin, 5 dB) and the pitch
runs on (the 3 frames before the edge and the frame at it are all voiced), the 3 frames (30 ms) beside
the edge, at most a quarter of the TBU, are left out of the nucleus's voiced part, and `TooShort` is
judged on what is left. The reported span (R55) is unchanged. **Why.** In fluent speech the boundary
sits at the join, in the middle of the pitch's glide from one tone to the next: a tone 2 after a tone
1 started at Chao 4.3 instead of 3 and graded as tone 1 at 0.62 to 0.68. Pauses, consonants, the
speech region's edges and pitch breaks are not joins, so gapped speech is untouched. Half the speech
margin, not the full one, because in a noisy room (20 dB SNR) a 12 dB dip between two voiced
syllables falls below the speech threshold while the pitch glides straight through it. Requiring the
pitch on both sides keeps pYIN's dropouts inside a fast falling tone 4 from being trimmed as joins.
Three pitched frames before the edge, not one (fix round 1): a voiceless consonant before a vowel is
loud enough to be at voice level, and pYIN's 64 ms window puts the vowel's pitch on the consonant's
last frame or two, so the one-frame test trimmed vowel onsets after consonants; in the P0 sweep's
"30 ms gap + 40 ms onset, 25 dB SNR" condition 2-4-1's tone 2 and tone 1 onsets were trimmed and the
worst wrong grade rose from 0.221 to 0.336 (the tone 2 graded as a tone 1). It is 0.221 again, and no
voiced join in the fluent sweep changed. **Cost if wrong.** Real carryover from the previous tone
lasts longer than 30 ms, so onsets keep some of it; at a join a tone's own first or last 30 ms is not
measured, which P1's calibration on real speech absorbs; a join whose pitch pYIN loses for a frame
within 3 before the edge is not trimmed. A fully voiced syllable of 110 to 130 ms joined at both
edges can fall under the 80 ms `TooShort` floor and lose its contour's interior as evidence (the R1
review measured 2 of 69 TBUs at 8 syllables/s against 1 untrimmed, and recommended judging it on the
untrimmed run; fix round 1's binding instruction keeps the trimmed run, where the contour is measured).

### R62: The fluent sweep's known gaps

**Decision.** The CI fluent sweep (`fluent_sweep.rs`) asserts three conditions (5 syllables/s with
no dip; 5/s with a 6 dB dip; 6/s with a 3 dB dip at 25 dB SNR) for four speakers and the six
substitution-sweep readings. Six named gaps are held to less, not to nothing. At 0 dB, 1-2-3, 4-1-2
and 2-4-1 (every speaker) and 4-1-3 (the 110-260 Hz speaker) may missegment, but one that segments
into three nuclei must pass in full. At 6/s, that speaker's 2-3-4 and 3-4-1 must segment and rank the
spoken tone first, but a wrong tone may reach 0.5. In every gap clip no wrong tone may reach the
pack's heard threshold (0.6) unless it is one of five named ones (`HEARD`, all in missegmented 0 dB
clips). A gap or a named exception that stops happening is reported. A report-only matrix covers 4
to 6 syllables/s, 0 to 12 dB, 30 or 60 ms glides, a fricative onset and 20 dB SNR. **Why.** With no
level dip and the pitch tracked straight through (a 2-Chao glide from tone 1 to tone 2, or tones 2
and 4 meeting at the ceiling), no energy or periodicity cue separates the syllables. Finding them
needs a pitch-landmark cue, which the design (R27, R32, R33, R50) does not have and which is a design
decision, not a fix. The 6/s gaps are a 15-semitone fall in about 150 ms, faster than the measured
human maximum speed of pitch change: pYIN loses its ends and the middle fits tone 3 too (3-4-1's
wrong tone 3 reaches 0.598, 0.002 under the heard threshold). **Cost if wrong.** A missegmented clip
has two nuclei for three syllables. The closed-set decoder leaves one syllable without a nucleus, on
the 0.047 floor (R33: `unvoiced_syllable_llr`, `Partial { [Unvoiced] }`), so the clip's `overall`
is 0.047 for the spoken reading and for every wrong one alike: a native speaker who runs a tone 1
into a tone 2, or a tone 2 into a tone 4, with no consonant and no dip fails the cast. The merged
nucleus mostly shows one tone, and the decoder puts it on whichever syllable that tone suits, so a
wrong tone there grades as heard: in the CI sweep five substitutions reach 0.65 to 0.75 (the
180-330 Hz speaker's 4-1-2 graded as 4-1-1 at 0.754 against the spoken tone's 0.597, and 1-2-3 as
1-1-3 at 0.739 against 0.626; 2-4-1 as 2-4-4 or 2-4-3 at 0.654 to 0.687). In the report-only matrix
after fix round 1, with no dip 243 of 432 clips missegment and 1,174 of 3,888 substitutions grade too
well, 1,145 of them above the spoken tone and 72 at or above 0.6. With any dip (3 to 12 dB) 6 of
1,296 clips missegment (all the 110-260 Hz speaker's 3-4-1 at 6 syllables/s with a fricative onset)
and 43 of 11,664 substitutions grade too well, 18 of them above the spoken tone (all in those 6
clips) and none at 0.6. Most syllables start with a consonant, which gives a dip or a pitch break,
but zero-initial syllables (爱, 安, 二, 饿), y and w syllables whose glide is just the vowel (一 yī,
五 wǔ, 鱼 yú) and sonorant initials are common, and a glottal onset is optional in fluent speech.
Synthetic 一 + measure word + noun phrases reach the floor exactly where such a voiced join has no
dip and no pitch break (一条鱼, 一辆车 and 一个人 at 0 dB: 48 of 384 clips, the same on main;
`fluent_phrases.rs`).

### R102: A count stage places syllables the nuclei miss

**Decision.** The analysis carries a sonority track (`Analysis.sonority`: per frame, the share of
energy between 150 Hz and 2 kHz). When the nuclei cannot place the card's syllables, the decoder
runs the strict and then the relaxed pass again over the nuclei plus extra candidates: unpitched,
vowel-like energy peaks, and a second syllable where a voiced run's spectrum changes. An extra
candidate no syllable covers costs no insertion. The "no nucleus" issue, formerly `Unvoiced`, is the
new variant `NoNucleus`; `Unvoiced` still parses, and the harness reads a legacy `Partial
[Unvoiced]` as a fallback. **Why.** On the calibration corpus 48 of 240 gate syllables had speech
energy but no pitched nucleus, and were scored at a flat prior. **Cost if wrong.** An extra
candidate could place a syllable on a breath. They are used only when the nuclei fail, and
fricatives (sonority under 0.2) never qualify.

### R132: A pitch landmark splits a joined run

**Decision.** In the count stage (R102), a long voiced run holding one nucleus whose spectrum does
not change may split where the pitch turns: the frame where the mean slope over 4 frames either
side changes most, by at least 0.10 semitones per frame (10 st/s), at a local maximum of that
change, with both parts at least 100 ms and the landmark not on the nucleus's own frame. Pitch gaps
of up to 2 frames inside the run are bridged first. The spectral split (R102) still wins where it
fires. The landmark comes from the pitch alone, never from a target (R50). **Why.** R62 names the
missing cue: syllables joined with no dip and no pitch break (tone 2 into tone 4 at the ceiling,
tone 1 gliding into tone 2) hold one nucleus, so one syllable had none and the clip went unscored
(R104). The 100 ms part keeps tone 3's own dip from splitting it (a first cut at 60 ms did, and
graded wrong tones at 0.8 in the CI sweep), and the bridge matters because pYIN drops a frame or two
exactly at the turn. On `fluent_phrases.rs` clips on the missing-syllable floor fall from 48 to 21
of 384; in the full fluent matrix with no dip, substitutions graded too well fall from 1,201 to 505
of 3,888 and those ranked above the spoken tone from 1,113 to 404; dip conditions are unchanged. The CI sweep's five named exceptions (wrong tones heard in merged
0 dB clips) no longer happen and are struck from its list. **Cost if wrong.** Clips that were unscored are now graded, and some grade a wrong tone confidently:
with no dip, wrong tones at or above the heard threshold rose from 72 to 86 of 3,888. Those more than 0.05 above the spoken tone fell from 54 to 47; the
rest sit close to it (2-4-1 graded as 2-3-1 is the commonest). A landmark can also fall inside one
long contour tone whose part is over 100 ms. Not yet measured on real speech.

### R103: Unpitched syllables are scored on calibrated evidence, or not at all

**Decision.** An unpitched syllable the count stage places is scored on the calibration's
`unpitched` evidence (`ln P(unpitched|tone)`, at the end of a phrase and elsewhere) and reported
`Partial [Unpitched]`. Without that evidence (the compiled-in default, a calibration with no
`unpitched` section, or a place whose table rates every tone alike, R119) it is `NotMeasured {
Unpitched }` and `overall` is None, as for a missed syllable (R104). In the fit, a place with fewer
than 10 unpitched syllables gets the pooled rate for every tone. Isolated syllables and clips with
no pitched nucleus never reach this rule (no decode stage runs without a nucleus): they are
`NotMeasured { Unvoiced }`. **Why.** Creak is named as a tone-3 cue, but the calibration speakers'
correct readings barely show it: 3 unpitched of 98 phrase-final syllables and 3 of 150 elsewhere. At
the end of a phrase what there is favours tone 4, as creaky tails do (R108). Both places were
pooled, so the shipped table rates every tone alike and scores no syllable (R119). **Cost if
wrong.** Until a fit has enough unpitched syllables, a creaky syllable is never credited and its
clip is unscored. Breath or whisper (aperiodic, vowel-like, at speech level) reads as creak and can
be placed as an unpitched syllable.

### R104: A syllable with no nucleus leaves the clip unscored

**Decision.** An assessment with a `NotMeasured { NoNucleus }` syllable and no confusion hit on it
has `overall` None: the clip is not scored, and is a reject at every threshold. **Why.** A prior is
not evidence about the tone. **Cost if wrong.** Correct clips that a missed syllable used to pass at
the fallback probability (two on the calibration corpus) are now rejects.

### R119: A table that rates every tone alike is no evidence

**Decision.** Where a place's `unpitched` values all lie within 1e-9 of each other (a pooled place),
the table is treated as absent at that place: the syllable is `NotMeasured { Unpitched }` and the
clip's `overall` None, as with no table (R103, R104). A place whose values differ still scores.
**Why.** DJ: a table that does not tell the tones apart is not evidence. It gives every tone LLR 0
and p_correct 0.5, and as `Partial` that 0.5 decided the overall of 6 calibration clips, one of them
an accepted tone-error clip. The shipped table is pooled at both places. On the calibration corpus
(drill register) wrong-accept fell from 0.175 to 0.100 and rank rose from 0.625 to 0.688, with
correct-accept 0.500 to 0.475. **Cost if wrong.** Unscored gate clips rose from 5 to 16 (4 correct,
7 tone-error), each a reject. No creaky syllable is credited until a fit has at least 10 unpitched
syllables at its place.

## Packs and calibration

### R16: The seed pack is audited at P1

**Decision.** `cmn.toml` is verbatim from the approved spec (§6.2); the owner's audit of its seed
values moves to the calibrated pack in P1. **Why.** The values are citation tone letters and accent
realisations, not fitted numbers, and the spec was approved with them. **Cost if wrong.** A
seed-value error surfaces in P0 gate diagnostics instead of at audit.

### R17: Pack provenance files

**Decision.** A pack's `PROVENANCE.toml` has a top-level `artifact` (one path) or `artifacts` (a
list of paths) and a `note`, plus optional `[[source]]` tables (`id`, `use`) and `[[signoff]]`
tables (`id`, `by`, `date`, `note`). A file with no `[[source]]` has zero sources. Paths are
relative to the repository root. **Why.** One format shared by the pack loader and the checker
(`tkh provenance`); a pack has more than one data file, so a single `artifact` was not enough.
**Cost if wrong.** A format mismatch caught at the check.

### R20: The provenance check is strict

**Decision.** A provenance file has exactly the keys `artifact` or `artifacts`, `note`, `source`
and `signoff`; `note` and each artifact are non-empty strings; each signoff needs a non-empty `by`.
`tkh provenance --packs-root DIR` fails if any pack directory lacks a `PROVENANCE.toml`, if an
artifact does not exist or lies outside its pack directory, or if any `*.toml` or `*.json` file in
the pack directory (other than `PROVENANCE.toml`) is not listed. **Why.** A misspelt key must not
look like a clean zero-source file, and a data file that nobody attested (the pack TOML itself, an
extra calibration) must not slip through. **Cost if wrong.** A stricter gate than first written;
strictness is the point.

### R41: Fixtures are compared within tolerance

**Decision.** Comparisons against the shared fixture are tolerance-based: regenerated WAV samples
within 1e-6, and assessment JSON by parsed value within 1e-4 per float (exact for strings and
integers). Every front end (the CLI, Swift, Python) reads the checked-in WAV and compares to the
checked-in JSON within 1e-4. **Why.** Synthesised audio and pYIN go through the platform's libm, so
an aarch64 Mac need not match the Linux bits exactly. **Cost if wrong.** A real regression below
1e-4 slips past the fixture test; the dedicated unit tests still catch behaviour.

### R46: The register protocol for the gate corpus

**Decision.** The recording protocol's `register` set is 妈麻马骂 ×8 (32 syllables), so the total
recorded set is 128 clips. **Why.** That is above the 30-syllable cold-start threshold, so gate
clips are graded with a warm register and no ×1.5 tolerance widening; a 12-syllable register left
every gate clip cold. **Cost if wrong.** The recording session takes five more short clips.

### R140: A non-final tone 4 is mostly a half fall

**Decision.** In `cmn-standard`, a tone 4 that is not phrase-final is the mixture Chao 5-3 (weight
0.75) and 5-1 (0.25), label `t4-half`, as R47 did for the half-third; phrase-final it stays the
citation 5-1. The pack goes to 0.4.0. **Why.** On the volunteer gate (two speakers, 14 Dec run),
an expected tone 4 graded under 0.5 with `EndLower` or `WiderRange` first among its deltas (a
fall that stops about 2.7 Chao short of the floor, often heard as tone 1) was the most common
failure: in 22 of the 33 failing gate clips. All but one of those tone 4s are non-final: 一 read yì
before tones 1-3, or the classifier after yí. Before another syllable a native
tone 4 falls to about mid range (Chao's "half fourth", 53), not to the floor. On fluent synthetic
voices with that half fall, tone 4 graded 0.28 against the old pack, 14 of 16 graded at 0.5 or more
as tone 1; with the mixture 0.73 and none (`nonfinal_t4.rs`). A full 5-1 fall keeps its credit
(0.76 before, 0.76 after), and no level tone 1 is graded at 0.5 as tone 4. **Cost if wrong.** The half
fall sits closer to tone 1: on the synthetic demo sample (`fixtures/spoken-413`) the level tone 1
drops from 0.73 to 0.67, the clip's overall with it, and its tone 1 is no longer `heard`. A learner's full
fall now gets `EndHigher` advice where the half fall fits better. In the fluent sweep's known gap
(octave-spanning, 2-4-1 merged at 0 dB) the tone 4 fragment, already outranked by tone 3 (0.593),
now reaches 0.638 and is named in `HEARD`. Weights 0.6 and 0.5 cost tone 1 almost as much (0.68,
0.69) and leave that gap over 0.6 too. The weights are not fitted: real speech (`tkh eval`) and
the native baseline (R4) are the judges.

### R47: Non-final tone 3 is a mixture

**Decision.** In `cmn.toml` the non-final tone-3 rule `t3-half` is a mixture of [2, 1] (weight 0.75)
and [2, 1, 4] (weight 0.25), with its label kept. **Why.** A full dip in a non-final position, the
classic over-production by learners, fitted tone 2 better than the half third did, so a
tone-3-for-tone-2 error was accepted. With the mixture, tone 3 explains a full dip, the background
swamps tone 2, and the error is caught, while an intended tone 3 spoken as a full dip still gets
partial credit. Packs are data (spec §6.1); the weight is the linguistically grounded share for
native non-final tone 3, not a value tuned on synthetic audio. **Cost if wrong.** Non-final tone 3
grading is slightly more lenient to full dips.

### R48: The R47 regression asserts a direction with a margin

**Decision.** The regression tests for R47 keep the mixture at 0.75 / 0.25 and assert direction
with margin: the error's overall score is at most the correct reading's minus 0.03, and an intended
tone 3 spoken as a full dip scores above 0.65 on that syllable. A warm-register variant is
measured and reported only. **Why.** Choosing the weight from a sweep on synthetic audio would be
calibrating on synthetic data, which the spec forbids (§9, §11); posteriors are compressed at the
seed calibration (a perfect synthetic tone 1 scores 0.71 cold), so absolute sharpness is the P1
calibration's job. **Cost if wrong.** The T2/T3 diagnostic shows weak tone-3-for-tone-2 detection
in the P0 gate, and the fix moves to P1 calibration or a confusion rule, not to pack weights.

### R109: `tkh fit` fits templates, not shipped yet

**Decision.** `tkh fit --out-pack` fits per-tone, per-place templates and spreads: each template is
the median of clean, correct, non-creaky syllables, optionally shrunk toward the seed (`--shrink` κ)
or added beside the seed's shape as a mixture component (`--as-component`). It fits only speakers in
the `calib` split. **Why.** A fitting script, not hand-tuning. **Cost if wrong.** None while no
fitted template ships (R110).

### R110: The shipped calibration is a two-speaker fit to iterate on

**Decision.** The shipped `cmn.toml` stays the seed. The shipped `cmn.calib.json` is the seed plus
`unpitched` and `creaky_tail` fitted on both calibration speakers (`tkh fit --register-from
speaker`, 2 rounds, from the seed); its `PROVENANCE.toml` lists `volunteer-corpus` and `corpora =
["volunteers-s05-v1"]`. **Why.** DJ chose to ship the two-speaker calibration so the next speakers
iterate on it. Fitted templates did not transfer between the two speakers (held-out nearest-template
tone identification 0.40 to 0.58 for every κ, against 0.45 and 0.40 for the seed), so the templates
stay the seed's. **Cost if wrong.** The only per-tone evidence shipped is the creaky-tail table, a
training fit on two speakers, one of them non-native; the unpitched table is pooled and carries none
(R119). A purge of either speaker makes `tkh provenance` refuse it (R113).

### R113: A stale calibration can't ship

**Decision.** A pack fitted on corpora lists them in its `PROVENANCE.toml` (`corpora = [...]`), and
`tkh provenance` fails while the data root (`--data`, else `$TONEKIT_DATA`) marks any of them stale;
a data root that does not exist (CI) marks none. The failure counts the marker's reasons and never
prints them, since they name sessions. **Why.** Contracts §6: after a purge, a calibration fitted on
that corpus must not ship until it is refitted (PROMISES row 35). **Cost if wrong.** Nothing clears
a marker yet and `tkh fit` does not write `corpora`: after a refit the marker is removed by hand,
and a pack whose manifest omits `corpora` escapes the check.

### R139: Neural tone evidence runs in a hand-written, dependency-light Rust forward pass

**Decision.** DJ pulled the neural evidence source forward from P3 (14 Dec 2026), to ship only if
an offline model beats the fitted templates by at least 5 points of syllable tone accuracy on
AISHELL-3's held-out speakers and lowers the gate's wrong-accept rate. Its runtime is a new pure
crate, `tonalkit-nn`: architecture `tone-cnn-v1` (convolutions with "same" padding and ReLU, a mean
over the target syllable's pooled positions, per-syllable scalars, a hidden layer, a softmax tone
head and a pitch-target head), loaded from a safetensors file (F32 or F16, PyTorch tensor names and
layouts, sizes in `tonalkit.*` metadata, unknown tensors refused). Every sum runs in a fixed order
with separate multiply and add, and `exp` comes from `libm`, so outputs are bit-identical on native
targets and WebAssembly; a golden test pins them and CI runs it natively and on wasm32-wasip1 under
Node's WASI (`scripts/wasi-run.mjs`). Weights ship on the data track beside a pack, never compiled
into the library. The crate is not yet wired into the facade, fusion, FFI or WASM bindings. DJ also
allowed WORLD tone-swap resynthesis to train weights "with flags": synthetic clips marked as such in
the data and the weights' manifest, used only behind an explicit opt-in, reported separately in
evals, from Apache-2.0 or CC0 audio only and never volunteer audio (R80), and never for calibration
or gates. DJ added (14 Dec) that training must allow clean ablation and attribution:
every example carries its source and a synthetic flag with the transform that made it, each run
records its exact data mix, and evals report real-only, synthetic-only and mixed models side by side. Volunteer audio stays out of weights (consent covers "tuned settings"). **Why.** At about
23K parameters the model is a few hundred lines; a framework (tract, candle, burn, ONNX Runtime)
would add code size, a second set of numbers per target, and maths we can't pin. **Cost if wrong.**
If a later model needs recurrent or attention layers, we write them or move to tract (MIT OR
Apache-2.0). The fixed summation order gives up SIMD reassociation: about 0.5 ms per syllable on
the Linux CI container, native and Node WASM alike; untimed on an iPhone.

### R141: The neural model trains offline in numpy on features Rust computes

**Decision.** W3's pipeline is three harness commands. `tkh nn export` grades a selection as
`tkh eval` does (same analysis cache and register source; `speaker` by default, as the native
baseline) and writes one row per syllable with a non-empty decoded span: the input of feature set
`tone-features-v1`, built by `tonalkit_nn::features::syllable_inputs` through `tonalkit_py.nn_inputs`
(previous, target and next span, 32 nearest frames each; pitch as Chao less 3 in the grading
register, voicing, Δpitch, energy re the loudest frame, target mask; duration, pauses and the
target's tone shape as scalars), the tone the speaker produced, the pack's argmax answer on the
same syllable (R136), and the row's speaker, split, source, synthetic flag and transform. Synthetic
clips are refused unless `--allow-synthetic`, and calib speakers' sources must clear for fitting.
`tkh nn train` fits `tone-cnn-v1` in numpy (no PyTorch) on calib rows only, chooses the epoch on
real dev rows, reads synthetic rows only with `--mix synthetic|mixed --allow-synthetic`, is
deterministic for a seed, and writes the safetensors file (data mix in its metadata) with a
manifest of the exact training and dev mix (row hash, by source, transform and label). The
pitch-target head regresses the target's measured Chao pitch at its first, middle and last
voiced frame, weighted 0.1 in the loss; nothing reads it yet. `tkh nn eval` runs the weights
through `tonalkit_py.nn_forward` (the Rust forward pass), never on calib, and reports each model
beside the templates on the same real rows, with per-tone and per-speaker numbers, a speaker
bootstrap interval for the delta, the split's synthetic rows apart, Rust-against-numpy agreement,
and R139's AISHELL-3 verdict (at least 5 points). The model is not wired into fusion. **Why.**
One feature definition in Rust means training sees what inference computes; numpy keeps the
harness's dependencies as they are (PyTorch's CPU index is a separate download per platform) and
a 25K-parameter model trains on a laptop CPU; scoring through the Rust pass measures what would
ship. **Cost if wrong.** numpy trains several times slower than PyTorch would: about minutes per
epoch at AISHELL-3's full size, unmeasured. Features sit on the engine's f0 and spans, whose
`log2` comes from each platform's libm, so they are bit-identical across targets only as far as
the engine already is. A wrong label (sandhi, R122) or a wrong span trains the model on it.

### R142: The gate check feeds neural evidence through `external`, at given weights

**Decision.** `tkh eval --neural DIR --beta-neural B` grades with a trained `tone-cnn-v1`'s
probability of each intended tone added to fusion as `Evidence::Neural`, through the assessment's
`external` list (spec §7.4), with the calibration's `beta_neural` replaced by `B`; 0 grades exactly
as without it. A syllable with an empty span gets no entry. The two options come together, the
model's lect and tones must be the pack's, and the report names the weights' sha256 prefix and B.
`scripts/neural_gate_sweep.py` runs it once per weight (0 always) and tabulates CA, WA, unscored
clips and pair rank. DJ chose (16 Dec) to sweep now and fit later: the volunteer calib split, where
R139 fits β_nn, is empty while new speakers fill the gate (R134), so no weight is fitted and no row
of the sweep is a gate verdict. The library still neither loads nor runs the model. **Why.** The
engine already fuses external neural evidence, so the gate can be read with the model before any
engine or binding change; the sweep says whether the evidence helps at all. **Cost if wrong.**
Choosing β from the sweep would tune on the gate; that waits for a fit on calib speakers.

### R147: Training can scale the model's width and reports train accuracy each epoch

**Decision.** `tkh nn train --width W` multiplies every channel count of the default `tone-cnn-v1`
shape (convolutions and hidden layer) by W, rounded and at least 1; kernels, strides, inputs and
outputs stay, so the weights load in `tonalkit-nn` unchanged and the manifest records the shape.
Each epoch also reports accuracy on a fixed, seeded sample of at most 20,000 training rows next to
dev accuracy. **Why.** On AISHELL-3, five times the data (20 to 100 clips per speaker) moved
held-out tone ID only 0.625 to 0.642 (DJ, 16 Dec). Train accuracy near dev says the model underfits,
so capacity or features limit it; train well above dev says it overfits, so data or regularisation
do. A wider run is the cheapest test of capacity. **Cost if wrong.** A wider model costs roughly
the square of W in training time and in the shipped file's size; the library's budget still decides
what ships.

### R150: Wider feature sets for the neural model, and one export that trains every arm

**Decision.** Besides `tone-features-v1`, `tonalkit_nn::features` builds three wider sets:
`-spectral` (two more channels per frame: sonority, and a new analysis track, `low_band`, the share
of the frame's energy between 50 and 300 Hz less the median over the utterance's vowel frames),
`-context2` (two syllables of context each side, 160 frames) and both. Each adds to v1 and changes
nothing in it, so v1's input is a slice of every other set's (proved in Rust over random analyses
and in the harness on a real export). `tkh nn export` writes the widest set by default, `tkh nn
train --features` trains any arm from it, and `tkh nn eval` scores each model on its own slice of
the same rows, with each model's difference from the first and a speaker-bootstrap interval. The
analysis gains `low_band` (serde default empty); only the neural input reads it. **Why.** Width 2
moved held-out tone ID only 0.642 to 0.647 with train 0.671 against dev 0.639 (DJ, 25 Dec): the
model underfits at any size, so the input limits it. Creaky tone 3 loses its pitch (R105 unpitches
it) and tones 1, 2 and 3 are mostly heard as falls, which context and register decide. One export
for all four arms makes the ablation say which input earns a gain, on identical rows. **Cost if
wrong.** The low band is a crude creak cue (it also moves with the speaker's pitch and the room,
which the vowel median only partly removes); the ablation will show if it earns nothing. A full
export is about 2.3 times v1's size on disk.

### R151: Name what caps the neural model before tuning it further

**Decision.** `tkh nn diagnose` reads one split of an export with one model and reports where its
and the templates' errors fall: by the voiced share of the target, its duration against the
speaker's median, f0 confidence, position and index in the clip, the neighbouring tones, how much
clip error counts vary beyond each speaker's rate (dispersion), and how often both classifiers
agree on the same wrong tone against what independent errors would give. `--suspects` lists clips
for a `tkh rate` batch (`tkh rate make --clips`), half where that agreement is densest and half at
random, and `--rated` reads the rated batches back by kind of error. Nothing is analysed again and
no row is a verdict. **Why.** The four-way ablation (DJ, 26 Dec) left the model at 0.642 to 0.651
with train accuracy 0.65 to 0.66 for every input and width, and the spectral cue meant for creaky
tone 3 lowered tone 3 recall. Spans (the engine's segmentation, tuned on short drills, decoded over
long fluent sentences), labels and the pitch track each predict a different pattern in these
tables, and a native ear is the only direct check on a label. **Cost if wrong.** A batch of 24
AISHELL-3 clips is about 300 syllables of the rater's time; the agreement test cannot tell a wrong label from a span or track
that misleads both classifiers, which is what the rater batch is for.

### R152: Test the engine's spans directly against an independent aligner

**Decision.** `tkh nn export --spans-from DIR` cuts each syllable at a forced aligner's TextGrid
instead of the engine's decode, and every export now records each row's span. The aligner is the
Montreal Forced Aligner (MIT) with its `mandarin_mfa` acoustic model and `mandarin_china_mfa`
dictionary (both CC BY 4.0), run by the project owner outside the harness on the corpus `tkh nn
align-prep` writes: links to the analysed 16 kHz clips and their AISHELL-3 hanzi. The phone tier
is split into syllables by its nuclei, and the transcript's pinyin decides each coda; a clip the
split cannot explain is left out and counted by reason, never forced. Spans default to the rime.
`tkh nn spans` scores a model trained on each segmentation on each, on the same held-out rows,
with the difference between the two matched cells as the answer, by position, and with how far the
two sets of boundaries lie apart by syllable index. Nothing here ships: the aligner, its models and
its alignments (which name clips) stay on the owner's machine. **Why.** The diagnosis (DJ, 26 Dec)
left spans, labels and the pitch track all open. Its span evidence is indirect: first syllables
score 0.808, short syllables 0.451, and clip error counts vary twice as much as chance within a
speaker, but each also fits phonetics or label noise. Swapping the spans and holding everything
else fixed is the one test that isolates them, and retraining on the new spans keeps a mismatch
penalty out of the answer. **Cost if wrong.** `mandarin_mfa` was trained on AISHELL-3 itself, so
its alignments of these clips are better than it would manage on new speakers: the answer is an
upper bound on what better segmentation could buy, not what the engine's decoder will reach.
Both segmentations know the intended reading (the aligner's dictionary gives citation tones), so
neither leaks the produced tone more than the other. A nasal between two vowels inside a word is
placed by the pinyin, which MFA's pronunciation could contradict; such clips are refused.

### R153: Control the aligner's gain for leakage, span definition and clip length

**Decision.** Before the engine's segmentation is rebuilt on the strength of R152, three controls
run on the same rows. A tone-flat alignment: `harness/scripts/tone_flat_dictionary.py` rewrites
MFA's dictionary with every nucleus in the high level tone, so boundaries cannot be placed by
tone; the model is retrained on those spans. Span geometry alone: `tkh nn spans` now fits a
logistic regression on where and how long each syllable is (duration, pauses, index, place in
the clip), with no sound, on each export's calib rows. Definition against placement: the same
TextGrids exported with `--span-part syllable` instead of the rime. The report also breaks every
cell down by clip length. **Why.** The aligned spans gave +16.9 points (0.652 to 0.821, DJ, 1 Jan),
far past the +3 bar. `mandarin_mfa`'s phones carry tones and its dictionary gives citation tones,
which on AISHELL-3 equal the labels except at sandhi, so its boundaries could carry the label.
The engine's decode also knows the intended tones, so geometry is compared on both. Aligned
spans are rimes, at 0.76 of the engine's length, so part of the gain could be the definition
(leaving out the initial) rather than placement. First syllables gained 6.5 points, middle ones
18, so short drills may gain less. **Cost if wrong.** A flat-tone alignment is a worse alignment,
so a drop there could be lost placement rather than leakage; the geometry classifier tells them
apart only if leakage shows in the geometry it reads.

### R154: Tune the engine's segmentation to the aligner before building a new one

**Decision.** `tkh nn segtune` decodes each clip's intended reading, as the export does, and scores
its syllable spans against tone-flat aligned spans: mean overlap (intersection over union, empty
spans 0) as the objective, with each syllable counted as on its own aligned span, on a
neighbour's (wrong nucleus), on neither, or empty, and edge errors in ms. A coordinate search from
the engine's defaults, two passes over fixed grids, tunes the nucleus detector's dip and minimum
gap (`tonalkit::resegment`, which finds nuclei again on a cached analysis) and the decoder's
duration prior and path costs (`dur_sigma`, `default_rate_s`, `filler_per_frame`,
`insertion_llr`). It fits on calib and dev speakers only; `--params` scores a setting on heldout
once, with no search. The result is a `tonalkit.segmentation.v1` file that `tkh eval
--segmentation` and `tkh nn export --segmentation` read, so the same setting is checked on the
volunteer gate and retrained on; `tkh nn spans` compares a tuned engine export with the default
one. Nothing ships from here: the pack and the library keep their defaults until a ruling
changes them. **Stop rule, set before any run** (DJ, 1 Jan): retrain the full-feature model on the
tuned engine spans and score heldout once against 0.652. At 0.753 or more (60 % of the aligner's
+16.9) the setting ships, if the volunteer gate does not regress: CA, WA and pair rank may each
move by at most one pair the wrong way, with the wrong-tone takes among the gate clips, and the
synthetic drill tables (`fluent_sweep`, `first_take`) must not get worse. Under 0.700, go
straight to a frame classifier. In between, ship it under the same check and start the classifier
anyway. **Why.** The aligner's spans are worth about 17 points (R152), and the controls say it is
placement, not tone leakage or the rime cut (R153). The knobs were set on one- to four-syllable
drills and decode 10 to 15 syllable sentences, and retuning them costs hours where a classifier
costs weeks. **Cost if wrong.** An engine span still runs boundary to boundary around its
nucleus, so no setting here moves an edge the boundaries do not: if the errors are edges, not
assignment, this tops out early (the report splits the two). The speech margin is not tuned: it
also steers pitch recovery, so a cached analysis cannot be cut again under another one. The
objective is overlap, not tone accuracy, so the retrain is the score that counts.

## Data, licensing and the gate

### R11: The gate is measured on real recordings

**Decision.** The owned recording corpus and the gate run belong to the project owner; the harness
is proven on synthetic clips so real recordings drop straight in. The harness never issues an S1
verdict over synthetic audio: `tkh eval` and `tkh bakeoff` print PASS or FAIL only when every clip
is a real recording whose source the data register allows, and otherwise report `NOT A GATE`
(or `SMOKE (synthetic)` when `--allow-synthetic` is given). A manifest that mixes synthetic clips
into a gate set is an error. **Why.** The gate exists to show the method works on real speech
(spec §9, §13); a PASS from synthetic clips would be a false one. **Cost if wrong.** None: a
synthetic smoke run is still possible and is labelled as such.

### R53: SwiftF0's weights are unverified

**Decision.** In `data-register.csv` (and its research copy), SwiftF0's `shipped_weights_training`
is `verify`, with the note that the training data's licences (the `swift-f0-training` repository)
are unchecked and must be cleared before the weights ship (spec §11.2). The code licence stays
`allow` (MIT). **Why.** The model's own licence does not cover the data it was trained on.
**Cost if wrong.** None: the row is conservative.

### R107: The drill stays the gate's register; production pools

**Decision.** The harness can grade each clip with a register pooled from the same speaker's other
clips (`tkh eval --register-from speaker`, leave-one-out). The gate default stays the drill (R46).
For production DJ chose pooling every utterance the app hears, with a time-weighted pool (R111).
**Why.** One calibration speaker read the drill several semitones below their phrases. Pooled
registers lift the gate rank from 0.625 to 0.725 on the shipped files (0.688 to 0.738 after R119;
training numbers). The drill is a good start, fine for the trials, but not a good finish (DJ).
**Cost if wrong.** None in the library: it is a harness option and a recommendation.

## Platform, trust boundary and limits

### R10: What cannot be verified on Linux

**Decision.** Everything up to the macOS-only steps is built and tested on Linux: `tonekit-ffi`
compiles for the host, the Swift bindings generate, and the build script and Swift tests are
written. They are not run there; the iOS Simulator run is done on a Mac from
[`ios-verification.md`](ios-verification.md). **Why.** iOS-first is the top priority, so the gap is
stated plainly instead of hidden. **Cost if wrong.** An iOS-only build problem surfaces later on
the Mac.

### R43: External pitch tracks are untrusted

**Decision.** In the facade's `analyze`, an externally supplied f0 track is sanitised before use:
a frame whose `hz` is non-finite or not positive becomes unvoiced, and a non-finite `voiced_p`
becomes 0, then every `voiced_p` is clamped to [0, 1]. **Why.** The FFI is a trust boundary: Swift
or Python can hand over any floats, and a NaN frame would otherwise count as voiced when nuclei and
boundaries are found. **Cost if wrong.** None: a non-positive pitch was never valid.

### R52: Input length cap now, faster pYIN later

**Decision.** `analyze` refuses input longer than 30 seconds with `AssessError::TooLong`. A banded
Viterbi pYIN (vendoring pyin's MIT code with a cached transition matrix) is the first task of P1.
P0 measures a 3-second utterance in the Swift latency test. **Why.** pYIN's dense Viterbi is about
four times over the latency budget on a server core and its memory is unbounded (about 500 MB at 120
seconds), which can kill an iOS app; P0's latency is informational. **Cost if wrong.** The Mac run
shows latency well over budget, which is expected until P1.

### R128: `explain` gives a readout everything it draws

**Decision.** The facade's `explain(analysis, pack, request)` returns an `Explanation`
(`"tonalkit.explain.v1"`): the pitch track in Chao on the analysis's register (null where
unvoiced), and per syllable its span, the contour it was judged on, the weight-averaged expected
contour in context, and `assess`'s `p_correct`, `heard`, `deltas`, status, `overall` and
`intended_rank`. It calls `assess` first, so its errors are `assess`'s, then
`tonalkit_decode::syllable_evidence`, which decodes the intended candidate alone and reports
each syllable's span, the shape of the evidence its path anchored on, its context and its
expectation. Decoding the intended alone gives the same path as decoding it among distractors:
each candidate's path is its own, and the shared caches only memoise. `duration_ms` is the frame
count times 10 ms, which every span lies inside. **Why.** A front end (the tonalkit.tech demo)
needs to draw measured against expected without reimplementing decoding, context resolution or
the Chao mapping, and every number it shows must be the one `assess` gave. **Cost if wrong.** A
second decode of one candidate per call (a few milliseconds, small next to pYIN). If the decoder
ever lets candidates influence each other's paths, the spans could disagree with `assess`'s
grades; the explain tests compare them on the shared fixture.

## Volunteer recordings and the engine (S0.5)

### R63: Each card's sandhi is checked on its own surface tones

**Decision.** A `phrase` card's `produced_tones` must equal the sandhi of its own `citation_pinyin`
(and `text`), and its `pinyin` shows those tones; for a correct card that is the intended reading,
for an error card the erroneous one. **Why.** The first contract sentence checked `intended.tones`
and failed its own example error card. **Cost if wrong.** A legitimate card shape is refused with a
clear message.

### R64: A run of three or more third tones accepts every binary bracketing

**Decision.** T3 runs accept every binary bracketing (n=3: 2-2-3 and 3-2-3; n=4: 2-2-2-3, 3-2-2-3,
2-3-2-3). **Why.** Natural speech groups such runs either way. **Cost if wrong.** A reading outside
the list is refused until added.

### R65: 一 and 不 follow the next syllable's citation tone

**Decision.** 一 and 不 change by the following syllable's citation tone, not before a neutral tone
or when final; 一 right after 第 keeps yī (第一次); other ordinal readings (一月) must be
`isolated` cards or reworded. **Why.** It keeps
the checker deterministic. **Cost if wrong.** A rare card is refused falsely.

### R66: Pairs are scoped to their set

**Decision.** A card pair is identified by `(set, pair)`, and both cards share the intended
reading. **Why.** Different sets reuse short pair ids. **Cost if wrong.** None.

### R67: Gate inputs and checks have fixed fields

**Decision.** `[[input]]` is `{metric, file, summary}` (file relative, no `..`) and `[[check]]` is
`{id, kind = "paths_unchanged", base, paths, summary}` with git pathspecs. **Why.** The contract
named the sections without fields. **Cost if wrong.** A rename regenerates the schema.

### R68: The purge log counts files, never names them

**Decision.** `purge-log.jsonl` records how many files a purge removed, not their paths. **Why.**
File names could identify a speaker, and the log is for auditing counts. **Cost if wrong.** A path
list would be a format change.

### R69: The held-out split of public corpora is a pinned hash

**Decision.** `hashed_split` is the first 8 bytes of sha256(speaker id), big-endian, mod 100: under
60 calib, under 80 dev, else heldout, pinned by golden tests at the bucket edges. **Why.** It
decides who is held out, so it must never drift. **Cost if wrong.** Changing it silently moves
speakers between fitting and held-out sets.

### R70: Recorded corpora default to the gate split (volunteers: amended by R134)

**Decision.** `recorded` corpora (volunteers, DJ) default to `gate`; `public` and `synthetic`
corpora to the hash split. **Why.** The contract covered recorded and public sets only.
**Cost if wrong.** None: gates refuse synthetic speakers anyway.

### R71: The harness has no network client

**Decision.** A test fails if anything in `harness/src` imports a network client. **Why.** It is the
mechanism behind the consent's "never sent to any other service". **Cost if wrong.** A legitimate
network use needs a deliberate edit of the list.

### R72: Volunteer recordings are for testing and tuning

**Decision.** Consent v1 covers testing and tuning tonekit and Bendy on volunteer audio. Volunteer
speakers stay in the `gate` split for S1; a later decision may move consenting speakers into
`calib`. The consent says plainly that a deletion removes the audio and everything kept from it,
but can't pull back settings already released. **Why.** DJ's decision (2026-10-01). **Cost if
wrong.** One consent sentence.

### R73: First languages wait for P1

**Decision.** Speakers carry their Mandarin background, not a first language; P1's gate reports its
first-language requirement as a missing input until a P1 contract adds `Speaker.l1`. **Why.** S1
doesn't need it and there is no data behind it yet. **Cost if wrong.** None for S1.

### R74: Cards can be read in traditional characters

**Decision.** Cards may carry `text_traditional`; the kit asks which script a person reads and
records `speaker.script`. **Why.** Taiwan and Hong Kong volunteers reading odd error cards in an
unfamiliar script would misread or be put off (DJ confirmed). **Cost if wrong.** One deck column
to maintain.

### R75: Bundles and phone audio can never be committed

**Decision.** `.gitignore` and `scripts/check-no-audio.sh` also cover `.zip`, `.m4a`, `.caf` and
`.aac`. **Why.** A volunteer bundle is a zip of WAVs, and the repository is public. **Cost if
wrong.** None.

### R76: Minimal sets and context contrasts

**Decision.** `diag_minimal` cards are correct readings of different words, each naming another
member as a distractor; a `diag_context` set contrasts citation (isolated) and sandhi (phrase)
readings of the same syllables. **Why.** A forced error in every minimal set would be wrong, and DJ
called sandhi vs citation critical. **Cost if wrong.** One enum value and one rule.

### R77: Sharing never deletes a volunteer's recordings

**Decision.** After a successful share the kit keeps the recordings and offers "Send again"; they
are deleted only when the person confirms "Delete from this phone" or starts a new session.
**Why.** iOS reports success for Copy, Save to Files, or a send that later fails, and the zip is the
only copy. **Cost if wrong.** Recordings linger on the volunteer's phone until they delete them.

### R78: The consent names where recordings are analysed

**Decision.** The consent says recordings are analysed on DJ's computers and in a private cloud
workspace DJ uses with an AI assistant (Anthropic's Claude), and excludes that workspace from
"never shared with any other service". DJ confirms the wording. **Why.** A cloud workspace is a
service; an honest consent names it. **Cost if wrong.** One sentence.

### R79: Volunteer recordings are cleared for evaluation and calibration

**Decision.** The `volunteer-corpus` register row is `allow` for fitting shipped calibration,
following R72, so the S1 gate can issue a verdict on volunteer clips. **Why.** `verify` would make
every volunteer gate run read "NOT A GATE". **Cost if wrong.** If DJ narrows the consent, the row
goes back to `verify`.

### R80: Volunteer recordings are never resynthesised

**Decision.** WORLD resynthesis (`tkh synth`, `tkh adversary`) refuses any corpus whose source is
`volunteer-corpus`. **Why.** It makes "never clone or imitate your voice" true by code. **Cost if
wrong.** No synthetic perturbations of volunteer clips, which were never needed.

### R81: Pair completeness applies to gate and T2/T3 pairs only

**Decision.** One correct and one error card per pair is checked only in `gate` and `diag_t23`;
elsewhere `pair` only groups. `diag_minimal` and `diag_context` cards are correct readings, and a
minimal card names at least one other member as a distractor. **Why.** Nothing grades the other
sets as pairs. **Cost if wrong.** A malformed group in another set goes unflagged.

### R82: Accents default by background; public splits are enforced

**Decision.** `Speaker.accent` is optional (default: Taiwan background → `cmn-TW`, else
`cmn-standard`) and checked against the pack's accents at load. `public` and `synthetic` corpora
must store the hash split; `recorded` corpora can move speakers. **Why.** A hand-edited
`corpus.toml` must not put a held-out speaker into fitting. **Cost if wrong.** A deliberate manual
split of a public corpus needs a new corpus kind.

### R83: Unreported browser settings are recorded as null

**Decision.** `device.constraints` always has `echoCancellation`, `noiseSuppression` and
`autoGainControl`, each `true`, `false` or `null` when the browser doesn't report it. **Why.** iOS
Safari omits two of them, and a missing key failed every iPhone bundle. **Cost if wrong.** None.

### R84: In-app browsers are stopped; weekend deploys are frozen

**Decision.** The kit shows "open this in Safari" before consent when it detects an in-app browser
(WeChat, Weibo, QQ, Instagram, Facebook, Line). Kit deploys to GitHub Pages are frozen from
Saturday 08:00 PT until DJ says otherwise. **Why.** WeChat is the likeliest way native speakers
open a link and its webview may not share files; a mid-weekend deploy would mix code with resumed
sessions. **Cost if wrong.** A volunteer in an unlisted in-app browser hits the old failure.

### R85: A manifest with any volunteer clip is refused whole

**Decision.** `load_sources` refuses a whole manifest that holds any `volunteer-corpus` clip,
rather than skipping those clips. **Why.** A mixed manifest is a mistake to surface, not to work
around. **Cost if wrong.** The manifest has to be split.

### R86: The script question defaults by background

**Decision.** The kit preselects traditional for Taiwan and Hong Kong/Macau backgrounds until the
person picks. **Why.** It saves a tap on the likely answer. **Cost if wrong.** One tap.

### R87: Superseded by R89

**Decision.** A first narrowing of T3 sandhi before a neutral syllable, replaced by R89. **Why.**
It still let a 3-5 citation pass as 2-5. **Cost if wrong.** None; R89 stands.

### R88: Card notes can be written in traditional characters

**Decision.** Cards may carry `prompt_note_traditional`, shown instead of `prompt_note` when the
speaker reads traditional. **Why.** Notes name characters ("睡 as in 睡觉"), which differ by script.
**Cost if wrong.** One more column.

### R89: Every scored card has one native reading

**Decision.** A citation 3-3 (水果) has exactly the surface 2-3. A citation 3-5, with the neutral
syllable written as neutral (你们, 姐姐), keeps 3-5. A `correct` card whose citation allows more
than one native surface is refused, including a phrase whose T3 run of three or more has two
groupings (一把雨伞). **Why.** One `produced_tones` list grades the other native reading wrong.
Words whose neutral syllable is underlyingly T3 (哪里 ná li, 小姐, 想想) have two native readings,
so they stay out of decks. **Cost if wrong.** A few natural words and phrases are unavailable to
decks until cards can carry alternative produced lists.

### R90: Deleting before sending says nothing has been sent

**Decision.** "Delete from this phone" stays on the done screen. Before anything has been shared,
its confirm says nothing has reached DJ and deleting removes the recordings for good
(`done.delete_confirm_unsent`); after a share it is `done.delete_confirm`. **Why.** Someone who
decides not to send can still delete, and nobody reads "DJ keeps what you sent" when nothing was
sent. **Cost if wrong.** One copy key.

### R91: Deck approvals are pinned to what the card shows

**Decision.** DJ's audit is recorded in `kit/deck/sources/approvals.csv` by `tkh deck approve`.
Each row pins a card id to a fingerprint (the first 12 hex digits of the sha256 of the card's
canonical JSON without `status`). The builder approves a card only while that fingerprint matches,
drops rejected cards and reports stale approvals. `tkh deck check --ship` fails unless every card
is approved and every pair and minimal set is whole. **Why.** Error cards are derived from lexicon
rows, so approving a source row can't stand for approving what the volunteer sees. **Cost if
wrong.** An edited card needs approving again.

### R92: More in-app browsers are stopped

**Decision.** R84's stop screen also matches RedNote, Douyin and TikTok, LinkedIn and Snapchat.
**Why.** RedNote in particular is a likely way Bay Area Mandarin speakers pass a link on. **Cost
if wrong.** None.

### R93: A manifest pair belongs to one speaker

**Decision.** Intake writes each row's `pair` as `<CODE>-<deck pair>` (and its `id` as `<CODE>-<card
id>`); the deck's own pair is the row's `card`. **Why.** `loo_gate` groups gate clips by pair id, so
two sessions' `g01` would collide ("more than one correct"): a gate pair is one speaker's two
readings. **Cost if wrong.** A cross-speaker analysis of one deck pair reads `card` instead.

### R94: A gate card whose twin was skipped is kept out

**Decision.** A recorded `gate` or `diag_t23` card whose twin was skipped gets no manifest row and
no audio copy; intake prints it as "kept out". **Why.** `loo_gate` refuses half pairs, and pairs are
graded whole (R81). **Cost if wrong.** A few clips per partial session go unused.

### R95: Volunteer clips are recorded as uncontrolled and handheld

**Decision.** Every volunteer row's `condition` is `{"noise": "uncontrolled", "distance":
"handheld"}` and `needs_listen` is false. **Why.** Nobody measured the conditions, and they are not
DJ's controlled cafe, quiet and arm values. A deliberate error read wrongly shows up as an accepted
tone-error failure in the report, which is the listening list (R112 and `tkh review` act on it).
**Cost if wrong.** A per-condition analysis needs finer values, set by relabelling.

### R96: Volunteer audio is kept as the kit wrote it

**Decision.** Intake copies the kit's 16 kHz mono PCM16 WAVs byte for byte, and `tkh eval` reads
int16 and converts to float itself. **Why.** There is no conversion step to get wrong, and a copy
can be checked against its bundle. **Cost if wrong.** None.

### R97: One corpus per deck

**Decision.** The default corpus id is `volunteers-<deck id>` (`tkh intake --corpus` names another),
so everyone who read the same cards is graded together. **Why.** Speakers are compared on the same
cards, and one manifest serves the gate. **Cost if wrong.** Another grouping needs an explicit
corpus id.

### R98: Purge clears the whole analysis cache

**Decision.** `tkh purge` deletes the whole analysis cache, not only the session's entries. **Why.**
Cache keys hash the WAV, the register and the build, so an entry cannot be traced back to a session.
**Cost if wrong.** Every clip is analysed again on the next run.

### R99: A deck is used only on a hash match

**Decision.** Intake joins clips to a deck's cards only when the deck's sha256 matches the one the
session recorded, `--deck` included; it looks for that version in the repository's history. **Why.**
A deck edited since the session would attach the wrong cards to the recordings. **Cost if wrong.** A
session whose deck version cannot be found is not taken in until it is.

### R100: One reviewed exception to the network tripwire

**Decision.** `intake/deck_history.py` imports `subprocess` to run `git log` and `git show` (no
fetch), and is listed in `test_kit_network.py`'s `ALLOWED`: the one exception to R71's scan.
**Why.** Finding the deck version a session used needs the repository's history. **Cost if wrong.**
The tripwire is weaker in that one file.

### R101: The purge log counts the session's own files

**Decision.** `files_removed` in `purge-log.jsonl` counts the session's files (audio, its session
copy, staging, inbox), not analysis-cache entries. **Why.** The cache is cleared whole (R98), and
its entries are not the session's. **Cost if wrong.** The count understates what a purge deleted.

### R112: Relabelled rows, and gate clips with no pair

**Decision.** `tkh relabel` rebuilds each decided clip's row from the row intake wrote: "as the card
says" keeps it; heard tones equal to the intended reading make it `correct`, other heard tones
`tone_error`, with `produced_tones` what was heard; "unclear" sets `needs_listen`; "exclude" removes
the row. A `gate` or `diag_t23` pair that is no longer one `correct` and one `tone_error` row loses
its `pair` on both rows, which stay for fitting. The gate skips and lists gate clips with no pair
(before, such a clip was a `MetricsError`), and candidate-ID accuracy counts only `correct`
minimal-set clips. **Why.** Half pairs leave the gate but stay for fitting, with no new set value,
and a misread minimal-set clip's intended reading is not what was said. **Cost if wrong.** A
hand-made manifest that loses a gate pair id is no longer refused; the report lists it under "Gate
clips outside the pairs".

### R114: Relabel precedence is per clip, by decision time

**Decision.** A clip's latest decision (`decided_at`) wins: an older one is skipped, the same
verdict again changes nothing, and rows are always rebuilt from the row intake wrote, so applying a
file twice is a no-op and a newer export replaces older decisions. **Why.** Idempotence, and an old
export applied late must not undo newer listening. **Cost if wrong.** It relies on the browser's
clock; a badly skewed clock could keep an old decision.

### R115: The review page lists the likeliest wrong labels first

**Decision.** `tkh review` orders clips in five groups: twin (on a syllable where the card and its
twin differ, the scorer heard the twin's tone, or gives an error card's intended tone at least even
odds), disagrees (another tone heard confidently), unsure, not graded, agrees. Within a group the
most doubtful come first: `1-p` on syllables where the card asks for the intended tone, p on error
syllables. **Why.** The scorer disagrees with most clips (103 of 152) through its known weaknesses
(creaky final tone 4, shallow reduced tone 4); the twin contrast is the specific sign of a wrong
label. **Cost if wrong.** Only the order.

### R116: Enter keeps what was typed

**Decision.** On the review page `Enter` means "as selected, then next". The card's tones are
preselected, so with no edits it is "as the card says"; after a syllable is set with a digit,
`Enter` keeps those tones. The "As the card says" button always resets to the card. **Why.**
Otherwise typing 1, 2, 3 then `Enter` would throw away what was just typed. **Cost if wrong.** One
key's meaning.

### R117: The review page is one self-contained file

**Decision.** The page is a single HTML file: its data is an inline JSON block, its script and style
are pinned by hash in the CSP (`default-src 'none'`, `connect-src 'none'`, `media-src 'self'
file:`), and audio is linked relatively, only under the data root. **Why.** In Chromium a page
opened from disk cannot fetch a file beside it, and the page must make no network request. **Cost if
wrong.** The page is about 150 KB.

### R133: A second rater hears blind batches, sent privately

**Decision.** `tkh rate make` writes the next batch for a rater, named by a short code and never a
name, at `review/rate-<corpus>-<rater>-<NNN>/` under the data root: `send/` (one self-contained page,
as R117, and the clips copied in as `clips/001.wav`...) to send the rater privately, and `key.json`, which
stays here and says which clip each number is and what tones the corpus has for it. Batches skip the
register drill and the clips this rater already has, shuffle by a hash of the batch and clip, and
default to 50 clips. The page shows only toneless pinyin, the pack's tone names and "Can't tell":
no session code, clip id, speaker, characters (a native reader knows their dictionary tones) or
card tones. Answers stay in the rater's browser until they save `answers-<batch>.json`; `tkh rate import`
checks it against the key, writes `reports/rate-<batch>.md` (agreement, Cohen's kappa, can't-tell
and unanswered counts, each disagreement by clip) and keeps a copy with the batch. **Why.** DJ's
labels are the only labels; a second native listener gives the first measure of how far they can
be trusted, and the disagreements are where to listen again. The rater is on the team, so the consent
covers them hearing the recordings (DJ, 14 Dec). Not on tonalkit.tech: a public page would publish
volunteers' voices. **Cost if wrong.** Purge removes a batch and its report here (the key and the
report name the session), but not the copy the rater was sent: the page asks them to delete the folder
once they have saved their answers, and a purge after a batch went out has to be passed on to them by
hand. Agreement is measured against the corpus's current labels, so it mixes the rater's errors with DJ's.

### R134: New volunteers fill the gate first, then a hash sends about 40% to calib

**Decision.** Amends R70 for volunteers. `tkh intake` gives a new volunteer speaker `gate` while
the recorded corpora of the deck's lect under the data root hold fewer than 6 distinct `gate`
speakers; after that, sha256(`tonalkit.volunteer-split.v1/` + speaker id), first 8 bytes
big-endian, mod 100, sends buckets 0 to 39 to `calib` and the rest to `gate`
(`intake/split.py`). The split is decided once, at intake, and stored in `corpus.toml`: later
intakes and purges never move a speaker already in, and a corpus that will not load refuses the
intake rather than guess the count. Golden buckets are pinned by tests. **Why.** DJ's call (14 Dec):
the S1 gate needs speakers it has never fitted on before the fit gets more, and the fit needs more
than two speakers. A salted hash, not R69's, keeps the rule its own and versioned. **Cost if
wrong.** The count depends on the order sessions arrive and on purges before the gate filled, so the
6 may be reached a session early or late; a speaker can be moved by hand in `corpus.toml` (R82),
which changes what the next count sees. A purge of a gate speaker after the gate filled leaves it
at 5 and the hash keeps deciding.

### R135: `tkh pull` fetches the volunteer bucket over one reviewed HTTPS GET

**Decision.** `tkh pull` lists `quarantine/` and `inbox/` (uploads from before PR 33) in the R2
bucket `tonalkit-volunteer-uploads` through R2's S3 API and fetches each kit bundle whose key is
exactly `<prefix>/<deck>/<CODE>.zip` into `<data root>/inbox/tonalkit-<deck>-<CODE>.zip`, the kit's
own name, so `tkh purge` already removes it. A fetch is checked against the listing's size and,
for a single-part ETag, its MD5, and written to a temp name then renamed. It never fetches a session
in `purge-log.jsonl` (it names the bucket copy still to delete instead), one already in a corpus,
one under two decks, an object over the Worker's 40 MiB cap, or any other key. `--intake` runs
`tkh intake` on each and removes the inbox copy once it is in; a refused bundle stays. Credentials
come from `TONALKIT_R2_ACCOUNT_ID`, `TONALKIT_R2_ACCESS_KEY_ID` and `TONALKIT_R2_SECRET_ACCESS_KEY`
(an R2 token with Object Read only, on that bucket) and are never printed. SigV4 is written on the
standard library (`pull/sigv4.py`), pinned to AWS's worked example and to botocore's signature for
an R2 GET. `pull/transport.py` is R71's second reviewed exception: GET only, HTTPS only, only
`<32 hex>.r2.cloudflarestorage.com`, redirects refused, no request body. Nothing is deleted from the
bucket. **Why.** Uploads wait in the bucket (R131) and DJ needs one command on his Mac to bring them
to the data root; boto3 or a CLI would add a dependency or a `subprocess` that could send anything,
where this path can only fetch. **Cost if wrong.** A hand-written signer could drift from S3's rules
on an edge the tests miss (keys here are plain ASCII); the bucket keeps every object until a person
deletes it, so a purge still needs that deletion by hand, which the pull reminds of.

### R138: A second rater's disagreements are flags to listen again, never labels

**Decision.** `tkh rate import` stamps the kept `answers.json` with `imported_at`. `tkh review` reads
every rate batch of the corpus under the data root (`rate/flags.py`) and flags a clip while a rater
heard, on some syllable, a tone other than the one the manifest says now and no relabel decision on
it is newer than that import; an excluded clip is never flagged. Flagged clips come first on the
page, with what each rater heard, and the import and review commands say how many there are.
Nothing is written for a flag and no label changes: DJ listens, and any decision he exports and
applies (as the card, heard, unclear) clears it. An answers file imported before this has no
stamp, so its file time stands in. Purge already removes a batch that names the session (R133), so
the flags go with it. (R136 and R137 are taken by PRs 36 and 37.) **Why.** DJ's choice (14 Dec) over
"report only" and "two-rater consensus": `tkh relabel` rebuilds a row from the card plus the latest
decision, so writing the rater's tones as a decision would replace a heard-tones decision DJ already
made. **Cost if wrong.** A rater who is wrong on many clips puts them all at the top until DJ
decides each; there is no "dismiss" short of a decision. Consensus labels for the gate would need a
later ruling.

### R118: Purge removes review pages and relabel entries

**Decision.** `tkh purge` removes every `review/<corpus>/` page that mentions the session, the
session's entries in `relabels.jsonl` and any relabel manifest a killed run left; its closing
reminder names exported `relabels-*.json` files. On load, a review page drops the decisions the
browser kept about sessions its corpus no longer has. **Why.** Contracts §6 reserved review pages
for purge, and the log names clips. **Cost if wrong.** After any purge DJ runs `tkh review` again.

## Public corpora (S0.5)

### R121: A public corpus's sentences are their own clip set

**Decision.** Manifest rows from public corpora (`tkh adapt`) have `set = "sentence"`: label
`correct`, `produced_tones` equal to `intended.tones` (the transcript's spoken tones) and no pair
(the model refuses anything else); the adapters write no distractors and no deck card. `sentence`
is a manifest `ClipSet` value only: it is not a deck
`CardSet`, so no gate file can select it (a gate's `select.sets` are deck sets) and
`kit/schema` is unchanged. `tkh fit` reads sentences like any `correct` clip of a calib speaker.
`tkh eval` over a manifest with no gate clips issues no S1 verdict ("No S1 verdict"), counts
`diag_count` only by rank (there is no threshold), and reports a sentence diagnostic: the share
of syllables tonekit heard as the transcript's tone, and the sentences with no score. A relabel
of a sentence that heard other tones makes them its intended and produced tones (it stays one
correct reading). **Why.** Public sentences are neither gate pairs nor diagnostic cards: they are
fitting data with a known spoken reading, and the gate's verdict must never rest on them.
**Cost if wrong.** A gate that should measure on public sentences needs a new set in the deck
vocabulary and a gate rule for unpaired clips.

### R122: Public transcripts are read with the sandhi checker, and what they don't settle is dropped

**Decision.** `tkh adapt` reads each utterance's transcript (one hanzi and one numbered pinyin
syllable each) into the tones the speaker produced, with C0's sandhi checker (`context =
phrase`), on the transcript's own evidence. Surface markers are 一 written yí or yì and 不 written
bú; citation markers are tones the checker would change (3-3, 一 as yī or 不 as bù where sandhi
applies). Both in one transcript: dropped. No citation marker: the transcript is the spoken
reading, kept only if it is a checker reading of some citation it could be written from (一 and
不 restored, each 2 in a run of 2s before a 3 either a 2 or a sandhi'd 3) and none of those has
more than one native reading (R89: 2-2-3 and 3-2-3 could be 展览馆). Citation markers only: a
per-recording transcript (AISHELL-3) is dropped, since 3-3 there means no sandhi was heard or a
dictionary tone slipped in; a script transcript (THCHS-30) goes through the checker when it has
one native reading, its third-tone sandhi is inside a word (THCHS-30's first line gives the
words) and no 一 keeps its dictionary tone where sandhi applies (dates, numbers and ordinals keep
yī; the checker cannot tell them). Always dropped: erhua (儿 er5, an r-final syllable, `r5`), 一
or 不 before a neutral syllable, a 2 or 3 before its own reduplication in the neutral tone (想想,
姐姐), tokens that are not hanzi or pinyin syllables, syllables without a tone digit, lines that
do not line up (THCHS-30's phone line must agree on the tones). `tkh adapt` prints the count per
reason with example utterance ids. **Why.** A wrong produced tone in fitting data silently
poisons the templates, and the data is plentiful (AISHELL-3 has 88,035 utterances), so ambiguity
costs only rows. AISHELL-3's paper says its pinyin was transcribed per recording, reflecting the
actual readings; THCHS-30's pinyin is one transcript per sentence of the script (identical for
every speaker of its 1000 sentences), mixing dictionary and sandhi tones. **Cost if wrong.**
Rows lost: every 3-2-3 is dropped, true ones (我没有) too, and on THCHS-30's pinyin about three
quarters of the transcripts fall to one rule or another. Words whose neutral syllable is
lexically a third tone (哪里 nǎli or náli, 小姐) cannot be told from the text and stay a residual
risk, and THCHS-30's tones are the script's, never checked against each speaker.

### R123: `tkh adapt --max-syllables` defaults to 32

**Decision.** `tkh adapt` drops utterances of more than 32 syllables unless `--max-syllables`
says otherwise. **Why.** The length probe (`harness/scripts/length_probe.py` on
tonekit-testkit's fluent phrases of 4 to 48 syllables: four voices, six phrases per length and
voice, each level and with one Chao step of declination) found no length at which `tkh eval` or
`tkh fit`'s forced decode breaks down. Per syllable nothing changes with length: the forced
decode puts 96–100% of syllables on their true span and measures 95–100% as a shape at every
length, and `tkh eval` hears 94–100% of level phrases' syllables as spoken. Time grows with the
clip (the analysis, about 37 ms per syllable here; assessing and the forced decode take a few
ms). What falls is the share of clips with every syllable measured (scored by `tkh eval`, and
"clean" for the template fit), as a miss rate of about 0.4% per syllable compounds: 96% of level
phrases at 12 and 16 syllables, 92% at 24, 88% at 32, 83% at 48 (75% and 62% with declination
at 32 and 48). 32 keeps the length at which at most about one level clip in eight loses a
syllable, AISHELL-3's sentences (they average 3.5 s: 85 hours over 88,035 utterances, about 15
syllables) and about half of THCHS-30's (20 to 47 syllables). **Cost if wrong.** Synthetic phrases are easier than read sentences (no pauses, no
reset of the register within a sentence); a real-speech length effect would show as unscored or
misaligned long clips, and `--max-syllables` lowers the cap. Declination, not length, is what
cost tonekit's hearing in the probe (74–84% of syllables heard as spoken at every length with one
Chao of drift): the register pooled per speaker does not follow a sentence's drift.

### R124: Public speakers keep their ids, a hashed split and only documented metadata

**Decision.** Adapted speakers keep the corpus's ids (AISHELL-3 `SSB0005`, THCHS-30 `A11`) and
are split by hash (R69, R82); the corpus's own train/test split is not used. `background` and
`grew_up_hearing` are set only where the corpus documents them: AISHELL-3's speakers are
`native` (its paper: 218 native Mandarin speakers), and those whose `spk-info.txt` accent is
north or south grew up hearing it on the `mainland`; THCHS-30's (college students fluent in
standard Mandarin) have neither. No accent is stored, so graders use R82's default
(`cmn-standard`). Utterance and speaker ids that are not plain file names are dropped as
malformed. **Why.** Hashed splits keep held-out speakers out of every fit for good, and documented
metadata feeds the reports' per-background views without guessing. **Cost if wrong.** An
AISHELL-3 speaker with a strong regional accent is graded against `cmn-standard`, as every
mainland volunteer is.

### R125: No Common Voice adapter yet

**Decision.** `tkh adapt` reads AISHELL-3 and THCHS-30 only. A Common Voice (zh-CN) reader needs
a g2p for its text (pypinyin, MIT, already in the register as authoring code), a lower-trust mark
on its rows that `tkh fit` honours (a manifest field, or fit skipping `needs_listen` rows: a
contract change), and an MP3 decoder (a new dependency, or `afconvert`/`ffmpeg`), and the
register's own Common Voice row says its targets are auto-generated and then sampled by DJ.
**Why.** Every produced tone of a Common Voice row would be a g2p guess at polyphones and optional
neutral tones, with no transcript to check it against, while AISHELL-3 alone gives about 218
speakers with tones transcribed per recording, far more than the five or more calibration
speakers the template fit was waiting for. **Cost if wrong.** zh-TW and zh-HK speakers (Common
Voice is the register's only source of them) wait; adding the reader later is one more corpus
module plus the trust mark.

### R136: Native tone-ID counts every measured syllable, and the baseline also reads it as an argmax

**Decision.** `tkh eval` reports, beside R121's sentence accuracy (over heard syllables only),
native tone-ID: syllables heard as the transcript's tone over every measured syllable (neither
`NotMeasured` nor an R102 fallback), so a syllable heard as no tone counts as wrong, plus each
tone's recall and a confusion matrix ("Sentence tones"). `tkh eval --heard-threshold P` grades with
the `[pack]` table's heard_threshold replaced by P (the pack on disk is untouched; the report says
which applied), and P = 0 makes `heard` the most likely tone of every measured syllable.
`tkh adapt --per-speaker N` keeps each speaker's first N utterances, by id, whose audio converts.
`harness/scripts/native_baseline.py` adapts AISHELL-3, fits on its calib speakers, grades the seed
and fitted packs on dev (or heldout) at the pack's threshold and at 0, and writes `summary.md`
with the fitted argmax tone-ID against a bar (default 0.80; below it, the plan adds a small
supervised tone classifier as evidence). **Why.** At the shipped threshold of 0.6 an unsure
syllable is not heard, so accuracy over heard syllables flatters a pack that is often unsure;
counting it wrong and also reading the argmax brackets the real number. The argmax is the
standard tone-ID measure, so it is the one compared with the bar. Speaker variety matters more
than clips per speaker for a held-out number, and grading is single-threaded (about 0.6 s per
AISHELL-3 clip here), so `--per-speaker` buys all 218 speakers in hours rather than a day.
**Cost if wrong.** The bar is the plan's, not the spec's (the spec's P2 gate is 70% native tone-ID
for `yue`, and 80% is where its diagnosis trusts a supervised head); a fitted pack just under it
should be read with the per-tone table before anything is built. Argmax tone-ID ignores the
pack's priors on how sure to be, so it can rise while grading gets no better.


### R144: A public WAV with a whole data chunk is read even when its RIFF size overstates the file

**Decision.** `tkh adapt` reads a public corpus's WAV whose RIFF header declares more bytes than
the file holds, as long as its data chunk has every byte its own header declares (chunks walked by
the file's length). A data chunk cut short is dropped whatever the RIFF size says, including the
case scipy reads silently (an honest RIFF size around a short data chunk). Each "audio not
readable" drop now records why, and the tally prints the most common reasons. **Why.** scipy warns
"Reached EOF prematurely" both for a harmless overstated RIFF size and for a short data chunk, and
`strict_wav_warnings` refused both. On DJ's Mac (16 Dec) that dropped 59,450 of AISHELL-3's 88,035
utterances and left 18 of 218 speakers, without saying why. **Cost if wrong.** If the cause is
something else, the tally now names it, and the fix moves there. A file whose data chunk header is
itself a placeholder (0 or 0xFFFFFFFF) is still dropped.
### R126: The library is tonalkit

**Decision.** The library, its crates (`tonalkit`, `tonalkit-*`), the CLI binary, the Python module
(`tonalkit_py`), the Swift module and XCFramework (`Tonalkit`) and its public schema strings
(`"tonalkit.assessment.v1"`, `"tonalkit.lattice.v1"`) are named tonalkit. The recording kit's wire
formats and ids (`tonekit.session.v1`, `tonekit-s05-v1-*` bundle names, `kit/schema/`), the
harness package `tonekit_harness`, its `tkh` command, `TONEKIT_DATA` and the harness's own file
schemas (`tonekit.relabels.v1`, `tonekit.eval-results.v1`, `tonekit.review-page.v1`) keep their
names. Dated documents (`docs/research/`, `docs/superpowers/`, `docs/s05/`) and earlier entries
here keep the old name. **Why.** The brand matches tonalkit.tech and the repository. `tonekit`
collides with guitar-tone and fitness products. `tōnkit` was rejected: package registries are
ASCII-only and the npm name `tonkit` is taken. The kit and harness ids stay because volunteers'
existing bundles must still pass intake and existing data must still read. **Cost if wrong.**
Two names live in the tree until the harness and kit ids are migrated; anyone searching for
`tonekit` in old documents has to know it is the same library. A later rename of the kit ids
needs a versioned schema (`v2`) and intake that reads both.

### R129: Seed packs for Cantonese, Yoruba and English intonation

**Decision.** The demo gets three packs beyond Mandarin, each a seed (citation tone letters from
the literature, the engine's default calibration, no recordings): `yue` (Hong Kong Cantonese, the
six Jyutping tones), `yor` (Standard Yoruba, H M L with the H-after-L rise, L-after-H fall and
final L lowering as accent rules) and `eng` (English intonation, read as a per-syllable pitch
target: nuclear fall, final rise, high, mid, post-focus low). Cantonese was chosen over
Vietnamese: its six tones differ in pitch alone, so the existing schema maps all of them with no
engine change, where Vietnamese ngã and nặng are told apart by glottalisation, which the engine
models only as fitted creaky-tail evidence it has no data for. `yue`'s tolerance is tighter than
`cmn`'s (contour 0.5, onset 0.6, offset 0.5 against 0.7, 0.8, 0.8): at Mandarin's widths a
synthetic citation tone 4 (21) and tone 5 (23) were heard as tone 6 (22), because a one-step
difference in offset barely moved the likelihood and the prior decided. 0.5/0.6/0.5 is the widest
tried that hears every citation contour as itself for a low, a mid and a high synthetic voice.
English needs no new scoring path for the demo; a phrase-level intonation model is future work.
**Why.** The grant demo should show the engine is language-agnostic data, and show honestly how
far each language has to go. **Cost if wrong.** Real Cantonese level tones depend on the
register, and a cold start on a short clip has little of it, so 3 and 6 may be confused on real
speech; the tighter tolerance also grades real speakers more harshly. The English pack may
reward a reading of a sentence that native listeners would not hear as the intended focus. All
three need recordings and a fit before any claim beyond "it runs".

### R130: The volunteer kit is served at tonalkit.tech/contribute/, unchanged

**Decision.** `site/build.ts` runs `kit/assemble-site.sh` into `dist/contribute/`, so the kit
volunteers use is the same files, byte for byte, as `kit/` (the landing page links to it). The
kit keeps its share-sheet delivery: no upload endpoint, so every promise in `kit/PROMISES.md`
stands and the consent stays v1. The site-wide `/*` CSP has no `media-src blob:`, which the kit
needs to play a take back, and browsers enforce every policy they get, so the build appends a
`/contribute/*` block to `_headers` that detaches the site's CSP and sends the kit's own meta
policy as a header, plus `object-src 'none'` and `frame-ancestors 'none'`, with
`X-Robots-Tag: noindex, nofollow`. The site deploys on every change under `kit/`.
**Why.** One link on the project's own domain for the 15 Dec push, with no new data path and no
consent change. **Cost if wrong.** The kit now deploys with the site, so a change to `kit/app/`
can reach a volunteer mid-session (R84 deployed by hand to avoid that): a session in progress on
the old GitHub Pages origin stays there, and kit changes should wait for quiet periods. The kit
shares an origin with the demo and docs, so a future script on the site could read the kit's
IndexedDB; the site has no third-party script today and its CSP forbids one.

### R131: Volunteers can send their recordings straight to a private R2 bucket (consent v2)

**Decision.** The kit's done screen gets a Send button (`uploadBundle`, `kit/app/export.js`) that
POSTs the bundle to `/contribute/upload`, the one path tonalkit.tech's Worker runs first
(`site/src/worker.ts`); Share and the download stay as the other way. The Worker checks the
request (same origin, `application/zip`, a declared length under 40 MiB, a kit bundle name),
rate-limits it per address in memory (6 a minute per Cloudflare location), and stores only what
is exactly a kit bundle: the zip holds `session.json` then the clips it lists and nothing else;
`session.json` has the contract's fields and fixed answers only, names a deck we published (id,
sha256 of its bytes, approved card ids, from `src/upload/known-decks.json`, which
`gen-decks.ts` writes and a test keeps current), and a consent of v2 or later; every clip is
16 kHz mono 16-bit PCM, louder than -60 dBFS, 0.05 to 30.5 s, and matches the duration and peak
`session.json` gives it. A bundle the kit's own code builds is tested to pass. It goes to the R2 bucket
`tonalkit-volunteer-uploads` as `quarantine/<deck>/<code>.zip`, so sending again replaces it. The only
metadata is the consent version. The Worker has request logs off and never stores the address.
The consent becomes v2.0.0: it names Send, Cloudflare and that nothing about the sender is kept.
Send is offered only to a session agreed under v2 or later (`canUpload`); a v1 session still sees
Share alone. The consent's word cap moves from 350 to 370 for the new bullet.
**Why.** The share sheet asks a volunteer to pick an app and a recipient and send a few MB, which
loses people; DJ chose share-sheet first and upload after (14 Dec). **Cost if wrong.** A public
endpoint can be fed junk: the checks keep out anything that isn't exactly a kit bundle, but a
determined sender can still script the kit's format (it is public) up to the rate limit, which is
per location and approximate; everything waits in `quarantine/` for a person. Turnstile was not
added: it runs Cloudflare's challenge script in the page and scores the browser on signals it
collects, which the consent would have to name, and it breaks the CSP's no-third-party rule. Cloudflare sees each request in transit under its own terms, which the
consent states only as "Cloudflare, which hosts this site". A purge must now also delete the
bucket's object (PROMISES, team routine).

### R143: Yoruba volunteers record a tone-marked deck through the same kit

**Decision.** The kit records any lect its decks name (`kit/app/lects.js`); Mandarin stays the
default and unchanged. A deck's `lect` picks the copy (`kit/copy.<lect>.json`), the consent
(`kit/CONSENT.<lect>.md`) and the background questions, and a link's `?deck=` id hints it
(`yor-v1` is yor) so the first screens already speak it. Yoruba asks two questions, both
declinable: speaker background and a country-sized place (Nigeria, Benin or Togo, elsewhere);
`script` is `latin` and `reading` `tone_marks`, fixed, since cards always show every tone mark. The
session enums gain those values; the server checks a bundle's answers against its deck's lect. The
Yoruba consent is v2.0.0 like Mandarin's because its promise sections are the Mandarin ones byte for
byte (a test holds that); only what is recorded and why differ, and the session's deck says which
text was shown. The deck `yor-v1` (39 cards: register bá ba bà ×8, seven minimal tone sets read on
their own, ten of the same words in two-word phrases) is built by `tkh deck build --sources
kit/deck/yor-sources`; every card's tones are read off its text's tone marks (`contracts.yoruba`:
acute H, grave L, macron or none M; every vowel a syllable; a nasal a syllable when marked or
word-initial before a consonant), and `contracts.lects` gains yor with no sandhi (the pack's
contextual realisations are acoustic). It has no gate or error cards: a natural phrase whose one
wrong tone makes it wrong needs a native author. Nothing is approved until a native speaker reads
the audit sheet (R91), and tonalkit.tech/yoruba/ and the home page's line open the kit only once
every card is. **Why.** A native Yoruba volunteer will recruit speakers (DJ, 16 Dec), and the yor
seed pack (R129) needs real voices; recruiting runs on WhatsApp and Android phones, so the copy
names Chrome as well as Safari and a link previews as an invitation. Phrases put each noun first
because Yoruba often drops one of two vowels that meet across a word boundary, which would break the
syllable count. **Cost if wrong.** The words, tones and glosses are written from the literature,
not by a speaker: a wrong mark grades a native reading as wrong, which is why approval gates the
link. The kit's flow was built and tested on iPhone Safari; Android Chrome is not yet tried on a
device. Yoruba intake (`tkh pull`, the R134 split) has not been run on a Yoruba bundle.

### R148: The contribute page has a language switch, and each language keeps its own session

**Decision.** The kit shows one tab per language in `kit/app/lects.js`, sorted by English name and
labelled in the language itself too. A tab is a link to that language's deck. A language is open once
every card of its deck is approved (the rule R143 set for tonalkit.tech/yoruba/); until then its tab
says "Being checked" and opens a page that says so, instead of the "Something went wrong" a direct
`?deck=yor-v1` link gave. A deck that can't be read has no tab. A link with a deck opens its
language. One without resumes the only language with recordings on the phone, else opens the only
open language, else asks which: no language is the default once two are open (DJ, 16 Dec: public
copy never ranks languages). The switch hides on the microphone check and the cards, where a stray
tap would end a take. The phone's storage gets one session and set of takes per language; Mandarin
keeps the old keys, so a session begun before this resumes. "Delete from this phone" and `?new=1`
clear only the language on screen. Adding a language is an entry in `lects.js`, its copy, consent
and deck; `kit/assemble-site.sh` picks the files up by name.
**Why.** There was no switch: the site's Contribute buttons opened the Mandarin cards without
naming the language, and with a Mandarin session on the phone the Yoruba link silently resumed
Mandarin. One shared slot would have forced a choice between losing takes and refusing to switch.
**Cost if wrong.** Someone who records two languages must delete each; the delete text says "your
recordings" and does not name the language. Once Yoruba opens, a plain /contribute/ link costs a
new Mandarin volunteer one more tap. Every visit fetches every language's deck, 30 to 50 KB each
before compression, which will want an index file if there are ever many.

### R149: A draft deck is open for recording before a native speaker has approved it

**Decision.** A deck's `[deck]` table may say `draft = true` (`DeckMeta.draft`). The kit then shows
volunteers every card, tonalkit.tech opens the language, and the upload server lists every card as
known. No card is marked approved: approval stays a native speaker's (R91), and
`tkh deck check --ship` refuses a draft. `yor-v1` is one. Its welcome text says the cards are a first
draft and asks for a wrong-looking card to be skipped; skips are already in the bundle, by card.
Intake takes a draft's unapproved cards, flags each clip `needs_listen`, and says so. A listener's
decision in `tkh review` clears the flag, and `tkh fit` leaves out any clip still carrying it. Intake
also now checks a deck against its own lect's pack; it used Mandarin's, so it refused every Yoruba
bundle. A published deck never changes, because a phone may send days later and the server and
intake match its exact bytes. A correction or an approval makes the next deck: change `id` and
`version` in the sources' `meta.toml`, run `tkh deck build`, point `lects.js` at it, run
`gen-decks.ts`, and keep the old file. This amends R143, which kept the link closed.
**Why.** DJ, 25 Dec: a stand-in that people can use now, refined by their input, beats a page that
says to come back. **Cost if wrong.** A volunteer may read a word whose marks or gloss are wrong, and
that take is only useful once someone relabels it. A skip is a hint, not a verdict: "Finish and send
what I have" counts every card left as skipped too. Each clip names its deck and card, and the
session's hash names the exact version, so those takes can be found.

## Process

One line each; these rulings shaped the workflow, not the library.

- **R6, R15:** Tasks that shared a file ran one after the other, and independent ones ran in
  parallel in their own git worktrees and branches.
- **R13, R18, R29:** Work that an interrupted session left behind unreviewed was redone from the
  written task description, keeping only what met it, rather than trusted as it stood.
- **R31, R45, R49:** Work proceeds one task at a time, on its own branch, split into units that
  commit after each green group of tests with a progress note, so an interruption costs minutes and
  a unit resumes from its branch.
- **R40:** Commit trailers keep each author's own model attribution; history is not rewritten.
- **R54:** The final fix wave was split into two lanes that touch disjoint files and run in
  parallel: decoder and Rust robustness in one, harness, registers, CI and documentation in the
  other, followed by one scoped re-review over both.
- **R57:** The last review findings were fixed in one batch checked by the full gates and a reading
  of the diff, not by another review round.
