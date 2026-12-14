//! Per-nucleus tone evidence (ruling R50), shared by the closed-set DP, the null competitor and the
//! open lattice.
//!
//! Each nucleus's shape is extracted once, on its tone-bearing unit (TBU): the span between the
//! nearest boundary candidates on either side of it, with the voiced part restricted to the
//! nucleus's own voiced run, or its syllable run where a dropout splits one contour (ruling R58;
//! [`tonalkit_shape::extract_nucleus`]), less the frames beside an edge where it runs straight
//! into a neighbouring syllable (ruling R61). Every candidate that puts a syllable on a nucleus is
//! scored on that one shape, so no reading can choose the frames that suit it best, and the
//! closed-set decode and the lattice see the same evidence.
//!
//! The count stage (ruling R102) has evidence of its own, shared the same way by every candidate
//! that reaches it: the nuclei and the extra syllable candidates together
//! ([`tonalkit_segment::extra_candidates`]), over the analysis's boundaries and theirs.

use tonalkit_core::{Analysis, EnergyTrack, MeasureIssue, TbuSpan};
use tonalkit_segment::{extra_candidates, speech_frames, SegmentParams, SONORANT_SHARE};
use tonalkit_shape::{extract_nucleus, Extracted, Joins, JOIN_TRIM_FRAMES};

use crate::{count_u32, grading_register};

/// A TBU's shape, or why there is none.
pub(crate) type Segment = Result<Extracted, MeasureIssue>;

/// One nucleus's tone evidence.
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct Tbu {
    pub span: TbuSpan,
    pub segment: Segment,
}

/// A pitch on a frame within this many frames of a candidate makes it a pitched syllable (as for
/// nuclei, ruling R27).
const VOICING_RADIUS: u32 = 2;
/// A creaky tail is at least this many frames (50 ms) of speech with a vowel's spectrum and no
/// pitch right after a syllable's pitch (ruling R108): creak is a few irregular glottal pulses at
/// 60 Hz or less, so it takes at least about 50 ms, and a tracker's dropout in a fast glide is
/// shorter.
const MIN_TAIL_FRAMES: usize = 5;

/// The evidence of every distinct nucleus of `a`, in frame order: its TBU ([`tbu_spans`], falling
/// back to the speech region's edges, or the track's without one) and the shape of its own voiced
/// run there, normalised by the analysis's grading register ([`grading_register`], ruling R137),
/// with the frames beside a coarticulated edge left out ([`joins`], ruling R61).
pub(crate) fn tbus(a: &Analysis) -> Vec<Tbu> {
    let mut nuclei: Vec<u32> = a.nuclei.iter().map(|n| n.frame).collect();
    nuclei.sort_unstable();
    nuclei.dedup();
    tbus_over(a, &nuclei, &a.boundaries, &[])
}

/// The count stage's syllable anchors, boundaries and evidence (ruling R102).
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct Extended {
    /// The nuclei and the extra candidates, sorted and unique.
    pub anchors: Vec<u32>,
    /// The analysis's boundaries and the extra candidates', sorted and unique.
    pub bounds: Vec<u32>,
    /// One per anchor, in order.
    pub tbus: Vec<Tbu>,
}

/// The count stage of `a` (ruling R102), or `None` when there is no extra candidate (then it would
/// be the nuclei's own stage) or no speech region.
///
/// Every anchor's TBU is taken as for a nucleus, over the combined boundaries, so a nucleus
/// sharing a voice stretch with a candidate is measured on its own part of it. A candidate with a
/// pitch on a frame within 2 of it has a shape like a nucleus; one without is
/// `Err(Unpitched)`: speech with a vowel's spectrum and no pitch; so is one whose shape has too
/// few voiced frames.
pub(crate) fn extended(a: &Analysis) -> Option<Extended> {
    let region = a.speech.as_ref()?;
    let extra = extra_candidates(
        &a.energy,
        &a.f0,
        &a.sonority,
        region,
        &a.nuclei,
        &SegmentParams::default(),
    );
    let mut nuclei: Vec<u32> = a.nuclei.iter().map(|n| n.frame).collect();
    nuclei.sort_unstable();
    nuclei.dedup();
    let candidates: Vec<u32> = extra
        .nuclei
        .iter()
        .map(|n| n.frame)
        .filter(|f| nuclei.binary_search(f).is_err())
        .collect();
    if candidates.is_empty() {
        return None;
    }
    let mut anchors: Vec<u32> = nuclei.iter().chain(&candidates).copied().collect();
    anchors.sort_unstable();
    anchors.dedup();
    let mut bounds: Vec<u32> = a
        .boundaries
        .iter()
        .chain(&extra.boundaries)
        .copied()
        .collect();
    bounds.sort_unstable();
    bounds.dedup();
    let tbus = tbus_over(a, &anchors, &bounds, &candidates);
    Some(Extended {
        anchors,
        bounds,
        tbus,
    })
}

