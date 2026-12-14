//! `grading_register` (ruling R134): a cold given register is moved toward the utterance's own
//! p5, p50 and p95 by `u/(n+u) · (1 − n/30)` before grading, so a one-syllable first take can't
//! set the range on its own; a warm one is left alone.

use approx::assert_abs_diff_eq;
use proptest::prelude::*;
use tonalkit_core::Register;
use tonalkit_shape::{grading_register, is_cold};

fn reg(floor_st: f32, median_st: f32, ceil_st: f32, n_syllables: u32) -> Register {
    Register {
        floor_st,
        median_st,
        ceil_st,
        n_syllables,
    }
}

/// 21 frames evenly from `lo` to `hi`: p5 = lo + 0.05·(hi−lo), p50 the midpoint, p95 =
/// lo + 0.95·(hi−lo).
fn ramp(lo: f32, hi: f32) -> Vec<f32> {
    (0..=20).map(|i| lo + (hi - lo) * i as f32 / 20.0).collect()
}

#[test]
fn a_warm_register_is_left_alone() {
    for n in [30, 31, 500, u32::MAX] {
        let given = reg(10.0, 15.0, 20.0, n);
        assert_eq!(grading_register(&given, &ramp(0.0, 40.0), 3), given);
    }
}

#[test]
fn nothing_to_blend_in_leaves_a_cold_register_alone() {
    let given = reg(10.0, 12.0, 14.0, 1);
    // No voiced frame, only frames that are not numbers, or no syllable.
    assert_eq!(grading_register(&given, &[], 3), given);
    assert_eq!(
        grading_register(&given, &[f32::NAN, f32::INFINITY, f32::NEG_INFINITY], 3),
        given
    );
    assert_eq!(grading_register(&given, &ramp(0.0, 20.0), 0), given);
}

#[test]
fn one_syllable_behind_it_moves_most_of_the_way() {
    // n = 1, u = 3: w = 3/4 · 29/30 = 0.725, toward the take's p5 1, p50 10, p95 19.
    let given = reg(20.0, 22.0, 24.0, 1);
    let g = grading_register(&given, &ramp(0.0, 20.0), 3);
    let w = 0.75 * 29.0 / 30.0;
    assert_abs_diff_eq!(g.floor_st, 20.0 + w * (1.0 - 20.0), epsilon = 1e-4);
    assert_abs_diff_eq!(g.median_st, 22.0 + w * (10.0 - 22.0), epsilon = 1e-4);
    assert_abs_diff_eq!(g.ceil_st, 24.0 + w * (19.0 - 24.0), epsilon = 1e-4);
    // The count is the given register's: grading does not learn, register_update does.
    assert_eq!(g.n_syllables, 1);
}

#[test]
fn an_empty_given_register_is_replaced_by_the_takes_own_percentiles() {
    // n = 0: w = 1, the take's raw p5/p50/p95 (no cold margins).
    let g = grading_register(&reg(-5.0, 0.0, 5.0, 0), &ramp(0.0, 20.0), 4);
    assert_abs_diff_eq!(g.floor_st, 1.0, epsilon = 1e-4);
    assert_abs_diff_eq!(g.median_st, 10.0, epsilon = 1e-4);
    assert_abs_diff_eq!(g.ceil_st, 19.0, epsilon = 1e-4);
    assert_eq!(g.n_syllables, 0);
}

#[test]
fn the_pull_fades_as_the_register_warms() {
    let take = ramp(0.0, 20.0);
    let pull = |n: u32| {
        let given = reg(20.0, 22.0, 24.0, n);
        f64::from(given.floor_st - grading_register(&given, &take, 3).floor_st)
    };
    let pulls: Vec<f64> = (0..=30).map(pull).collect();
    for pair in pulls.windows(2) {
        assert!(pair[1] < pair[0], "pull grew as n rose: {pulls:?}");
    }
    // At 29 syllables it is nearly gone (3/32 · 1/30 of 19 st), and at 30 it is none.
    assert_abs_diff_eq!(pulls[29], 19.0 * 3.0 / 32.0 / 30.0, epsilon = 1e-4);
    assert_eq!(pulls[30], 0.0);
}

