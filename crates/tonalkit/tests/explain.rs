//! `explain`: everything a readout draws for one graded utterance, from the analysis and the same
//! request `assess` takes (ruling R128).
//!
//! The shared fixture `fixtures/spoken-413.wav` (tones 4 1 3, labels yi bei shui) explains to
//! `fixtures/spoken-413.explain.json`, which the WASM build must reproduce within 1e-4 as it does
//! the assessment. Rewrite it on purpose with `UPDATE_FIXTURES=1 cargo test -p tonalkit --test
//! explain`.

use std::path::Path;

use serde_json::Value;
use tonalkit::{
    analyze, assess, decode, explain, lattice, AccentId, Analysis, AnalyzeOptions, AssessRequest,
    Candidate, CandidateId, Explanation, GradingTarget, LanguagePack, MeasureStatus, ToneId,
    ToneTarget, WeightedTone, CONTOUR_POINTS,
};

const CMN_TOML: &str = include_str!("../../../packs/cmn/cmn.toml");
const CMN_CALIB: &str = include_str!("../../../packs/cmn/cmn.calib.json");
const FIXTURES: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../fixtures");
const RATE: u32 = 16_000;
/// Absolute tolerance on each number against the checked-in explanation (ruling R41).
const TOLERANCE: f64 = 1e-4;

fn cmn() -> LanguagePack {
    LanguagePack::from_toml(CMN_TOML, Some(CMN_CALIB)).unwrap()
}

fn fixture_pcm() -> Vec<f32> {
    let path = Path::new(FIXTURES).join("spoken-413.wav");
    let mut reader = hound::WavReader::open(&path)
        .unwrap_or_else(|e| panic!("{} is unreadable ({e})", path.display()));
    let spec = reader.spec();
    assert_eq!((spec.channels, spec.sample_rate), (1, RATE));
    reader.samples::<f32>().collect::<Result<_, _>>().unwrap()
}

fn analysed(pcm: &[f32]) -> Analysis {
    analyze(pcm, RATE, None, &AnalyzeOptions::default()).unwrap()
}

/// The request `tonalkit assess --tones "4 1 3" --labels "yi bei shui"` makes.
fn request(tones: &[&str], labels: &[&str]) -> AssessRequest {
    AssessRequest {
        grading: GradingTarget {
            accent: AccentId("cmn-standard".into()),
            style: None,
            style_weight: 0.0,
        },
        intended: Candidate {
            id: CandidateId("intended".into()),
            targets: tones
                .iter()
                .enumerate()
                .map(|(i, tone)| ToneTarget {
                    tone: ToneId((*tone).into()),
                    lexical_variants: Vec::new(),
                    label: labels.get(i).map(|l| (*l).to_owned()),
                })
                .collect(),
        },
        distractors: Vec::new(),
        external: Vec::new(),
        compare_accents: Vec::new(),
    }
}

fn request_413() -> AssessRequest {
    request(&["4", "1", "3"], &["yi", "bei", "shui"])
}

fn explained_413() -> (Analysis, Explanation) {
    let analysis = analysed(&fixture_pcm());
    let explanation = explain(&analysis, &cmn(), &request_413()).unwrap();
    (analysis, explanation)
}

/// Every number in `v`, depth first.
fn numbers(v: &Value, out: &mut Vec<f64>) {
    match v {
        Value::Number(n) => out.push(n.as_f64().unwrap()),
        Value::Array(items) => items.iter().for_each(|i| numbers(i, out)),
        Value::Object(map) => map.values().for_each(|i| numbers(i, out)),
        _ => {}
    }
}

#[test]
fn the_fixture_explains_three_syllables_in_order_inside_the_clip() {
    let (analysis, e) = explained_413();
    assert_eq!(e.schema, "tonalkit.explain.v1");
    assert_eq!(e.frame_ms, 10);
    assert_eq!(e.pitch.len(), analysis.f0.frames.len());
    assert_eq!(e.syllables.len(), 3);
    let labels: Vec<_> = e.syllables.iter().map(|s| s.label.as_deref()).collect();
    assert_eq!(labels, [Some("yi"), Some("bei"), Some("shui")]);
    let expected: Vec<_> = e.syllables.iter().map(|s| s.expected.0.as_str()).collect();
    assert_eq!(expected, ["4", "1", "3"]);

    let mut previous_end = 0.0_f32;
    for s in &e.syllables {
        assert!(s.start_ms >= previous_end, "{s:?} overlaps the previous");
        assert!(s.start_ms < s.end_ms, "{s:?} is empty");
        assert!(
            s.end_ms <= e.duration_ms,
            "{s:?} ends after {}",
            e.duration_ms
        );
        previous_end = s.end_ms;
        assert_eq!(s.target.len(), CONTOUR_POINTS);
        assert_eq!(s.measured.as_ref().map(Vec::len), Some(CONTOUR_POINTS));
        assert_eq!(s.status, MeasureStatus::Partial, "cold start: {s:?}");
    }
}