/// The evidence of `anchors` (sorted, unique) over `bounds`: [`tbus`] for a nucleus, and for an
/// anchor listed in `candidates` (sorted) that has no pitch within [`VOICING_RADIUS`] frames, or
/// too few voiced frames for a shape, `Err(Unpitched)`. A shape whose syllable ends in creak
/// ([`creaky_tail`], before the next anchor) carries `CreakyTail` (ruling R108).
fn tbus_over(a: &Analysis, anchors: &[u32], bounds: &[u32], candidates: &[u32]) -> Vec<Tbu> {
    let voice_level = voice_level_frames(&a.energy);
    let pitched: Vec<bool> = a.f0.frames.iter().map(|f| f.hz.is_some()).collect();
    let vowel_speech: Vec<bool> = speech_frames(&a.energy, &SegmentParams::default())
        .into_iter()
        .zip(&a.sonority)
        .map(|(speech, &s)| speech && s >= SONORANT_SHARE)
        .collect();
    let (lo_edge, hi_edge) = match &a.speech {
        Some(r) => (r.start, r.end),
        None => (0, count_u32(a.f0.frames.len())),
    };
    let pitch_near = |f: u32| {
        (f.saturating_sub(VOICING_RADIUS)..=f + VOICING_RADIUS)
            .any(|i| pitched.get(i as usize).copied().unwrap_or(false))
    };
    let register = grading_register(a);
    tbu_spans(anchors, bounds, lo_edge, hi_edge)
        .into_iter()
        .zip(anchors)
        .enumerate()
        .map(|(q, (span, &anchor))| Tbu {
            segment: {
                let candidate = candidates.binary_search(&anchor).is_ok();
                let shape = if candidate && !pitch_near(anchor) {
                    Err(MeasureIssue::Unpitched)
                } else {
                    extract_nucleus(
                        &a.f0,
                        &span,
                        anchor,
                        &register,
                        joins(&voice_level, &pitched, &span),
                    )
                };
                // A candidate is speech with a vowel's spectrum: with too little pitch for a
                // shape it is still an unpitched syllable, not a whisper.
                match shape {
                    Err(MeasureIssue::Unvoiced) if candidate => Err(MeasureIssue::Unpitched),
                    Ok(mut ex) => {
                        let next = anchors.get(q + 1).map(|&f| f as usize);
                        if creaky_tail(&span, next, &pitched, &vowel_speech)
                            && !ex.issues.contains(&MeasureIssue::CreakyTail)
                        {
                            ex.issues.push(MeasureIssue::CreakyTail);
                        }
                        Ok(ex)
                    }
                    other => other,
                }
            },
            span,
        })
        .collect()
}

/// Whether the syllable on `span` ends in creak (ruling R108): its last pitched frame inside the
/// span is followed by at least [`MIN_TAIL_FRAMES`] frames that are speech with a vowel's spectrum
/// (`vowel_speech[i]`) and no pitch (`pitched[i]` false). A span with no pitched frame has no
/// tail; frames past the end of either track are not tail.
///
/// Before the `next` syllable's anchor, the run must end before it, at a frame that is neither
/// pitched nor vowel-like speech (a pause or a consonant): a run that goes on into the next
/// syllable's pitch, or up to its anchor, is the voice carrying on through a pitch dropout at the
/// join, not creak. The last syllable's run may end anywhere.
fn creaky_tail(
    span: &TbuSpan,
    next: Option<usize>,
    pitched: &[bool],
    vowel_speech: &[bool],
) -> bool {
    let end = (span.end_frame as usize).min(pitched.len());
    let Some(last) = (span.start_frame as usize..end).rev().find(|&i| pitched[i]) else {
        return false;
    };
    let stop = next.unwrap_or(pitched.len()).min(pitched.len());
    let run = (last + 1..stop)
        .take_while(|&i| !pitched[i] && vowel_speech.get(i).copied().unwrap_or(false))
        .count();
    let after = last + 1 + run;
    let joined = next.is_some() && (after >= stop || pitched.get(after).copied().unwrap_or(false));
    run >= MIN_TAIL_FRAMES && !joined
}

