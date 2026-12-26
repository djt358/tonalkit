//! Closed-set decoding of any syllable count and the open tone lattice (spec §7.2–7.3).
//!
//! - [`decode`] scores caller candidates of *any* length against the whole utterance: a segmental
//!   DP over the analysis's boundary candidates places each candidate's targets on syllables, one
//!   nucleus each (ruling R33), scoring each by its LLR against a background of all tones plus a
//!   log-duration prior, and charges what it leaves unused (hesitations, restarts, extra words)
//!   as filler per speech frame plus an insertion per nucleus. Candidates compete in one softmax
//!   with a null "something else was said" competitor.
//! - Tone evidence is per nucleus (ruling R50): one shape each, on its tone-bearing unit, shared
//!   by every candidate, the null competitor and the lattice, so no reading chooses its frames.
//! - [`lattice`] gives one tone-bearing unit per nucleus with per-tone likelihoods and posteriors
//!   from forward–backward over (previous tone, current tone), so context-dependent realisations
//!   (the neutral tone, the half third) are scored in context.
//!
//! Every f32 either returns is finite (ruling R12): log-values are clamped to `±1.0e6`.

#![forbid(unsafe_code)]

mod cache;
mod closed;
mod duration;
mod evidence;
mod lattice;
mod null;

use tonalkit_core::{
    Analysis, AssessError, Candidate, DecodeResult, GradingTarget, Register, RegisterSource,
    TbuSpan, ToneId, ToneLattice, ToneShape,
};
use tonalkit_pack::{Expectation, LanguagePack, PackError, TargetContext};

use crate::closed::Decoder;

/// The register every shape of `a` is normalised by (ruling R137): a given register, moved while
/// it is cold toward the utterance's own range ([`tonalkit_shape::grading_register`], the nuclei
/// counting as its syllables), or the utterance's cold start as it is. `a.register` stays what
/// the caller gave, so `register_update` and the rolling registers learn from the utterance once.
pub fn grading_register(a: &Analysis) -> Register {
    match a.register_source {
        RegisterSource::Given => {
            tonalkit_shape::grading_register(&a.register, &a.voiced_st, count_u32(a.nuclei.len()))
        }
        RegisterSource::ColdStart => a.register.clone(),
    }
}

/// Log-values are clamped into `[-LOG_CLAMP, LOG_CLAMP]` (ruling R12).
const LOG_CLAMP: f64 = 1.0e6;

/// Scores `candidates` against the utterance in `a`, graded against `g`.
///
/// Each candidate's `llr` is its best path: the sum of its syllables' target LLRs (each on the
/// shape of the nucleus it holds, the same for every candidate) and duration priors, less
/// `filler_per_frame` for every speech frame and plus `insertion_llr` for every nucleus that no
/// syllable covers. A syllable's `span` is its nucleus's TBU, as in the lattice: the frames its
/// judgement was measured on, not the boundary pair its path took. Each syllable holds exactly
/// one nucleus; only if that places no path does a relaxed pass allow syllables without one,
/// which score `unvoiced_syllable_llr` and are reported `NotMeasured { NoNucleus }` (likely misses,
/// rulings R33, R104) at the span of their path, clipped to the gap between their neighbours' spans
/// (possibly empty), so the reported spans of a candidate never overlap. A candidate whose
/// targets cannot all be placed scores `K × unvoiced_syllable_llr` with every syllable at an empty
/// span where the speech region starts: `NotMeasured { Unvoiced }` when the analysis has no
/// nucleus (no speech, whisper), `NotMeasured { NoNucleus }` otherwise. Posteriors are a softmax over
/// the candidates' llrs and the null competitor's `null_llr + null_bias`; candidates come back
/// sorted by llr, highest first (ties keep the caller's order).
///
/// Errors (the candidates and the grading are checked before any audio is scored):
/// - `InvalidRequest { "empty candidate set" }` for no candidates;
/// - `DuplicateCandidate` for a repeated id;
/// - `InvalidRequest { "candidate <id> has no targets" }` for a candidate with no targets;
/// - `UnknownTone` for a target or lexical-variant tone outside the pack's inventory;
/// - `Pack` for anything the pack rejects (unknown accent, bad variant weights, bad style, a
///   tone it cannot realise in a context the decode needs).
pub fn decode(
    a: &Analysis,
    pack: &LanguagePack,
    g: &GradingTarget,
    candidates: &[Candidate],
) -> Result<DecodeResult, AssessError> {
    check_candidates(pack, candidates)?;
    check_grading(pack, g)?;
    let (nuclei, extended, tbus) = evidence_table(a);
    let mut decoder = Decoder::new(a, pack, g, &tbus, extended.as_ref());
    let plans = candidates
        .iter()
        .map(|cand| decoder.plan(cand))
        .collect::<Result<Vec<_>, _>>()?;

    let null_llr = null::null_llr(&lattice::build(a, pack, g, &nuclei)?);
    let mut scores = Vec::with_capacity(candidates.len());
    for (cand, plan) in candidates.iter().zip(&plans) {
        scores.push(decoder.score(cand, plan)?);
    }

    let d = &pack.calibration().decode;
    let null_score = f64::from(null_llr) + f64::from(d.null_bias);
    let llrs: Vec<f32> = scores.iter().map(|s| s.llr).collect();
    let (shares, null_posterior) = null::posteriors(&llrs, null_score);
    for (score, share) in scores.iter_mut().zip(shares) {
        score.posterior = share;
    }
    // `sort_by` is stable: equal llrs keep the caller's order.
    scores.sort_by(|x, y| y.llr.total_cmp(&x.llr));
    Ok(DecodeResult {
        candidates: scores,
        null_llr,
        null_posterior,
    })
}

