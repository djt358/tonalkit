//! A second syllable inside one voiced run, found from the pitch (ruling R132). Two syllables
//! joined with no consonant, no dip in level and no break in pitch (tone 2 into tone 4 at the
//! ceiling, tone 1 gliding into tone 2) hold one nucleus, and their spectrum need not change at the
//! join, so [`crate::split`] finds nothing. The pitch still turns there: the contour's slope changes
//! sharply, a peak, a valley or a level bending into a rise or fall.

/// The slope at a frame is the pitch change over this many frames either side, per frame.
const SLOPE_REACH: usize = 2;
/// The slope is averaged over this many frames before and after a candidate landmark.
const KINK_REACH: usize = 4;
/// The mean slope must change by at least this much across a landmark, in semitones per frame
/// (10 semitones per second).
pub(crate) const MIN_KINK_ST: f64 = 0.10;
/// A landmark is not the nucleus's own frame. The nucleus is an energy peak, and in a merged run
/// it can sit right at the join (1-2-3: tone 2's low start), so it may be as close as 1 frame.
const FROM_NUCLEUS: usize = 1;
/// Each part of a run split at a landmark is at least this many frames (100 ms). Longer than the
/// spectral split's 60 ms: one contour tone has turns of its own (tone 3's dip, about 70 ms from
/// the start of a phrase-final 180 ms one), and a part this long is a syllable's voiced part.
pub(crate) const MIN_PART: usize = 10;

/// Where the voiced run `a..=b` holding the nucleus at `nucleus` splits into two syllables at a
/// pitch landmark: the frame where the mean slope of the pitch (semitones, `None` where unvoiced)
/// changes most, if that change is at least [`MIN_KINK_ST`], both parts are at least [`MIN_PART`]
/// frames, the change peaks there (a local maximum over both its neighbours, the last frame of a flat top) and the landmark
/// is not the nucleus's frame (the later frame on a tie). Every
/// frame the slopes read must have a pitch; a run with gaps there yields no landmark at that frame.
/// The landmark comes from the pitch alone, never from a target tone (R50).
pub(crate) fn pitch_split(st: &[Option<f64>], a: usize, b: usize, nucleus: usize) -> Option<usize> {
    if b >= st.len() || a > b {
        return None;
    }
    let st = &bridged(&st[..=b], a);
    let slope = |k: usize| -> Option<f64> {
        let lo = k.checked_sub(SLOPE_REACH)?;
        let hi = k + SLOPE_REACH;
        if lo < a || hi > b {
            return None;
        }
        Some((st[hi]? - st[lo]?) / (2 * SLOPE_REACH) as f64)
    };
    let mean_slope = |from: usize, to: usize| -> Option<f64> {
        let mut sum = 0.0;
        for k in from..to {
            sum += slope(k)?;
        }
        Some(sum / (to - from) as f64)
    };
    let reach = KINK_REACH + SLOPE_REACH;
    let lo = a + MIN_PART.max(reach);
    let hi = (b + 1).checked_sub(MIN_PART.max(reach))?;
    if lo > hi {
        return None;
    }
    let kink = |k: usize| -> Option<f64> {
        let before = mean_slope(k.checked_sub(KINK_REACH)?, k)?;
        let after = mean_slope(k, k + KINK_REACH)?;
        Some((after - before).abs())
    };
    // Only a local maximum of the kink is a landmark, so a nucleus at the turn itself refuses it
    // rather than moving it to the turn's shoulder.
    (lo..=hi)
        .filter_map(|k| Some((k, kink(k)?)))
        .filter(|&(k, c)| {
            c >= MIN_KINK_ST
                && kink(k - 1).is_some_and(|p| c >= p)
                && kink(k + 1).is_some_and(|q| c > q)
        })
        .filter(|&(k, _)| k.abs_diff(nucleus) >= FROM_NUCLEUS)
        .max_by(|x, y| x.1.total_cmp(&y.1).then(x.0.cmp(&y.0)))
        .map(|(k, _)| k)
}

/// A pitch gap of up to this many frames inside a run is bridged (as voiced runs bridge them,
/// ruling R32): pYIN drops a frame or two exactly where the voice turns fast, at the join.
const BRIDGE_FRAMES: usize = 2;