/// Which frames are loud enough to be a voice rather than the room (ruling R61): above the quiet
/// level by half the speech margin. A dip between two syllables can fall below the speech
/// threshold in a noisy room and still be voice; silence and room noise cannot rise above this.
fn voice_level_frames(e: &EnergyTrack) -> Vec<bool> {
    let p = SegmentParams::default();
    speech_frames(
        e,
        &SegmentParams {
            speech_margin_db: p.speech_margin_db / 2.0,
            ..p
        },
    )
}

/// Which edges of `span` are coarticulated joins (ruling R61): the voice runs from one syllable
/// straight into the next, so the [`JOIN_TRIM_FRAMES`] frames on either side of the edge (frames
/// `edge − 3 .. edge + 3`) are all at voice level (`voice_level[i]`), and the 3 frames before the
/// edge and the frame at it all have a pitch (`pitched[i]`). A pause, a consonant's silence or
/// noise, a pitch break, the speech region's own edges and the ends of the track are not joins.
///
/// The pitch is required on all 3 frames before the edge, not just the one beside it, because a
/// voiceless consonant before a vowel is loud enough to be at voice level and pYIN's 64 ms window
/// reports the vowel's pitch on the consonant's last frame or two: at such an onset only the
/// frames nearest the vowel have a pitch, and trimming the vowel's first 30 ms there (a tone 2's
/// low start) made it read as a tone 1.
fn joins(voice_level: &[bool], pitched: &[bool], span: &TbuSpan) -> Joins {
    let reach = JOIN_TRIM_FRAMES as usize;
    let join = |edge: u32| {
        let edge = edge as usize;
        edge >= reach
            && edge + reach <= voice_level.len()
            && voice_level[edge - reach..edge + reach].iter().all(|&v| v)
            && pitched
                .get(edge - reach..=edge)
                .is_some_and(|p| p.iter().all(|&v| v))
    };
    Joins {
        start: join(span.start_frame),
        end: join(span.end_frame),
    }
}