/// What one syllable of a decoded candidate was judged on (ruling R128).
#[derive(Clone, Debug, PartialEq)]
pub struct SyllableEvidence {
    /// The syllable's `span` in [`decode`]'s result.
    pub span: TbuSpan,
    /// The shape its tone was judged on: its anchor's, or `None` when it has no anchor or its
    /// anchor has no shape (unvoiced, unpitched, too short).
    pub shape: Option<ToneShape>,
    /// The context its target was judged in.
    pub context: TargetContext,
    /// What its target was expected to sound like there: the pack's expectation for the whole
    /// target (lexical variants and imprint style included) in `context`.
    pub expectation: Expectation,
}

/// The evidence behind each syllable of `candidate` as [`decode`] places it: decoding
/// `candidate` alone gives the path it gets among any others, since each candidate's path is its
/// own and the caches only memoise. For a front end that draws what was measured against what was
/// expected (ruling R128); [`decode`] stays the one that scores.
///
/// Errors as [`decode`] for a one-candidate set.
pub fn syllable_evidence(
    a: &Analysis,
    pack: &LanguagePack,
    g: &GradingTarget,
    candidate: &Candidate,
) -> Result<Vec<SyllableEvidence>, AssessError> {
    check_candidates(pack, std::slice::from_ref(candidate))?;
    check_grading(pack, g)?;
    let (_, extended, tbus) = evidence_table(a);
    let mut decoder = Decoder::new(a, pack, g, &tbus, extended.as_ref());
    let plan = decoder.plan(candidate)?;
    let (score, anchors) = decoder.score_anchored(candidate, &plan)?;
    score
        .syllables
        .into_iter()
        .zip(anchors)
        .zip(
            candidate
                .targets
                .iter()
                .zip(closed::contexts(&candidate.targets)),
        )
        .map(|((fit, anchor), (target, context))| {
            Ok(SyllableEvidence {
                span: fit.span,
                shape: anchor
                    .and_then(|n| tbus[n].segment.as_ref().ok())
                    .map(|ex| ex.shape.clone()),
                expectation: pack.expect(g, target, &context).map_err(pack_err)?,
                context,
            })
        })
        .collect()
}

/// The decoder's evidence: the nuclei's, the count stage's (ruling R102) if there is one, and the
/// table of both that the decoder indexes (the nuclei's first).
fn evidence_table(
    a: &Analysis,
) -> (
    Vec<evidence::Tbu>,
    Option<evidence::Extended>,
    Vec<evidence::Tbu>,
) {
    let nuclei = evidence::tbus(a);
    let extended = evidence::extended(a);
    let mut tbus = nuclei.clone();
    if let Some(x) = &extended {
        tbus.extend(x.tbus.iter().cloned());
    }
    (nuclei, extended, tbus)
}