#[test]
fn the_pitch_track_is_on_the_frame_grid_and_null_only_where_unvoiced() {
    let (analysis, e) = explained_413();
    for (i, (p, frame)) in e.pitch.iter().zip(&analysis.f0.frames).enumerate() {
        assert_eq!(p.t_ms, i as f32 * 10.0);
        assert_eq!(p.chao.is_some(), frame.hz.is_some(), "frame {i}");
        assert_eq!(p.voiced_p, frame.voiced_p);
    }
    assert!(e.pitch.iter().any(|p| p.chao.is_some()));
    assert!(e.pitch.iter().any(|p| p.chao.is_none()));
    // The register maps the voiced frames onto Chao 1..5, give or take the tails.
    let voiced: Vec<f32> = e.pitch.iter().filter_map(|p| p.chao).collect();
    assert!(voiced.iter().all(|c| (0.0..=6.0).contains(c)), "{voiced:?}");
}

#[test]
fn every_number_is_finite() {
    let (_, e) = explained_413();
    let mut all = Vec::new();
    numbers(&serde_json::to_value(&e).unwrap(), &mut all);
    assert!(all.len() > 100);
    assert!(all.iter().all(|v| v.is_finite()));
}

#[test]
fn the_grades_are_the_assessments() {
    let (analysis, e) = explained_413();
    let a = assess(&analysis, &cmn(), &request_413()).unwrap();
    assert_eq!(e.overall, a.overall);
    assert_eq!(e.intended_rank, a.intended_rank);
    assert_eq!(e.syllables.len(), a.syllables.len());
    for (x, s) in e.syllables.iter().zip(&a.syllables) {
        assert_eq!(x.p_correct, s.p_correct);
        assert_eq!(x.heard, s.heard);
        assert_eq!(x.deltas, s.deltas);
        assert_eq!(x.expected, s.expected);
    }
    // The fixture's first syllable has advice, so the comparison above is not vacuous.
    assert!(!e.syllables[0].deltas.is_empty());
}

#[test]
fn the_register_update_is_the_assessments() {
    // A cold start: the analysis's own register, counting the measured syllables.
    let (analysis, e) = explained_413();
    let a = assess(&analysis, &cmn(), &request_413()).unwrap();
    assert_eq!(e.register_update, a.register_update);
    assert_eq!(e.register_update.n_syllables, 3);
    let r = &e.register_update;
    assert!([r.floor_st, r.median_st, r.ceil_st]
        .iter()
        .all(|v| v.is_finite()));
    assert!(r.floor_st < r.ceil_st);

    // A given register is merged with this take, exactly as `assess` merges it.
    let warm = analyze(
        &fixture_pcm(),
        RATE,
        Some(&e.register_update),
        &AnalyzeOptions::default(),
    )
    .unwrap();
    let e2 = explain(&warm, &cmn(), &request_413()).unwrap();
    let a2 = assess(&warm, &cmn(), &request_413()).unwrap();
    assert_eq!(e2.register_update, a2.register_update);
    assert_eq!(e2.register_update.n_syllables, 6);
}

#[test]
fn silence_leaves_a_register_update_with_no_syllables() {
    let analysis = analysed(&vec![0.0; RATE as usize]);
    let e = explain(&analysis, &cmn(), &request_413()).unwrap();
    assert_eq!(e.register_update.n_syllables, 0);
    let r = &e.register_update;
    assert!([r.floor_st, r.median_st, r.ceil_st]
        .iter()
        .all(|v| v.is_finite()));
}

#[test]
fn targets_have_the_tones_shapes() {
    let (_, e) = explained_413();
    let t4 = &e.syllables[0].target;
    assert!(t4[0] - t4[CONTOUR_POINTS - 1] > 2.0, "tone 4 falls: {t4:?}");
    let t1 = &e.syllables[1].target;
    let (lo, hi) = t1
        .iter()
        .fold((f32::MAX, f32::MIN), |(lo, hi), &v| (lo.min(v), hi.max(v)));
    assert!(hi - lo <= 0.5, "tone 1 is level: {t1:?}");
    assert!(lo > 4.0, "tone 1 is high: {t1:?}");
}

