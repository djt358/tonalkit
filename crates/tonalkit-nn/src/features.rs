//! The model's input, built from an analysis: feature set `tone-features-v1` (R141).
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

const SILENT_ENERGY: f32 = -5.0;
const FRAME_S: f32 = 0.01;
const CHAO_MID: f32 = 3.0;

/// One input per span, in order: `None` for an empty span (nothing to pool), else the window
/// around it. `register` is the one the utterance is graded with (`tonalkit::grading_register`).
pub fn syllable_inputs(
    a: &Analysis,
    register: &Register,
    spans: &[TbuSpan],
) -> Vec<Option<ToneInput>> {
    let loudest = a
        .energy
        .db
        .iter()
        .copied()
        .filter(|v| v.is_finite())
        .fold(None, |m: Option<f32>, v| Some(m.map_or(v, |m| m.max(v))));
    let block = |i: Option<usize>, target: bool| -> [[f32; SPAN_FRAMES]; CHANNELS] {
        match i.and_then(|i| spans.get(i)).filter(|s| !is_empty(s)) {
            Some(s) => span_block(a, register, loudest, s, target),
            None => silent_block(),
        }
    };
    spans
        .iter()
        .enumerate()
        .map(|(i, span)| {
            if is_empty(span) {
                return None;
            }
            let blocks = [
                block(i.checked_sub(1), false),
                block(Some(i), true),
                block(Some(i + 1), false),
            ];
            let mut features = Vec::with_capacity(CHANNELS * FRAMES);
            for ch in 0..CHANNELS {
                for b in &blocks {
                    features.extend_from_slice(&b[ch]);
                }
            }
            let target = (0..FRAMES)
                .map(|f| (SPAN_FRAMES..2 * SPAN_FRAMES).contains(&f))
                .collect();
            Some(ToneInput {
                features,
                target,
                scalars: scalars(a, register, spans, i),
            })
        })
        .collect()
}

fn is_empty(s: &TbuSpan) -> bool {
    s.end_frame <= s.start_frame
}

fn silent_block() -> [[f32; SPAN_FRAMES]; CHANNELS] {
    let mut b = [[0.0; SPAN_FRAMES]; CHANNELS];
    b[3] = [SILENT_ENERGY; SPAN_FRAMES];
    b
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
