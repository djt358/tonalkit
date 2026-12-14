//! `explain`: what a readout draws for one graded utterance (ruling R128).

use tonalkit_core::{
    Analysis, AssessError, Explanation, MeasureStatus, PitchPoint, SyllableExplanation,
    CONTOUR_POINTS, EXPLAIN_SCHEMA, HOP, SAMPLE_RATE,
};
use tonalkit_decode::{grading_register, syllable_evidence};
use tonalkit_pack::{Expectation, LanguagePack};
use tonalkit_shape::{hz_to_st, st_to_chao};

use crate::assess::{assess, AssessRequest};

/// Milliseconds per analysis frame.
const FRAME_MS: u32 = (HOP as u32) * 1000 / SAMPLE_RATE;

/// Explains the grading of `req.intended` in `a`: the pitch track, and per syllable where it was
/// measured, the contour it was judged on, the contour expected there, and its grade.
///
/// - `pitch` has one point per f0 frame: its Chao value in the analysis's register (`None` when
///   the frame is unvoiced) and its voicing probability.
/// - Spans, measured contours and contexts are those of closed-set decoding of the intended
///   candidate ([`tonalkit_decode::syllable_evidence`]). `measured` is `None` for a syllable that
///   was not measured or has no contour (an unpitched one).
/// - `target` is the weight-averaged contour of the pack's expectation for the target in that
///   context, lexical variants and imprint style included: what `assess` grades against.
/// - `p_correct`, `heard`, `deltas`, `status` (from `measured`), `overall`, `intended_rank` and
///   `register_update` are `assess`'s for the same request.
///
/// # Errors
///
/// Exactly `assess`'s, which runs first.
pub fn explain(
    a: &Analysis,
    pack: &LanguagePack,
    req: &AssessRequest,
) -> Result<Explanation, AssessError> {
    let assessment = assess(a, pack, req)?;
    let evidence = syllable_evidence(a, pack, &req.grading, &req.intended)?;

    let mut syllables = Vec::with_capacity(evidence.len());
    for ((target, graded), ev) in req
        .intended
        .targets
        .iter()
        .zip(&assessment.syllables)
        .zip(&evidence)
    {
        let status = MeasureStatus::from(&graded.measured);
        let measured = ev
            .shape
            .as_ref()
            .map(|shape| shape.contour.clone())
            .filter(|c| status != MeasureStatus::NotMeasured && c.iter().all(|v| v.is_finite()));
        syllables.push(SyllableExplanation {
            label: target.label.clone(),
            expected: graded.expected.clone(),
            heard: graded.heard.clone(),
            p_correct: graded.p_correct,
            start_ms: frame_to_ms(ev.span.start_frame),
            end_ms: frame_to_ms(ev.span.end_frame),
            measured,
            target: mean_contour(&ev.expectation),
            deltas: graded.deltas.clone(),
            status,
        });
    }

    let frames = u32::try_from(a.f0.frames.len()).unwrap_or(u32::MAX);
    // The register the syllables were graded against, so the trace and the shapes agree (R137).
    let register = grading_register(a);
    let pitch =
        a.f0.frames
            .iter()
            .enumerate()
            .map(|(i, frame)| PitchPoint {
                t_ms: (i as f64 * f64::from(FRAME_MS)) as f32,
                chao: frame
                    .hz
                    .filter(|hz| hz.is_finite() && *hz > 0.0)
                    .map(|hz| st_to_chao(hz_to_st(hz), &register))
                    .filter(|c| c.is_finite()),
                voiced_p: if frame.voiced_p.is_finite() {
                    frame.voiced_p
                } else {
                    0.0
                },
            })
            .collect();

    Ok(Explanation {
        schema: EXPLAIN_SCHEMA.to_owned(),
        frame_ms: FRAME_MS,
        duration_ms: frame_to_ms(frames),
        pitch,
        syllables,
        overall: assessment.overall,
        intended_rank: assessment.intended_rank,
        register_update: assessment.register_update,
    })
}

/// A frame index's start time in milliseconds, in f64: an untrusted Analysis can have enough
/// frames for `frame * FRAME_MS` to overflow u32.
fn frame_to_ms(frame: u32) -> f32 {
    (f64::from(frame) * f64::from(FRAME_MS)) as f32
}

/// The components' contours averaged by weight (a loaded pack's weights sum to 1), point by point.
fn mean_contour(e: &Expectation) -> Vec<f32> {
    let total: f64 = e.components.iter().map(|c| f64::from(c.weight)).sum();
    (0..CONTOUR_POINTS)
        .map(|k| {
            let sum: f64 = e
                .components
                .iter()
                .map(|c| f64::from(c.weight) * f64::from(c.contour[k]))
                .sum();
            if total > 0.0 {
                (sum / total) as f32
            } else {
                0.0
            }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frame_times_of_a_huge_untrusted_analysis_do_not_overflow() {
        // An Analysis is untrusted JSON (WASM, Python): its frame count can be anything that
        // fits in memory, and u32::MAX / 10 frames times 10 ms overflows u32.
        for frame in [u32::MAX / 10, u32::MAX / 10 + 1, u32::MAX - 1, u32::MAX] {
            let ms = frame_to_ms(frame);
            assert!(ms.is_finite());
            let want = f64::from(frame) * f64::from(FRAME_MS);
            assert!(
                (f64::from(ms) - want).abs() <= want * 1e-6,
                "{frame}: {ms} != {want}"
            );
        }
    }

    #[test]
    fn frame_times_are_exact_on_the_ordinary_grid() {
        assert_eq!(frame_to_ms(0), 0.0);
        assert_eq!(frame_to_ms(1), 10.0);
        assert_eq!(frame_to_ms(134), 1340.0);
    }
}