#[test]
fn the_target_is_the_weighted_mixture_in_context() {
    // Non-final tone 3 is the pack's half-third mixture: 0.75 x [2, 1] and 0.25 x [2, 1, 4]. Its
    // average ends at 0.75 x 1 + 0.25 x 4 = 1.75.
    let analysis = analysed(&fixture_pcm());
    let e = explain(&analysis, &cmn(), &request(&["3", "1", "4"], &[])).unwrap();
    let t3 = &e.syllables[0].target;
    assert!((t3[0] - 2.0).abs() < 1e-5, "{t3:?}");
    assert!((t3[CONTOUR_POINTS - 1] - 1.75).abs() < 1e-5, "{t3:?}");
    assert_eq!(e.syllables[0].label, None);
}

#[test]
fn spans_and_contours_are_the_decoders_among_distractors() {
    let analysis = analysed(&fixture_pcm());
    let mut req = request_413();
    req.distractors = vec![
        Candidate {
            id: CandidateId("d1".into()),
            ..request(&["1", "1", "3"], &[]).intended
        },
        Candidate {
            id: CandidateId("d2".into()),
            ..request(&["4", "1"], &[]).intended
        },
    ];
    let e = explain(&analysis, &cmn(), &req).unwrap();
    let a = assess(&analysis, &cmn(), &req).unwrap();
    assert_eq!(e.intended_rank, a.intended_rank);
    let ps: Vec<f32> = a.syllables.iter().map(|s| s.p_correct).collect();
    assert_eq!(
        ps,
        e.syllables.iter().map(|s| s.p_correct).collect::<Vec<_>>()
    );

    let mut candidates = req.distractors.clone();
    candidates.insert(1, req.intended.clone());
    let decoded = decode(&analysis, &cmn(), &req.grading, &candidates).unwrap();
    let intended = decoded
        .candidates
        .iter()
        .find(|c| c.id == req.intended.id)
        .unwrap();
    let tbus = lattice(&analysis, &cmn(), &req.grading).unwrap().tbus;
    for (x, fit) in e.syllables.iter().zip(&intended.syllables) {
        assert_eq!(x.start_ms, fit.span.start_frame as f32 * 10.0);
        assert_eq!(x.end_ms, fit.span.end_frame as f32 * 10.0);
        // Each syllable sits on a nucleus here, so its contour is the lattice's for that TBU.
        let tbu = tbus.iter().find(|t| t.span == fit.span).unwrap();
        assert_eq!(x.measured.as_ref(), tbu.shape.as_ref().map(|s| &s.contour));
    }
}

#[test]
fn lexical_variants_share_the_target_by_weight() {
    // Tone 1 ([5, 5]) with tone 4 as an even variant. Non-final tone 4 is the mixture 0.75·[5, 3] +
    // 0.25·[5, 1] (R140), whose mean ends at 2.5, so the target starts at 5 and ends at 3.75.
    let analysis = analysed(&fixture_pcm());
    let mut req = request(&["4", "1", "3"], &[]);
    req.intended.targets[1].lexical_variants = vec![WeightedTone {
        tone: ToneId("4".into()),
        weight: 0.5,
    }];
    let e = explain(&analysis, &cmn(), &req).unwrap();
    let t = &e.syllables[1].target;
    assert!((t[0] - 5.0).abs() < 1e-5, "{t:?}");
    assert!((t[CONTOUR_POINTS - 1] - 3.75).abs() < 1e-5, "{t:?}");
    let a = assess(&analysis, &cmn(), &req).unwrap();
    assert_eq!(e.syllables[1].p_correct, a.syllables[1].p_correct);
}

#[test]
fn a_stored_register_sets_the_pitch_scale() {
    // The same voice against a register 12 semitones higher reads 4 x 12 / span Chao lower.
    let pcm = fixture_pcm();
    let cold = analysed(&pcm);
    let mut high = cold.register.clone();
    high.floor_st += 12.0;
    high.ceil_st += 12.0;
    high.median_st += 12.0;
    high.n_syllables = 100;
    let warm = analyze(&pcm, RATE, Some(&high), &AnalyzeOptions::default()).unwrap();
    let span = f64::from(cold.register.ceil_st - cold.register.floor_st);
    let shift = (4.0 * 12.0 / span) as f32;
    let a = explain(&cold, &cmn(), &request_413()).unwrap();
    let b = explain(&warm, &cmn(), &request_413()).unwrap();
    for (p, q) in a.pitch.iter().zip(&b.pitch) {
        if let (Some(x), Some(y)) = (p.chao, q.chao) {
            assert!((x - y - shift).abs() < 1e-3, "{x} vs {y}");
        }
    }
}