/// The TBU of each nucleus: from the nearest boundary strictly before the nucleus frame to the
/// nearest boundary strictly after it.
///
/// - With no boundary before (after) the nucleus, the TBU starts (ends) at `lo_edge` (`hi_edge`),
///   widened if need be so the nucleus frame stays inside.
/// - Neighbouring TBUs that would overlap — nuclei sharing both bounds, or a nucleus sitting on a
///   boundary — are cut at the frame midway between their nuclei (rounded up, so each nucleus
///   stays inside its own TBU).
///
/// `nuclei` and `bounds` are frame positions in any order; the TBUs follow the nuclei in time, one
/// per distinct nucleus frame, and never overlap.
fn tbu_spans(nuclei: &[u32], bounds: &[u32], lo_edge: u32, hi_edge: u32) -> Vec<TbuSpan> {
    let mut frames = nuclei.to_vec();
    frames.sort_unstable();
    frames.dedup();
    let mut spans: Vec<TbuSpan> = frames
        .iter()
        .map(|&f| TbuSpan {
            start_frame: bounds
                .iter()
                .copied()
                .filter(|&b| b < f)
                .max()
                .unwrap_or(lo_edge.min(f)),
            end_frame: bounds
                .iter()
                .copied()
                .filter(|&b| b > f)
                .min()
                .unwrap_or(hi_edge.max(f.saturating_add(1))),
        })
        .collect();
    for q in 1..spans.len() {
        if spans[q - 1].end_frame > spans[q].start_frame {
            let (left, right) = (frames[q - 1], frames[q]);
            let cut = left + (right - left).div_ceil(2);
            spans[q - 1].end_frame = cut;
            spans[q].start_frame = cut;
        }
    }
    spans
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_support::hand;
    use tonalkit_core::{FrameRange, Nucleus};

    fn span(start_frame: u32, end_frame: u32) -> TbuSpan {
        TbuSpan {
            start_frame,
            end_frame,
        }
    }

    #[test]
    fn an_edge_is_a_join_only_with_voice_all_around_it_and_pitch_on_both_sides() {
        // Voice on 10..40 and 42..70 (a two-frame pause at 40..42): 30 is inside the first stretch,
        // 40 and 44 are within three frames of the pause, and 10 and 70 are the ends of the voice.
        let speech: Vec<bool> = (0..80)
            .map(|i| (10..40).contains(&i) || (42..70).contains(&i))
            .collect();
        let pitched = vec![true; 80];
        let edges = |start, end| joins(&speech, &pitched, &span(start, end));
        let both = Joins {
            start: true,
            end: true,
        };
        assert_eq!(edges(20, 30), both);
        assert_eq!(
            edges(30, 40),
            Joins {
                start: true,
                end: false
            }
        );
        assert_eq!(
            edges(10, 30),
            Joins {
                start: false,
                end: true
            }
        );
        assert_eq!(edges(44, 70), Joins::NONE);
        assert_eq!(edges(13, 37), both);
        assert_eq!(
            edges(12, 38),
            Joins {
                start: false,
                end: false
            }
        );
        // A pitch break at the edge (frame 29 or 30 unvoiced) is not a join either.
        let mut broken = vec![true; 80];
        broken[30] = false;
        assert!(!joins(&speech, &broken, &span(20, 30)).end);
        assert!(joins(&speech, &broken, &span(20, 34)).end);
        broken[30] = true;
        broken[29] = false;
        assert!(!joins(&speech, &broken, &span(30, 40)).start);
        // A voiceless onset: loud, with pYIN's pitch reaching only the frame or two before the
        // vowel. Frames 25 and 26 unpitched, 27 onwards pitched: no edge from 27 to 29 is a join,
        // 30 (three pitched frames before it) is.
        let onset: Vec<bool> = (0..80).map(|i| !(25..27).contains(&i)).collect();
        for edge in 27..30 {
            assert!(!joins(&speech, &onset, &span(edge, 45)).start, "{edge}");
        }
        assert!(joins(&speech, &onset, &span(30, 45)).start);
        // The ends of the track are never joins.
        assert_eq!(joins(&[true; 5], &[true; 5], &span(1, 4)), Joins::NONE);
    }

    #[test]
    fn a_creaky_tail_is_vowel_like_speech_with_no_pitch_right_after_the_pitch() {
        // Pitch on 10..20; vowel-like speech on 10..30, then a pause.
        let pitched: Vec<bool> = (0..40).map(|i| (10..20).contains(&i)).collect();
        let vowel: Vec<bool> = (0..40).map(|i| (10..30).contains(&i)).collect();
        // The last syllable, or one whose tail ends in the pause before the next anchor (35).
        assert!(creaky_tail(&span(5, 25), None, &pitched, &vowel));
        assert!(creaky_tail(&span(5, 25), Some(35), &pitched, &vowel));
        // A run up to the next anchor is the voice carrying on into the next syllable.
        assert!(!creaky_tail(&span(5, 25), Some(28), &pitched, &vowel));
        assert!(creaky_tail(&span(5, 25), Some(31), &pitched, &vowel));
        // So is a run into the next syllable's pitch; the last syllable's run may end in pitch.
        let mut resumed = pitched.clone();
        resumed[25] = true;
        assert!(!creaky_tail(&span(5, 25), Some(35), &resumed, &vowel));
        assert!(creaky_tail(&span(5, 25), None, &resumed, &vowel));
        // At least five frames: 20..24 is four.
        resumed[24] = true;
        assert!(!creaky_tail(&span(5, 25), None, &resumed, &vowel));
        // A consonant (not vowel-like) right after the pitch: no tail, whatever follows it.
        let mut consonant = vowel.clone();
        consonant[21] = false;
        assert!(!creaky_tail(&span(5, 25), None, &pitched, &consonant));
        // No pitch in the span, or vowel frames missing from a short sonority track: no tail.
        assert!(!creaky_tail(&span(25, 35), None, &pitched, &vowel));
        assert!(!creaky_tail(&span(5, 25), None, &pitched, &vowel[..21]));
        // The tail starts right after the span's last pitched frame: pitch going on past the
        // span is no tail.
        assert!(!creaky_tail(&span(5, 15), None, &pitched, &vowel));
    }

    #[test]
    fn tbus_take_the_nearest_boundaries_on_either_side() {
        let bounds = [20, 23, 33, 45, 48, 51, 76, 82, 108];
        assert_eq!(
            tbu_spans(&[31, 65, 102], &bounds, 20, 108),
            vec![span(23, 33), span(51, 76), span(82, 108)]
        );
        // A nucleus on a boundary is bounded by the ones strictly before and after it.
        assert_eq!(tbu_spans(&[48], &bounds, 20, 108), vec![span(45, 51)]);
    }

    #[test]
    fn tbus_fall_back_to_the_region_edges() {
        assert_eq!(tbu_spans(&[30], &[40, 60], 10, 90), vec![span(10, 40)]);
        assert_eq!(tbu_spans(&[70], &[40, 60], 10, 90), vec![span(60, 90)]);
        assert_eq!(tbu_spans(&[70], &[], 10, 90), vec![span(10, 90)]);
        // The fallback never leaves the nucleus outside its TBU.
        assert_eq!(tbu_spans(&[5], &[], 10, 90), vec![span(5, 90)]);
    }

    #[test]
    fn nuclei_sharing_both_bounds_split_midway() {
        // 30 and 50 both sit between boundaries 20 and 70: split at 40.
        assert_eq!(
            tbu_spans(&[50, 30], &[20, 70], 0, 100),
            vec![span(20, 40), span(40, 70)]
        );
        // Three in one gap: cuts at 35 and 55.
        assert_eq!(
            tbu_spans(&[30, 40, 70], &[20, 80], 0, 100),
            vec![span(20, 35), span(35, 55), span(55, 80)]
        );
        // Only the run that shares bounds is split.
        assert_eq!(
            tbu_spans(&[10, 30, 50], &[20, 70], 0, 100),
            vec![span(0, 20), span(20, 40), span(40, 70)]
        );
    }

    #[test]
    fn tbus_never_overlap_when_a_nucleus_sits_on_a_boundary() {
        // 40 is both a nucleus and a boundary: its TBU is (20, 60), and 50's is (40, 60).
        assert_eq!(
            tbu_spans(&[40, 50], &[20, 40, 60], 0, 100),
            vec![span(20, 45), span(45, 60)]
        );
        // A nucleus on a boundary right after its neighbour's nucleus.
        assert_eq!(
            tbu_spans(&[30, 40], &[20, 40, 60], 0, 100),
            vec![span(20, 35), span(35, 60)]
        );
    }

    #[test]
    fn every_nucleus_stays_inside_its_own_tbu() {
        // Odd and unit spacings round the cut up; a repeated nucleus is one TBU.
        assert_eq!(
            tbu_spans(&[30, 45], &[20, 70], 0, 100),
            vec![span(20, 38), span(38, 70)]
        );
        assert_eq!(
            tbu_spans(&[30, 31], &[20, 70], 0, 100),
            vec![span(20, 31), span(31, 70)]
        );
        assert_eq!(tbu_spans(&[30, 30], &[20, 70], 0, 100), vec![span(20, 70)]);
        for (nuclei, bounds) in [
            (vec![5, 12, 13, 40, 41, 90], vec![10, 13, 40, 60]),
            (vec![0, 1, 2], vec![]),
            (vec![50, 20, 80], vec![20, 50, 80]),
        ] {
            let spans = tbu_spans(&nuclei, &bounds, 0, 100);
            let mut sorted = nuclei.clone();
            sorted.sort_unstable();
            sorted.dedup();
            assert_eq!(spans.len(), sorted.len());
            for (s, &f) in spans.iter().zip(&sorted) {
                assert!(s.start_frame <= f && f < s.end_frame, "{f} in {s:?}");
            }
            for pair in spans.windows(2) {
                assert!(pair[0].end_frame <= pair[1].start_frame, "{spans:?}");
            }
        }
    }

    #[test]
    fn each_nucleus_is_measured_on_its_own_run_inside_its_tbu() {
        // Level syllables at Chao 2 (frames 10..35) and Chao 5 (41..66), and no boundary in the
        // pause: the first TBU runs to frame 45 and so holds the second syllable's first four
        // frames, which are not its evidence.
        let mut a = hand(&[&[2.0], &[5.0]]);
        a.nuclei = [22, 53, 22]
            .map(|frame| Nucleus {
                frame,
                strength_db: 20.0,
            })
            .to_vec();
        a.boundaries = vec![10, 45, 72];
        a.speech = Some(FrameRange { start: 10, end: 72 });
        let found = tbus(&a);
        assert_eq!(found.len(), 2);
        let want = [(span(10, 45), 2.0), (span(45, 72), 5.0)];
        for (tbu, (want_span, level)) in found.iter().zip(want) {
            assert_eq!(tbu.span, want_span);
            let ex = tbu.segment.as_ref().unwrap();
            assert_eq!(ex.shape.span, want_span);
            assert!(
                ex.shape.contour.iter().all(|c| (c - level).abs() < 0.01),
                "{tbu:?}"
            );
        }
        // Without a speech region the TBUs fall back to the track's edges.
        a.boundaries.clear();
        a.speech = None;
        let spans: Vec<TbuSpan> = tbus(&a).into_iter().map(|t| t.span).collect();
        assert_eq!(spans, [span(0, 38), span(38, 72)]);
    }
}