/// The open tone lattice of `a` under `g`: one TBU per nucleus, each bounded by the nearest
/// boundary candidates on either side, with context-marginalised `loglik`, `posterior` (summing
/// to 1), `measured` and the shape.
///
/// Errors: `Pack` for anything the pack rejects about `g` (unknown accent, bad style), even when
/// the analysis has no nuclei.
pub fn lattice(
    a: &Analysis,
    pack: &LanguagePack,
    g: &GradingTarget,
) -> Result<ToneLattice, AssessError> {
    check_grading(pack, g)?;
    lattice::build(a, pack, g, &evidence::tbus(a))
}

/// The caller-input checks of [`decode`] that need no grading, in candidate order.
fn check_candidates(pack: &LanguagePack, candidates: &[Candidate]) -> Result<(), AssessError> {
    if candidates.is_empty() {
        return Err(AssessError::InvalidRequest {
            message: "empty candidate set".into(),
        });
    }
    for (n, cand) in candidates.iter().enumerate() {
        if candidates[..n].iter().any(|c| c.id == cand.id) {
            return Err(AssessError::DuplicateCandidate {
                id: cand.id.clone(),
            });
        }
        if cand.targets.is_empty() {
            return Err(AssessError::InvalidRequest {
                message: format!("candidate {} has no targets", cand.id.0),
            });
        }
        for target in &cand.targets {
            let variants = target.lexical_variants.iter().map(|v| &v.tone);
            for tone in std::iter::once(&target.tone).chain(variants) {
                if tone_index(pack, tone).is_none() {
                    return Err(AssessError::UnknownTone { tone: tone.clone() });
                }
            }
        }
    }
    Ok(())
}

/// Resolves every inventory tone once, so a grading the pack rejects is an error even when there
/// is nothing to score.
fn check_grading(pack: &LanguagePack, g: &GradingTarget) -> Result<(), AssessError> {
    let first = TargetContext {
        index: 0,
        count: 1,
        prev: None,
        phrase_final: true,
    };
    for tone in pack.inventory() {
        pack.expect_tone(g, tone, &first).map_err(pack_err)?;
    }
    Ok(())
}

pub(crate) fn pack_err(e: PackError) -> AssessError {
    AssessError::Pack {
        message: e.to_string(),
    }
}

/// The inventory index of `tone`, if the pack has it.
pub(crate) fn tone_index(pack: &LanguagePack, tone: &ToneId) -> Option<usize> {
    pack.inventory().iter().position(|t| t == tone)
}

/// `v` as a finite f32 in `[-LOG_CLAMP, LOG_CLAMP]`; NaN reads as the lower bound (ruling R12).
pub(crate) fn clamp_log(v: f64) -> f32 {
    if v.is_nan() {
        -LOG_CLAMP as f32
    } else {
        v.clamp(-LOG_CLAMP, LOG_CLAMP) as f32
    }
}

/// A count or index as the u32 the core types carry (saturating; never reached in practice).
pub(crate) fn count_u32(n: usize) -> u32 {
    u32::try_from(n).unwrap_or(u32::MAX)
}

/// Fixtures shared by the unit tests: the shipped cmn pack and hand-built analyses.
#[cfg(test)]
pub(crate) mod test_support {
    use tonalkit_core::{
        AccentId, Analysis, EnergyTrack, F0Frame, F0Track, FrameRange, GradingTarget, Nucleus,
        RegisterSource, ToneId, ToneTarget,
    };
    use tonalkit_pack::{LanguagePack, TargetContext};
    use tonalkit_testkit::{chao_to_hz, register_for};

    const CMN_TOML: &str = include_str!("../../../packs/cmn/cmn.toml");
    const CMN_CALIB: &str = include_str!("../../../packs/cmn/cmn.calib.json");

    /// Leading silent frames of [`hand`].
    pub(crate) const LEAD: u32 = 10;
    /// Frames per syllable of [`hand`].
    pub(crate) const SYLLABLE: u32 = 25;
    /// Silent frames after each syllable of [`hand`].
    pub(crate) const GAP: u32 = 6;

    pub(crate) fn cmn() -> LanguagePack {
        LanguagePack::from_toml(CMN_TOML, Some(CMN_CALIB)).unwrap()
    }

    pub(crate) fn std_g() -> GradingTarget {
        GradingTarget {
            accent: AccentId("cmn-standard".into()),
            style: None,
            style_weight: 0.0,
        }
    }