#[test]
fn silence_measures_nothing_and_is_no_error() {
    let analysis = analysed(&vec![0.0; RATE as usize]);
    let e = explain(&analysis, &cmn(), &request_413()).unwrap();
    assert_eq!(e.syllables.len(), 3);
    for s in &e.syllables {
        assert_eq!(s.status, MeasureStatus::NotMeasured);
        assert_eq!(s.measured, None);
        assert!(s.start_ms <= s.end_ms && s.end_ms <= e.duration_ms);
        assert_eq!(s.target.len(), CONTOUR_POINTS);
    }
    assert_eq!(e.overall, None);
    assert!(e.pitch.iter().all(|p| p.chao.is_none()));
    let json = serde_json::to_value(&e).unwrap();
    assert_eq!(json["syllables"][0]["measured"], Value::Null);
    assert_eq!(json["syllables"][0]["status"], "not_measured");
}

#[test]
fn a_tone_outside_the_pack_is_assess_s_error() {
    let analysis = analysed(&fixture_pcm());
    let bad = request(&["4", "9", "3"], &[]);
    let want = assess(&analysis, &cmn(), &bad).unwrap_err();
    assert_eq!(explain(&analysis, &cmn(), &bad).unwrap_err(), want);
}

#[test]
fn status_serialises_in_lower_case() {
    for (status, text) in [
        (MeasureStatus::Measured, "\"measured\""),
        (MeasureStatus::Partial, "\"partial\""),
        (MeasureStatus::NotMeasured, "\"not_measured\""),
    ] {
        assert_eq!(serde_json::to_string(&status).unwrap(), text);
    }
}

/// The checked-in `fixtures/spoken-413.explain.json` matches a fresh run within tolerance (the WASM
/// parity test reads the same file). `UPDATE_FIXTURES=1` rewrites it.
#[test]
fn the_checked_in_explanation_matches_a_fresh_run() {
    let (_, e) = explained_413();
    let fresh = serde_json::to_string_pretty(&e).unwrap() + "\n";
    let path = Path::new(FIXTURES).join("spoken-413.explain.json");
    if std::env::var("UPDATE_FIXTURES").is_ok_and(|v| v == "1") {
        std::fs::write(&path, &fresh).unwrap();
    }
    let hint =
        "run `UPDATE_FIXTURES=1 cargo test -p tonalkit --test explain` to update it on purpose";
    let old = std::fs::read(&path)
        .unwrap_or_else(|e| panic!("{} is unreadable ({e}); {hint}", path.display()));
    let old: Value = serde_json::from_slice(&old).unwrap();
    let new: Value = serde_json::from_str(&fresh).unwrap();
    let max = json_max_diff(&old, &new, TOLERANCE)
        .unwrap_or_else(|e| panic!("fixtures/spoken-413.explain.json differs: {e}; {hint}"));
    println!("explain fixture drift: json max |diff| = {max:e}");
    // It reads back as the typed explanation.
    let typed: Explanation = serde_json::from_value(old).unwrap();
    assert_eq!(typed.syllables.len(), 3);
}

/// The largest numeric `|want - got|` anywhere in two JSON values, or a description of the first
/// place they differ: a number off by more than `tol`, or any string, bool, null, array length,
/// object key or type that is not identical. (The same comparer as the CLI's and the FFI's tests.)
fn json_max_diff(want: &Value, got: &Value, tol: f64) -> Result<f64, String> {
    fn walk(path: &str, want: &Value, got: &Value, tol: f64, max: &mut f64) -> Result<(), String> {
        match (want, got) {
            (Value::Number(w), Value::Number(g)) => {
                let (w, g) = (w.as_f64().unwrap(), g.as_f64().unwrap());
                let diff = (w - g).abs();
                if diff.is_nan() || diff > tol {
                    return Err(format!("{path}: {w} vs {g} (|diff| {diff:e} > {tol:e})"));
                }
                *max = max.max(diff);
                Ok(())
            }
            (Value::Array(w), Value::Array(g)) => {
                if w.len() != g.len() {
                    return Err(format!("{path}: {} elements vs {}", w.len(), g.len()));
                }
                for (i, (w, g)) in w.iter().zip(g).enumerate() {
                    walk(&format!("{path}[{i}]"), w, g, tol, max)?;
                }
                Ok(())
            }
            (Value::Object(w), Value::Object(g)) => {
                if let Some(key) = w.keys().find(|k| !g.contains_key(*k)) {
                    return Err(format!(
                        "{path}: key {key:?} is missing from the other side"
                    ));
                }
                if let Some(key) = g.keys().find(|k| !w.contains_key(*k)) {
                    return Err(format!("{path}: unexpected key {key:?}"));
                }
                for (key, w) in w {
                    walk(&format!("{path}.{key}"), w, &g[key], tol, max)?;
                }
                Ok(())
            }
            (w, g) if w == g => Ok(()),
            (w, g) => Err(format!("{path}: {w} vs {g}")),
        }
    }
    let mut max = 0.0_f64;
    walk("$", want, got, tol, &mut max)?;
    Ok(max)
}