#[test]
fn more_syllables_in_the_take_pull_harder() {
    let given = reg(20.0, 22.0, 24.0, 4);
    let take = ramp(0.0, 20.0);
    let floors: Vec<f32> = [1, 2, 3, 6, 12, 1000]
        .iter()
        .map(|&u| grading_register(&given, &take, u).floor_st)
        .collect();
    for pair in floors.windows(2) {
        assert!(pair[1] < pair[0], "{floors:?}");
    }
}

#[test]
fn a_huge_syllable_count_is_finite() {
    let g = grading_register(&reg(10.0, 12.0, 14.0, 29), &ramp(0.0, 20.0), u32::MAX);
    assert!([g.floor_st, g.median_st, g.ceil_st]
        .iter()
        .all(|v| v.is_finite()));
    assert_eq!(g.n_syllables, 29);
}

#[test]
fn the_result_is_at_least_four_semitones_wide() {
    // A narrow given register and a level take: the blend is widened about its midpoint.
    let g = grading_register(&reg(14.0, 15.0, 16.0, 1), &[15.0; 30], 1);
    assert!(g.ceil_st - g.floor_st >= 4.0, "{g:?}");
    assert_abs_diff_eq!(0.5 * (g.floor_st + g.ceil_st), 15.0, epsilon = 1e-4);
}

#[test]
fn non_finite_frames_are_ignored() {
    let given = reg(20.0, 22.0, 24.0, 1);
    let mut noisy = ramp(0.0, 20.0);
    noisy.extend([f32::NAN, f32::INFINITY]);
    assert_eq!(
        grading_register(&given, &noisy, 3),
        grading_register(&given, &ramp(0.0, 20.0), 3)
    );
}

proptest! {
    /// Whatever the inputs: deterministic, ordered, at least 4 st wide, finite, the count kept,
    /// coldness kept, and each level between the given one and the take's percentile (unless the
    /// 4 st minimum widened it).
    #[test]
    fn a_blend_is_well_formed(
        floor in -5.0f32..60.0,
        width in 4.0f32..20.0,
        n in 0u32..60,
        lo in -5.0f32..60.0,
        spread in 0.0f32..20.0,
        frames in 1usize..60,
        u in 0u32..40,
    ) {
        let given = reg(floor, floor + 0.5 * width, floor + width, n);
        let take: Vec<f32> = (0..frames)
            .map(|i| lo + spread * i as f32 / frames as f32)
            .collect();
        let g = grading_register(&given, &take, u);
        prop_assert_eq!(&g, &grading_register(&given, &take, u));
        prop_assert!(g.ceil_st - g.floor_st >= 4.0, "{:?}", g);
        prop_assert!(g.floor_st <= g.median_st && g.median_st <= g.ceil_st, "{:?}", g);
        prop_assert!([g.floor_st, g.median_st, g.ceil_st].iter().all(|v| v.is_finite()));
        prop_assert_eq!(g.n_syllables, n);
        prop_assert_eq!(is_cold(&g), is_cold(&given));
        if !is_cold(&given) || u == 0 {
            prop_assert_eq!(&g, &given);
        }
        let take_lo = take.iter().copied().fold(f32::INFINITY, f32::min);
        let take_hi = take.iter().copied().fold(f32::NEG_INFINITY, f32::max);
        let mid = 0.5 * (g.floor_st + g.ceil_st);
        let lo_bound = given.floor_st.min(take_lo).min(mid - 2.0) - 1e-3;
        let hi_bound = given.ceil_st.max(take_hi).max(mid + 2.0) + 1e-3;
        prop_assert!(g.floor_st >= lo_bound && g.ceil_st <= hi_bound, "{:?} from {:?}", g, given);
    }
}