    pub(crate) fn target(tone: &str, label: Option<&str>) -> ToneTarget {
        ToneTarget {
            tone: ToneId(tone.into()),
            lexical_variants: Vec::new(),
            label: label.map(String::from),
        }
    }

    /// A context in a three-syllable phrase.
    pub(crate) fn ctx(index: u32, prev: Option<&str>, phrase_final: bool) -> TargetContext {
        TargetContext {
            index,
            count: 3,
            prev: prev.map(|p| ToneId(p.into())),
            phrase_final,
        }
    }

    /// [`hand_with`] with every syllable voiced.
    pub(crate) fn hand(sylls: &[&[f32]]) -> Analysis {
        let voiced: Vec<(&[f32], bool)> = sylls.iter().map(|&k| (k, true)).collect();
        hand_with(&voiced)
    }

    /// A hand-built analysis of exact f0: `LEAD` silent frames, then per `(knots, voiced)` a
    /// `SYLLABLE`-frame syllable following the Chao knots (linear between them), with that pitch
    /// at `voiced_p` 0.9 if `voiced` and no pitch at all otherwise (a whisper), then `GAP` silent
    /// frames; a 100–200 Hz speaker with a warm register. Energy is −20 dB on syllables and
    /// −100 dB elsewhere. Nuclei, boundaries and the speech region are left empty for the test to
    /// set.
    pub(crate) fn hand_with(sylls: &[(&[f32], bool)]) -> Analysis {
        let silent = F0Frame {
            hz: None,
            voiced_p: 0.0,
        };
        let mut frames = vec![silent.clone(); LEAD as usize];
        let mut db = vec![-100.0; LEAD as usize];
        for &(knots, voiced) in sylls {
            let last = SYLLABLE - 1;
            for f in 0..SYLLABLE {
                let u = f as f32 / last as f32 * (knots.len() - 1) as f32;
                let k = (u.floor() as usize).min(knots.len().saturating_sub(2));
                let chao = if knots.len() == 1 {
                    knots[0]
                } else {
                    knots[k] + (u - k as f32) * (knots[k + 1] - knots[k])
                };
                frames.push(match voiced {
                    true => F0Frame {
                        hz: Some(chao_to_hz(chao, 100.0, 200.0)),
                        voiced_p: 0.9,
                    },
                    false => silent.clone(),
                });
                db.push(-20.0);
            }
            frames.extend(std::iter::repeat_n(silent.clone(), GAP as usize));
            db.extend(std::iter::repeat_n(-100.0, GAP as usize));
        }
        Analysis {
            f0: F0Track {
                frames,
                provider: "hand".into(),
            },
            energy: EnergyTrack { db },
            nuclei: Vec::new(),
            boundaries: Vec::new(),
            speech: None,
            register: register_for(100.0, 200.0),
            register_source: RegisterSource::Given,
            voiced_st: Vec::new(),
            issues: Vec::new(),
            sonority: Vec::new(),
            low_band: Vec::new(),
        }
    }

    /// `a`, from [`hand`] or [`hand_with`], with a nucleus in the middle of each syllable,
    /// boundaries at their edges and the speech region from the first syllable to the last.
    pub(crate) fn marked(mut a: Analysis) -> Analysis {
        let frames = u32::try_from(a.f0.frames.len()).unwrap();
        let n = (frames - LEAD) / (SYLLABLE + GAP);
        let starts: Vec<u32> = (0..n).map(|k| LEAD + k * (SYLLABLE + GAP)).collect();
        a.nuclei = starts
            .iter()
            .map(|&s| Nucleus {
                frame: s + SYLLABLE / 2,
                strength_db: 20.0,
            })
            .collect();
        a.boundaries = starts.iter().flat_map(|&s| [s, s + SYLLABLE]).collect();
        a.speech = starts.first().map(|&first| FrameRange {
            start: first,
            end: starts[starts.len() - 1] + SYLLABLE,
        });
        a
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clamp_log_is_finite() {
        assert_eq!(clamp_log(f64::NAN), -1.0e6);
        assert_eq!(clamp_log(f64::NEG_INFINITY), -1.0e6);
        assert_eq!(clamp_log(f64::INFINITY), 1.0e6);
        assert_eq!(clamp_log(-2.5), -2.5);
    }

    #[test]
    fn count_u32_saturates() {
        assert_eq!(count_u32(7), 7);
        assert_eq!(count_u32(usize::MAX), u32::MAX);
    }
}
