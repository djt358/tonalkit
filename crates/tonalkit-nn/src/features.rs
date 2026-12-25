//! The model's input, built from an analysis: feature set `tone-features-v1` (R141) and its
//! wider variants (R148, [`FeatureSet`]).
//!
//! Training (the harness, through `tonalkit-py`) and inference call this one function, so the
//! model sees at run time exactly the numbers it was trained on.
//!
//! For each syllable span, the window is the previous, the target and the next span, each
//! resampled to [`SPAN_FRAMES`] frames by nearest frame (no interpolation, so an unvoiced frame
//! stays unvoiced), [`FRAMES`] in all. Channels, channel-major:
//!
//! 0. pitch: the frame's Chao value in the register, less 3 (so the register's middle is 0),
//!    clamped to ±[`LIMIT`]; 0 when the frame has no pitch.
//! 1. voicing: the frame's `voiced_p` in [0, 1]; 0 when it has no pitch.
//! 2. Δpitch: channel 0 less the previous frame's, within a block, when both have a pitch; else 0.
//! 3. energy: (dB − the utterance's loudest frame) / 20, in [−5, 0]; −5 off the track.
//! 4. target: 1 on the target block's frames, else 0.
//!
//! A neighbour that does not exist (the first or last syllable) or has an empty span is a silent
//! block: every channel 0 but energy, which is −5.
//!
//! Scalars, in order: duration (s); pause before and after (s, at most [`MAX_PAUSE_S`], and that
//! at an utterance edge); then the target's tone shape ([`tonalkit_shape::extract`]): onset − 3,
//! offset − 3, slope / 10 (Chao per second), curvature, turning point (−1 if none), range and f0
//! confidence. A span whose shape can't be measured has 0 for each of those but turning point
//! (−1). Every value is finite and clamped to ±[`LIMIT`].
//!
//! The wider sets (R148) add to that and change nothing in it, so v1's input is a slice of every
//! other set's, and one export made with the widest set trains every arm of an ablation:
//!
//! - **context 2**: two blocks of context each side, not one ([`FeatureSet::frames`] 160); the
//!   target is the middle block. The scalars stay v1's.
//! - **spectral**: two more channels after the five. 5: the frame's sonority (the share of its
//!   energy between 150 Hz and 2 kHz) in [0, 1]. 6: its low-band share (50 to 300 Hz) less the
//!   median of the utterance's vowel frames (sonority at least [`VOWEL_SONORITY`]), in [−1, 1]; with
//!   no vowel frame the median is 0. Both are 0 in a silent block, off the end of a track, for a
//!   non-finite value, and throughout in an analysis without the track.

use tonalkit_core::{Analysis, F0Frame, Register, TbuSpan};
use tonalkit_shape::{extract, hz_to_st, st_to_chao};

use crate::ToneInput;

/// The id a weights file trained on these features declares in `tonalkit.features`.
pub const FEATURES: &str = "tone-features-v1";
/// Frames per span after resampling.
pub const SPAN_FRAMES: usize = 32;
/// Frames per window: previous, target and next span.
pub const FRAMES: usize = 3 * SPAN_FRAMES;
/// Channels per frame.
pub const CHANNELS: usize = 5;
/// Per-syllable scalars.
pub const SCALARS: usize = 10;
/// Every feature and scalar lies in `[-LIMIT, LIMIT]`.
pub const LIMIT: f32 = 10.0;
/// Longest pause counted, in seconds; also the pause at an utterance edge.
pub const MAX_PAUSE_S: f32 = 1.0;

/// The target channel, in every set.
pub const TARGET_CHANNEL: usize = 4;
/// The sonority channel of a spectral set.
pub const SONORITY_CHANNEL: usize = 5;
/// The low-band channel of a spectral set.
pub const LOW_BAND_CHANNEL: usize = 6;
/// A frame whose sonority is at least this is a vowel, for the low band's reference.
pub const VOWEL_SONORITY: f32 = 0.5;

/// Which input a model reads (R148): how many blocks of context each side of the target (1 or 2)
/// and whether the two spectral channels follow the five of v1. Its [`id`](Self::id) is what a
/// weights file declares in `tonalkit.features`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct FeatureSet {
    context: usize,
    spectral: bool,
}

impl FeatureSet {
    /// `tone-features-v1`.
    pub const V1: FeatureSet = FeatureSet {
        context: 1,
        spectral: false,
    };
    /// v1 and the spectral channels.
    pub const SPECTRAL: FeatureSet = FeatureSet {
        context: 1,
        spectral: true,
    };
    /// v1 with two blocks of context each side.
    pub const CONTEXT2: FeatureSet = FeatureSet {
        context: 2,
        spectral: false,
    };
    /// Both: what an export holds, since every other set is a slice of it.
    pub const FULL: FeatureSet = FeatureSet {
        context: 2,
        spectral: true,
    };
    const ALL: [FeatureSet; 4] = [Self::V1, Self::SPECTRAL, Self::CONTEXT2, Self::FULL];

