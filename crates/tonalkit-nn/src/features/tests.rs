use approx::assert_relative_eq;
use tonalkit_core::{EnergyTrack, F0Track, RegisterSource};

use super::*;

/// Floor 100 Hz, ceiling 200 Hz: Chao 1 at 100 Hz, 5 at 200 Hz.
fn register() -> Register {
    Register {
        floor_st: hz_to_st(100.0),
        median_st: hz_to_st(141.42),
        ceil_st: hz_to_st(200.0),
        n_syllables: 40,
    }
}

fn analysis(hz: &[Option<f32>], db: &[f32]) -> Analysis {
    Analysis {
        f0: F0Track {
            frames: hz
                .iter()
                .map(|&hz| F0Frame {
                    hz,
                    voiced_p: if hz.is_some() { 0.9 } else { 0.1 },
                })
                .collect(),
            provider: "test".into(),
        },
        energy: EnergyTrack { db: db.to_vec() },
        nuclei: vec![],
        boundaries: vec![],
        speech: None,
        register: register(),
        register_source: RegisterSource::Given,
        voiced_st: vec![],
        issues: vec![],
        sonority: vec![],
    }
}

fn span(start: u32, end: u32) -> TbuSpan {
    TbuSpan {
        start_frame: start,
        end_frame: end,
    }
}

/// `n` frames gliding from `from` Hz to `to` Hz, all voiced, at -20 dB.
fn glide(n: usize, from: f32, to: f32) -> Vec<Option<f32>> {
    (0..n)
        .map(|i| Some(from + (to - from) * i as f32 / (n.max(2) - 1) as f32))
        .collect()
}

fn ch(input: &ToneInput, channel: usize) -> &[f32] {
    &input.features[channel * FRAMES..(channel + 1) * FRAMES]
}

fn one(a: &Analysis, spans: &[TbuSpan], i: usize) -> ToneInput {
    syllable_inputs(a, &register(), spans)[i]
        .clone()
        .expect("an input")
}

#[test]
fn sizes_match_the_recommended_model() {
    assert_eq!((CHANNELS, FRAMES, SCALARS), (5, 96, 10));
    assert_eq!(FEATURES, "tone-features-v1");
    let a = analysis(&glide(60, 120.0, 180.0), &[-20.0; 60]);
    let x = one(&a, &[span(0, 20), span(20, 40), span(40, 60)], 1);
    assert_eq!(x.features.len(), CHANNELS * FRAMES);
    assert_eq!(x.target.len(), FRAMES);
    assert_eq!(x.scalars.len(), SCALARS);
}

#[test]
fn one_output_per_span_and_none_for_an_empty_one() {
    let a = analysis(&glide(60, 120.0, 180.0), &[-20.0; 60]);
    let out = syllable_inputs(
        &a,
        &register(),
        &[span(0, 20), span(25, 25), span(30, 29), span(40, 60)],
    );
    assert_eq!(out.len(), 4);
    assert!(out[0].is_some() && out[3].is_some());
    assert!(out[1].is_none() && out[2].is_none());
    assert!(syllable_inputs(&a, &register(), &[]).is_empty());
}

#[test]
fn the_target_mask_and_channel_cover_the_middle_block_only() {
    let a = analysis(&glide(60, 120.0, 180.0), &[-20.0; 60]);
    let x = one(&a, &[span(0, 20), span(20, 40), span(40, 60)], 1);
    for f in 0..FRAMES {
        let inside = (32..64).contains(&f);
        assert_eq!(x.target[f], inside, "frame {f}");
        assert_eq!(ch(&x, 4)[f], if inside { 1.0 } else { 0.0 }, "frame {f}");
    }
}

