//! Ruling R154: `resegment` redoes an analysis's nuclei and boundaries under other nucleus
//! settings from its stored tracks, without tracking pitch again, so the settings can be tuned
//! against an aligner's boundaries over thousands of cached analyses.

use tonalkit::{analyze, resegment, AnalyzeOptions, RegisterSource, SegmentError};
use tonalkit_testkit::{register_for, synth_fluent, FluentSpec, FluentSyllable};

const RATE: u32 = 16_000;

fn phrase(dip_db: f32, seed: u64) -> Vec<f32> {
    let syl = |chao: Vec<f32>, onset| FluentSyllable {
        chao,
        dur_ms: 220.0,
        unvoiced_onset_ms: onset,
    };
    synth_fluent(&FluentSpec {
        floor_hz: 110.0,
        ceil_hz: 190.0,
        lead_ms: 200.0,
        tail_ms: 200.0,
        syllables: vec![
            syl(vec![5.0, 5.0], 0.0),
            syl(vec![3.0, 5.0], 0.0),
            syl(vec![2.0, 1.0, 4.0], 40.0),
            syl(vec![5.0, 1.0], 0.0),
            syl(vec![5.0, 5.0], 0.0),
        ],
        glide_ms: 40.0,
        dip_db,
        dip_ms: 60.0,
        snr_db: Some(30.0),
        seed,
    })
    .pcm
}

#[test]
fn the_default_settings_give_back_the_analysis_unchanged() {
    for (dip, seed) in [(0.0, 1), (3.0, 2), (8.0, 3)] {
        let pcm = phrase(dip, seed);
        let cold = analyze(&pcm, RATE, None, &AnalyzeOptions::default()).unwrap();
        assert_eq!(resegment(&cold, 2.0, 6).unwrap(), cold);
        let given = register_for(110.0, 190.0);
        let warm = analyze(&pcm, RATE, Some(&given), &AnalyzeOptions::default()).unwrap();
        assert_eq!(resegment(&warm, 2.0, 6).unwrap(), warm);
    }
}

#[test]
fn a_deeper_dip_rule_merges_nuclei_and_a_shallower_one_keeps_them_apart() {
    let a = analyze(&phrase(3.0, 4), RATE, None, &AnalyzeOptions::default()).unwrap();
    let strict = resegment(&a, 12.0, 6).unwrap();
    let loose = resegment(&a, 0.5, 6).unwrap();
    assert!(strict.nuclei.len() <= a.nuclei.len());
    assert!(loose.nuclei.len() >= a.nuclei.len());
    assert!(
        strict.nuclei.len() < loose.nuclei.len(),
        "{} vs {}",
        strict.nuclei.len(),
        loose.nuclei.len()
    );
    for r in [&strict, &loose] {
        assert_eq!(r.f0, a.f0);
        assert_eq!(r.energy, a.energy);
        assert_eq!(r.speech, a.speech);
        assert_eq!(r.voiced_st, a.voiced_st);
        assert_eq!(r.issues, a.issues);
        let region = r.speech.as_ref().unwrap();
        assert!(r
            .boundaries
            .iter()
            .all(|&b| b >= region.start && b <= region.end));
    }
}

#[test]
fn a_cold_start_register_counts_the_new_nuclei_and_a_given_one_is_kept() {
    let pcm = phrase(3.0, 5);
    let cold = analyze(&pcm, RATE, None, &AnalyzeOptions::default()).unwrap();
    assert_eq!(cold.register_source, RegisterSource::ColdStart);
    let merged = resegment(&cold, 12.0, 30).unwrap();
    assert_ne!(merged.nuclei.len(), cold.nuclei.len());
    assert_eq!(
        merged.register.n_syllables,
        u32::try_from(merged.nuclei.len()).unwrap()
    );
    let given = register_for(110.0, 190.0);
    let warm = analyze(&pcm, RATE, Some(&given), &AnalyzeOptions::default()).unwrap();
    assert_eq!(resegment(&warm, 12.0, 30).unwrap().register, warm.register);
}

#[test]
fn silence_has_nothing_to_resegment() {
    let a = analyze(&vec![0.0; 16_000], RATE, None, &AnalyzeOptions::default()).unwrap();
    let r = resegment(&a, 1.0, 3).unwrap();
    assert!(r.nuclei.is_empty() && r.boundaries.is_empty());
}

#[test]
fn settings_outside_their_range_are_refused() {
    let a = analyze(&phrase(3.0, 6), RATE, None, &AnalyzeOptions::default()).unwrap();
    for (dip, gap) in [
        (-0.1, 6),
        (f32::NAN, 6),
        (f32::INFINITY, 6),
        (41.0, 6),
        (2.0, 0),
        (2.0, 101),
    ] {
        assert!(
            matches!(resegment(&a, dip, gap), Err(SegmentError { .. })),
            "{dip} {gap}"
        );
    }
}

#[test]
fn resegmenting_is_deterministic_and_idempotent() {
    let a = analyze(&phrase(2.0, 7), RATE, None, &AnalyzeOptions::default()).unwrap();
    let once = resegment(&a, 4.0, 9).unwrap();
    assert_eq!(resegment(&a, 4.0, 9).unwrap(), once);
    assert_eq!(resegment(&once, 4.0, 9).unwrap(), once);
}

mod sweep;

#[test]
fn a_segmentation_file_is_read_as_the_harness_writes_it() {
    let t = sweep::Tuning::parse(
        r#"{"schema": "tonalkit.segmentation.v1", "dip_db": 3.0, "min_nucleus_gap": 8,
            "decode": {"dur_sigma": 0.6}}"#,
    )
    .unwrap();
    assert_eq!((t.dip_db, t.min_nucleus_gap), (3.0, 8));
    let calib: serde_json::Value =
        serde_json::from_str(&t.calib(include_str!("../../../packs/cmn/cmn.calib.json"))).unwrap();
    assert_eq!(calib["decode"]["dur_sigma"], 0.6);
    assert_eq!(calib["decode"]["insertion_llr"], -2.0); // the rest kept
    assert!(sweep::Tuning::parse(r#"{"schema": "x"}"#).is_err());
    assert!(sweep::Tuning::parse("{").is_err());
}

#[test]
fn without_the_variable_the_sweeps_use_the_shipped_pack() {
    if std::env::var_os("TONALKIT_SEGMENTATION").is_none() {
        assert!(sweep::Tuning::from_env().is_none());
    }
}