    pub fn id(self) -> &'static str {
        match (self.context, self.spectral) {
            (1, false) => FEATURES,
            (1, true) => "tone-features-v2-spectral",
            (_, false) => "tone-features-v2-context2",
            (_, true) => "tone-features-v2-context2-spectral",
        }
    }

    /// The set with this id, if any.
    pub fn from_id(id: &str) -> Option<FeatureSet> {
        Self::ALL.into_iter().find(|s| s.id() == id)
    }

    /// Blocks of context each side of the target.
    pub fn context(self) -> usize {
        self.context
    }

    pub fn spectral(self) -> bool {
        self.spectral
    }

    pub fn channels(self) -> usize {
        if self.spectral {
            CHANNELS + 2
        } else {
            CHANNELS
        }
    }

    pub fn frames(self) -> usize {
        (2 * self.context + 1) * SPAN_FRAMES
    }
}

const SILENT_ENERGY: f32 = -5.0;
const FRAME_S: f32 = 0.01;
const CHAO_MID: f32 = 3.0;

/// One input per span, in order: `None` for an empty span (nothing to pool), else the window
/// around it. `register` is the one the utterance is graded with (`tonalkit::grading_register`).
/// The v1 set: [`syllable_inputs_with`] takes another.
pub fn syllable_inputs(
    a: &Analysis,
    register: &Register,
    spans: &[TbuSpan],
) -> Vec<Option<ToneInput>> {
    syllable_inputs_with(a, register, spans, FeatureSet::V1)
}

/// [`syllable_inputs`] for any [`FeatureSet`].
pub fn syllable_inputs_with(
    a: &Analysis,
    register: &Register,
    spans: &[TbuSpan],
    set: FeatureSet,
) -> Vec<Option<ToneInput>> {
    let loudest = a
        .energy
        .db
        .iter()
        .copied()
        .filter(|v| v.is_finite())
        .fold(None, |m: Option<f32>, v| Some(m.map_or(v, |m| m.max(v))));
    let track = Track {
        a,
        r: register,
        loudest,
        vowel_low: if set.spectral { vowel_low_band(a) } else { 0.0 },
        channels: set.channels(),
    };
    let ctx = set.context as isize;
    spans
        .iter()
        .enumerate()
        .map(|(i, span)| {
            if is_empty(span) {
                return None;
            }
            let blocks: Vec<Vec<[f32; SPAN_FRAMES]>> = (-ctx..=ctx)
                .map(|d| {
                    let at = usize::try_from(i as isize + d).ok();
                    match at.and_then(|j| spans.get(j)).filter(|s| !is_empty(s)) {
                        Some(s) => track.block(s, d == 0),
                        None => track.silent(),
                    }
                })
                .collect();
            let frames = set.frames();
            let mut features = Vec::with_capacity(set.channels() * frames);
            for ch in 0..set.channels() {
                for b in &blocks {
                    features.extend_from_slice(&b[ch]);
                }
            }
            let mid = set.context * SPAN_FRAMES;
            let target = (0..frames)
                .map(|f| (mid..mid + SPAN_FRAMES).contains(&f))
                .collect();
            Some(ToneInput {
                features,
                target,
                scalars: scalars(a, register, spans, i),
            })
        })
        .collect()
}

/// The median low-band share of the utterance's vowel frames, 0 if it has none.
fn vowel_low_band(a: &Analysis) -> f32 {
    let mut v: Vec<f32> = a
        .sonority
        .iter()
        .zip(&a.low_band)
        .filter(|(s, l)| s.is_finite() && **s >= VOWEL_SONORITY && l.is_finite())
        .map(|(_, l)| l.clamp(0.0, 1.0))
        .collect();
    if v.is_empty() {
        return 0.0;
    }
    v.sort_by(f32::total_cmp);
    let n = v.len();
    if n % 2 == 1 {
        v[n / 2]
    } else {
        (v[n / 2 - 1] + v[n / 2]) / 2.0
    }
}

struct Track<'a> {
    a: &'a Analysis,
    r: &'a Register,
    loudest: Option<f32>,
    vowel_low: f32,
    channels: usize,
}