#[test]
fn pitch_is_chao_less_three_in_the_register() {
    // 100 Hz is the floor (Chao 1 → -2), 200 Hz the ceiling (Chao 5 → 2).
    let mut hz = vec![Some(100.0); 32];
    hz.extend(vec![Some(200.0); 32]);
    let a = analysis(&hz, &[-20.0; 64]);
    let x = one(&a, &[span(0, 32), span(32, 64)], 0);
    let pitch = ch(&x, 0);
    for &v in &pitch[32..64] {
        assert_relative_eq!(v, -2.0, epsilon = 1e-4);
    }
    for &v in &pitch[64..96] {
        assert_relative_eq!(v, 2.0, epsilon = 1e-4);
    }
    assert!(ch(&x, 1)[32..96].iter().all(|&v| (v - 0.9).abs() < 1e-6));
}

#[test]
fn pitch_is_clamped_to_the_limit() {
    let a = analysis(&[Some(5000.0); 10], &[-20.0; 10]);
    let x = one(&a, &[span(0, 10)], 0);
    assert!(ch(&x, 0)[32..64].iter().all(|&v| v == LIMIT));
}

#[test]
fn an_unvoiced_frame_has_no_pitch_voicing_or_delta() {
    let mut hz = glide(32, 120.0, 180.0);
    hz[10] = None;
    hz[11] = Some(f32::NAN);
    hz[12] = Some(-3.0);
    let a = analysis(&hz, &[-20.0; 32]);
    let x = one(&a, &[span(0, 32)], 0);
    for j in [10, 11, 12] {
        assert_eq!(ch(&x, 0)[32 + j], 0.0, "pitch {j}");
        assert_eq!(ch(&x, 1)[32 + j], 0.0, "voicing {j}");
        assert_eq!(ch(&x, 2)[32 + j], 0.0, "delta {j}");
    }
    // The frame after the gap has no voiced predecessor either.
    assert_eq!(ch(&x, 2)[32 + 13], 0.0);
    assert!(ch(&x, 2)[32 + 14] > 0.0);
}

#[test]
fn delta_follows_the_contour_and_restarts_in_each_block() {
    let mut hz = glide(32, 120.0, 180.0);
    hz.extend(glide(32, 180.0, 110.0));
    let a = analysis(&hz, &[-20.0; 64]);
    let x = one(&a, &[span(0, 32), span(32, 64)], 0);
    let d = ch(&x, 2);
    assert_eq!(d[32], 0.0, "first frame of the target block");
    assert!(d[33..64].iter().all(|&v| v > 0.0), "rising target");
    assert_eq!(d[64], 0.0, "first frame of the next block");
    assert!(d[65..96].iter().all(|&v| v < 0.0), "falling next");
    let p = ch(&x, 0);
    assert_relative_eq!(d[40], p[40] - p[39], epsilon = 1e-6);
}

#[test]
fn spans_are_resampled_by_nearest_frame() {
    assert_eq!(source_frame(0, 64, 0), 1);
    assert_eq!(source_frame(0, 64, 31), 63);
    assert_eq!(source_frame(10, 1, 0), 10);
    assert_eq!(source_frame(10, 1, 31), 10);
    let picked: Vec<usize> = (0..SPAN_FRAMES).map(|j| source_frame(0, 10, j)).collect();
    assert_eq!(picked.first(), Some(&0));
    assert_eq!(picked.last(), Some(&9));
    assert!(picked.windows(2).all(|w| w[0] <= w[1]));
    for f in 0..10 {
        assert!(picked.contains(&f), "frame {f} unused in a 10-frame span");
    }
    // Resampled values are frames' own values, never interpolated.
    let hz: Vec<Option<f32>> = (0..10).map(|i| Some(100.0 + 10.0 * i as f32)).collect();
    let a = analysis(&hz, &[-20.0; 10]);
    let x = one(&a, &[span(0, 10)], 0);
    for (j, &f) in picked.iter().enumerate() {
        let want = st_to_chao(hz_to_st(100.0 + 10.0 * f as f32), &register()) - 3.0;
        assert_relative_eq!(ch(&x, 0)[32 + j], want, epsilon = 1e-6);
    }
}