/// `st` from frame `a` on, with each gap of at most [`BRIDGE_FRAMES`] frames between two pitched
/// frames filled by a straight line; frames before `a` and longer gaps stay `None`.
fn bridged(st: &[Option<f64>], a: usize) -> Vec<Option<f64>> {
    let mut out: Vec<Option<f64>> = st.to_vec();
    let mut last: Option<usize> = None;
    for i in a..st.len() {
        let Some(y) = st[i] else { continue };
        if let Some(j) = last {
            let gap = i - j - 1;
            if (1..=BRIDGE_FRAMES).contains(&gap) {
                let y0 = st[j].unwrap_or(y);
                for (n, k) in (j + 1..i).enumerate() {
                    let t = (n + 1) as f64 / (i - j) as f64;
                    out[k] = Some(y0 + t * (y - y0));
                }
            }
        }
        last = Some(i);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A contour of straight segments: `knots` are `(frame, semitones)`, linearly joined.
    fn contour(n: usize, knots: &[(usize, f64)]) -> Vec<Option<f64>> {
        (0..n)
            .map(|i| {
                let w = knots.windows(2).find(|w| i >= w[0].0 && i <= w[1].0)?;
                let t = (i - w[0].0) as f64 / (w[1].0 - w[0].0) as f64;
                Some(w[0].1 + t * (w[1].1 - w[0].1))
            })
            .collect()
    }

    #[test]
    fn a_peak_splits_at_the_peak() {
        // Tone 2 rising into tone 4 falling, meeting at the ceiling at frame 30.
        let st = contour(60, &[(0, 0.0), (30, 6.0), (59, -6.0)]);
        for nucleus in [15, 45] {
            let k = pitch_split(&st, 0, 59, nucleus).expect("a landmark");
            assert!((29..=31).contains(&k), "split at {k}");
        }
    }

    #[test]
    fn a_valley_splits_at_the_valley() {
        // Tone 4 falling into tone 1's level, joined by a glide up (4-1).
        let st = contour(60, &[(0, 6.0), (26, -4.0), (32, 6.0), (59, 6.0)]);
        let k = pitch_split(&st, 0, 59, 12).expect("a landmark");
        assert!((24..=34).contains(&k), "split at {k}");
    }

    #[test]
    fn a_level_bending_into_a_rise_splits_at_the_bend() {
        // Tone 1 into tone 2 with no dip: level, then rising.
        let st = contour(60, &[(0, 6.0), (30, 6.0), (59, 14.0)]);
        let k = pitch_split(&st, 0, 59, 12).expect("a landmark");
        assert!((29..=31).contains(&k), "split at {k}");
    }

    #[test]
    fn a_straight_contour_has_no_landmark() {
        let level = contour(60, &[(0, 3.0), (59, 3.0)]);
        assert_eq!(pitch_split(&level, 0, 59, 30), None);
        let fall = contour(60, &[(0, 6.0), (59, -6.0)]);
        assert_eq!(pitch_split(&fall, 0, 59, 30), None);
    }

    #[test]
    fn a_gentle_bend_is_not_a_landmark() {
        // A slope change of 0.05 st per frame, half the threshold.
        let st = contour(60, &[(0, 0.0), (30, 0.0), (59, 1.45)]);
        assert_eq!(pitch_split(&st, 0, 59, 12), None);
    }

    #[test]
    fn landmarks_too_close_to_the_nucleus_or_an_end_are_refused() {
        let st = contour(60, &[(0, 0.0), (30, 6.0), (59, -6.0)]);
        // A nucleus on the landmark's own frame refuses it.
        let at = pitch_split(&st, 0, 59, 10).expect("a landmark");
        assert_eq!(pitch_split(&st, 0, 59, at), None);
        // A nucleus next to the turn leaves it a landmark: the nucleus belongs to one part.
        let k = pitch_split(&st, 0, 59, 32).expect("a landmark");
        assert!((29..=31).contains(&k), "split at {k}");
        // The peak sits 8 frames from the run's start: too short a first part.
        let st = contour(60, &[(0, 0.0), (8, 3.0), (59, -6.0)]);
        assert_eq!(pitch_split(&st, 0, 59, 40), None);
        // A run too short for two parts.
        assert_eq!(pitch_split(&st, 0, 18, 5), None);
    }

    #[test]
    fn a_tone_3_dip_is_no_landmark() {
        // One phrase-final tone 3 of 18 frames: falling 4 semitones to frame 7, then rising 9.
        let st = contour(18, &[(0, 4.0), (7, 0.0), (17, 9.0)]);
        assert_eq!(pitch_split(&st, 0, 17, 3), None);
        assert_eq!(pitch_split(&st, 0, 17, 12), None);
    }

    #[test]
    fn a_frame_or_two_lost_at_the_turn_is_bridged() {
        let mut st = contour(60, &[(0, 6.0), (26, -4.0), (32, 6.0), (59, 6.0)]);
        st[27] = None;
        st[28] = None;
        let k = pitch_split(&st, 0, 59, 12).expect("a landmark");
        assert!((24..=34).contains(&k), "split at {k}");
    }

    #[test]
    fn bridging_fills_short_gaps_only() {
        let st = vec![
            Some(0.0),
            None,
            None,
            Some(3.0),
            None,
            None,
            None,
            Some(9.0),
        ];
        let b = bridged(&st, 0);
        assert_eq!(b[..4], [Some(0.0), Some(1.0), Some(2.0), Some(3.0)]);
        assert_eq!(b[4..7], [None, None, None]);
        assert_eq!(bridged(&[None, Some(1.0)], 0), vec![None, Some(1.0)]);
    }

    #[test]
    fn unvoiced_frames_where_the_slopes_read_give_no_landmark_there() {
        let mut st = contour(60, &[(0, 0.0), (30, 6.0), (59, -6.0)]);
        for x in &mut st[28..=32] {
            *x = None;
        }
        assert_eq!(pitch_split(&st, 0, 59, 10), None);
    }

    #[test]
    fn out_of_range_runs_are_refused() {
        let st = contour(20, &[(0, 0.0), (19, 1.0)]);
        assert_eq!(pitch_split(&st, 0, 20, 5), None);
        assert_eq!(pitch_split(&st, 10, 5, 7), None);
    }

    #[test]
    fn deterministic() {
        let st = contour(60, &[(0, 6.0), (26, -4.0), (32, 6.0), (59, 6.0)]);
        let first = pitch_split(&st, 0, 59, 12);
        for _ in 0..10 {
            assert_eq!(pitch_split(&st, 0, 59, 12), first);
        }
    }
}