impl Track<'_> {
    fn silent(&self) -> Vec<[f32; SPAN_FRAMES]> {
        let mut b = vec![[0.0; SPAN_FRAMES]; self.channels];
        b[3] = [SILENT_ENERGY; SPAN_FRAMES];
        b
    }

    fn block(&self, s: &TbuSpan, target: bool) -> Vec<[f32; SPAN_FRAMES]> {
        let mut b = span_block(self.a, self.r, self.loudest, s, target).to_vec();
        if self.channels > CHANNELS {
            let (start, len) = (
                s.start_frame as usize,
                (s.end_frame - s.start_frame) as usize,
            );
            let at = |track: &[f32], f: usize| track.get(f).copied().filter(|v| v.is_finite());
            let mut son = [0.0; SPAN_FRAMES];
            let mut low = [0.0; SPAN_FRAMES];
            for j in 0..SPAN_FRAMES {
                let f = source_frame(start, len, j);
                son[j] = at(&self.a.sonority, f).map_or(0.0, |v| v.clamp(0.0, 1.0));
                low[j] =
                    at(&self.a.low_band, f).map_or(0.0, |v| (v - self.vowel_low).clamp(-1.0, 1.0));
            }
            b.push(son);
            b.push(low);
        }
        b
    }
}

fn is_empty(s: &TbuSpan) -> bool {
    s.end_frame <= s.start_frame
}

/// The source frame of resampled frame `j` of a span `len` frames long: the nearest to its centre.
fn source_frame(start: usize, len: usize, j: usize) -> usize {
    start + (2 * j + 1) * len / (2 * SPAN_FRAMES)
}

fn pitch_of(frame: &F0Frame, r: &Register) -> Option<(f32, f32)> {
    let hz = frame.hz.filter(|h| h.is_finite() && *h > 0.0)?;
    let chao = st_to_chao(hz_to_st(hz), r) - CHAO_MID;
    let voiced_p = if frame.voiced_p.is_finite() {
        frame.voiced_p.clamp(0.0, 1.0)
    } else {
        0.0
    };
    chao.is_finite()
        .then(|| (chao.clamp(-LIMIT, LIMIT), voiced_p))
}

fn span_block(
    a: &Analysis,
    r: &Register,
    loudest: Option<f32>,
    s: &TbuSpan,
    target: bool,
) -> [[f32; SPAN_FRAMES]; CHANNELS] {
    let mut b = [[0.0; SPAN_FRAMES]; CHANNELS];
    let (start, len) = (
        s.start_frame as usize,
        (s.end_frame - s.start_frame) as usize,
    );
    let mut prev: Option<f32> = None;
    // `j` indexes the same frame of all five channel rows, which no single iterator covers.
    #[allow(clippy::needless_range_loop)]
    for j in 0..SPAN_FRAMES {
        let f = source_frame(start, len, j);
        let pitch = a.f0.frames.get(f).and_then(|fr| pitch_of(fr, r));
        if let Some((chao, voiced_p)) = pitch {
            b[0][j] = chao;
            b[1][j] = voiced_p;
            if let Some(p) = prev {
                b[2][j] = (chao - p).clamp(-LIMIT, LIMIT);
            }
        }
        prev = pitch.map(|(c, _)| c);
        b[3][j] = match (
            a.energy.db.get(f).copied().filter(|v| v.is_finite()),
            loudest,
        ) {
            (Some(db), Some(max)) => ((db - max) / 20.0).clamp(SILENT_ENERGY, 0.0),
            _ => SILENT_ENERGY,
        };
        b[4][j] = if target { 1.0 } else { 0.0 };
    }
    b
}

fn scalars(a: &Analysis, r: &Register, spans: &[TbuSpan], i: usize) -> Vec<f32> {
    let s = &spans[i];
    let gap = |from: u32, to: u32| (to.saturating_sub(from) as f32 * FRAME_S).min(MAX_PAUSE_S);
    let before = match i.checked_sub(1).map(|p| &spans[p]).filter(|p| !is_empty(p)) {
        Some(p) => gap(p.end_frame, s.start_frame),
        None => MAX_PAUSE_S,
    };
    let after = match spans.get(i + 1).filter(|n| !is_empty(n)) {
        Some(n) => gap(s.end_frame, n.start_frame),
        None => MAX_PAUSE_S,
    };
    let duration = (s.end_frame - s.start_frame) as f32 * FRAME_S;
    let shape = match extract(&a.f0, s, r) {
        Ok(e) => {
            let sh = e.shape;
            [
                sh.onset - CHAO_MID,
                sh.offset - CHAO_MID,
                sh.slope / 10.0,
                sh.curvature,
                sh.turning_point.unwrap_or(-1.0),
                sh.range,
                sh.f0_confidence,
            ]
        }
        Err(_) => [0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0],
    };
    [duration, before, after]
        .into_iter()
        .chain(shape)
        .map(|v| {
            if v.is_finite() {
                v.clamp(-LIMIT, LIMIT)
            } else {
                0.0
            }
        })
        .collect()
}

#[cfg(test)]
mod tests;