#[test]
fn a_missing_or_empty_neighbour_is_a_silent_block() {
    let a = analysis(&glide(40, 120.0, 180.0), &[-20.0; 40]);
    for (spans, i) in [
        (vec![span(0, 20)], 0),                           // no neighbours
        (vec![span(5, 5), span(0, 20), span(30, 30)], 1), // empty neighbours
    ] {
        let x = one(&a, &spans, i);
        for block in [0..32, 64..96] {
            for c in [0, 1, 2, 4] {
                assert!(
                    ch(&x, c)[block.clone()].iter().all(|&v| v == 0.0),
                    "channel {c}"
                );
            }
            assert!(ch(&x, 3)[block.clone()].iter().all(|&v| v == -5.0));
        }
        // An edge counts as the longest pause.
        assert_eq!(x.scalars[1], MAX_PAUSE_S);
        assert_eq!(x.scalars[2], MAX_PAUSE_S);
    }
}

#[test]
fn energy_is_relative_to_the_loudest_frame() {
    let mut db = vec![-10.0; 30];
    db[5] = 0.0;
    db[6] = -200.0;
    db[7] = f32::NAN;
    db[8] = f32::NEG_INFINITY;
    let a = analysis(&glide(30, 120.0, 180.0), &db);
    // Span of 32 frames from 0: resampled frame j is frame j (frames past the track are off it).
    let x = one(&a, &[span(0, 32)], 0);
    let e = &ch(&x, 3)[32..64];
    assert_eq!(e[0], -0.5);
    assert_eq!(e[5], 0.0);
    assert_eq!(e[6], -5.0, "clamped");
    assert_eq!(e[7], -5.0, "NaN is silence");
    assert_eq!(e[8], -5.0, "-inf is silence");
    assert_eq!(e[30], -5.0, "off the track");
    assert_eq!(e[31], -5.0, "off the track");
    // Off the f0 track too: no pitch.
    assert_eq!(ch(&x, 0)[32 + 31], 0.0);
}

#[test]
fn no_energy_track_is_silence() {
    let a = analysis(&glide(20, 120.0, 180.0), &[]);
    let x = one(&a, &[span(0, 20)], 0);
    assert!(ch(&x, 3).iter().all(|&v| v == -5.0));
}

#[test]
fn scalars_hold_duration_pauses_and_the_shape() {
    let mut hz = glide(30, 120.0, 180.0);
    hz.extend(vec![None; 10]);
    hz.extend(glide(30, 180.0, 110.0));
    let a = analysis(&hz, &[-20.0; 70]);
    let spans = [span(0, 30), span(40, 70)];
    let x = one(&a, &spans, 0);
    let shape = extract(&a.f0, &spans[0], &register())
        .expect("measured")
        .shape;
    let s = &x.scalars;
    assert_relative_eq!(s[0], 0.30, epsilon = 1e-6);
    assert_eq!(s[1], MAX_PAUSE_S);
    assert_relative_eq!(s[2], 0.10, epsilon = 1e-6);
    assert_relative_eq!(s[3], shape.onset - 3.0);
    assert_relative_eq!(s[4], shape.offset - 3.0);
    assert_relative_eq!(s[5], (shape.slope / 10.0).clamp(-LIMIT, LIMIT));
    assert_relative_eq!(s[6], shape.curvature.clamp(-LIMIT, LIMIT));
    assert_relative_eq!(s[7], shape.turning_point.unwrap_or(-1.0));
    assert_relative_eq!(s[8], shape.range);
    assert_relative_eq!(s[9], shape.f0_confidence);
    assert!(s[5] > 0.0, "rising slope");
    let y = one(&a, &spans, 1);
    assert_relative_eq!(y.scalars[1], 0.10, epsilon = 1e-6);
    assert_eq!(y.scalars[2], MAX_PAUSE_S);
}

#[test]
fn pauses_are_capped_and_never_negative() {
    let a = analysis(&glide(400, 120.0, 180.0), &[-20.0; 400]);
    let x = one(&a, &[span(0, 20), span(300, 320)], 0);
    assert_eq!(x.scalars[2], MAX_PAUSE_S, "a 2.8 s gap");
    let overlap = one(&a, &[span(0, 20), span(15, 40)], 1);
    assert_eq!(overlap.scalars[1], 0.0, "overlapping spans");
}

#[test]
fn an_unmeasurable_span_has_default_shape_scalars() {
    let a = analysis(&[None; 20], &[-20.0; 20]);
    let x = one(&a, &[span(0, 20)], 0);
    assert_eq!(&x.scalars[3..], &[0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0]);
    assert_relative_eq!(x.scalars[0], 0.2, epsilon = 1e-6);
    assert!(ch(&x, 0).iter().all(|&v| v == 0.0));
}

#[test]
fn a_degenerate_register_still_gives_finite_features() {
    let a = analysis(&glide(20, 120.0, 180.0), &[-20.0; 20]);
    let flat = Register {
        floor_st: 20.0,
        median_st: 20.0,
        ceil_st: 20.0,
        n_syllables: 0,
    };
    let x = syllable_inputs(&a, &flat, &[span(0, 20)])[0]
        .clone()
        .unwrap();
    assert!(x.features.iter().chain(&x.scalars).all(|v| v.is_finite()));
}

#[test]
fn the_same_analysis_gives_the_same_bits() {
    let a = analysis(&glide(90, 110.0, 190.0), &[-20.0; 90]);
    let spans = [span(0, 30), span(30, 60), span(60, 90)];
    let one = syllable_inputs(&a, &register(), &spans);
    let two = syllable_inputs(&a.clone(), &register(), &spans);
    let bits = |v: &[Option<ToneInput>]| -> Vec<u32> {
        v.iter()
            .flatten()
            .flat_map(|x| x.features.iter().chain(&x.scalars).map(|f| f.to_bits()))
            .collect()
    };
    assert_eq!(bits(&one), bits(&two));
}

#[cfg(not(target_family = "wasm"))]
mod props {
    use proptest::prelude::*;

    use super::*;

    fn frame() -> impl Strategy<Value = Option<f32>> {
        prop_oneof![
            Just(None),
            (1.0f32..2000.0).prop_map(Some),
            Just(Some(f32::NAN)),
            Just(Some(f32::INFINITY)),
            Just(Some(0.0)),
        ]
    }

    proptest! {
        #[test]
        fn every_input_is_finite_bounded_and_well_formed(
            hz in prop::collection::vec(frame(), 0..200),
            db in prop::collection::vec(prop_oneof![-200.0f32..20.0, Just(f32::NAN)], 0..200),
            cuts in prop::collection::vec((0u32..220, 0u32..60), 0..8),
        ) {
            let a = analysis(&hz, &db);
            let spans: Vec<TbuSpan> = cuts.iter().map(|&(s, l)| span(s, s + l)).collect();
            let out = syllable_inputs(&a, &register(), &spans);
            prop_assert_eq!(out.len(), spans.len());
            for (x, s) in out.iter().zip(&spans) {
                prop_assert_eq!(x.is_none(), s.end_frame <= s.start_frame);
                let Some(x) = x else { continue };
                prop_assert_eq!(x.features.len(), CHANNELS * FRAMES);
                prop_assert_eq!(x.scalars.len(), SCALARS);
                prop_assert!(x.target.iter().filter(|&&t| t).count() == SPAN_FRAMES);
                for v in x.features.iter().chain(&x.scalars) {
                    prop_assert!(v.is_finite() && v.abs() <= LIMIT);
                }
                prop_assert!(ch(x, 1).iter().all(|&v| (0.0..=1.0).contains(&v)));
                prop_assert!(ch(x, 3).iter().all(|&v| (-5.0..=0.0).contains(&v)));
            }
        }
    }
}
