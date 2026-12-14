//! A native non-final tone 4 is a half fall (ruling R140).
//!
//! Before a following syllable, native speakers' tone 4 falls from the top to about the middle
//! of their range (Chao 5-3) rather than to the floor: the gate deck's 一 (yì before tones 1-3)
//! and its classifiers after 一 (yí) are all non-final tone 4s, and on the volunteer gate they
//! were the most common failure, graded as a flat tone 1 with `WiderRange`/`EndLower`. The
//! `cmn-standard` non-final tone 4 is now a mixture of the half fall (0.75) and the full 5-1
//! fall (0.25), as R47 did for the half-third, so a learner's full fall keeps its credit.

mod sweep;

use sweep::{assess_reading, cmn, knots, RATE};
use tonalkit::{analyze, AnalyzeOptions, LanguagePack};
use tonalkit_testkit::{synth_fluent, FluentSpec, FluentSyllable, Speaker, FLUENT_SPEAKERS};

/// Readings with a non-final tone 4, as the gate deck has them (一 first, or a classifier after
/// yí), and one with a tone 1 in each non-final place to check that tone 1 isn't heard as 4.
const T4_READINGS: [[&str; 3]; 4] = [
    ["4", "1", "3"],
    ["4", "2", "2"],
    ["2", "4", "1"],
    ["4", "3", "1"],
];
const T1_READINGS: [[&str; 3]; 2] = [["1", "2", "3"], ["2", "1", "4"]];

/// `reading` spoken fluently by `speaker`, each non-final tone 4 falling from Chao 5 to `t4_end`.
fn spoken(reading: &[&str], speaker: &Speaker, t4_end: f32) -> Vec<f32> {
    let last = reading.len() - 1;
    synth_fluent(&FluentSpec {
        floor_hz: speaker.floor_hz,
        ceil_hz: speaker.ceil_hz,
        lead_ms: 200.0,
        tail_ms: 200.0,
        syllables: reading
            .iter()
            .enumerate()
            .map(|(i, &tone)| {
                let k = if tone == "4" && i != last {
                    vec![5.0, t4_end]
                } else {
                    knots(tone, i == last)
                };
                FluentSyllable::at_rate(k, 5.0)
            })
            .collect(),
        glide_ms: 40.0,
        dip_db: 3.0,
        dip_ms: 80.0,
        snr_db: None,
        seed: 1,
    })
    .pcm
}

/// For each clip of `readings` that segments into three syllables: `p_correct` of syllable `i`
/// graded as spoken, and graded with `instead` in its place.
fn grades(
    pack: &LanguagePack,
    readings: &[[&str; 3]],
    t4_end: f32,
    tone: &str,
    instead: &str,
) -> Vec<(String, f32, f32)> {
    let mut out = Vec::new();
    for speaker in FLUENT_SPEAKERS.iter() {
        for reading in readings {
            let a = analyze(
                &spoken(reading, speaker, t4_end),
                RATE,
                Some(&speaker.register()),
                &AnalyzeOptions::default(),
            )
            .unwrap();
            if a.nuclei.len() != 3 {
                continue;
            }
            let right = assess_reading(&a, pack, reading);
            for (i, &t) in reading.iter().enumerate().take(2) {
                if t != tone {
                    continue;
                }
                let mut wrong = reading.to_vec();
                wrong[i] = instead;
                let p_wrong = assess_reading(&a, pack, &wrong).syllables[i].p_correct;
                let what = format!("{} {} syllable {i}", speaker.name, reading.join("-"));
                out.push((what, right.syllables[i].p_correct, p_wrong));
            }
        }
    }
    assert!(out.len() >= 8, "too few clips segmented: {out:?}");
    out
}

#[test]
fn a_native_half_fall_grades_as_tone_4_not_tone_1() {
    for (what, p4, p1) in grades(&cmn(), &T4_READINGS, 3.0, "4", "1") {
        assert!(p4 >= 0.6, "{what}: half fall graded {p4} as tone 4");
        assert!(
            p1 < 0.5 && p1 < p4,
            "{what}: half fall graded {p1} as tone 1 ({p4} as 4)"
        );
    }
}

#[test]
fn a_learners_full_fall_keeps_its_credit() {
    for (what, p4, p1) in grades(&cmn(), &T4_READINGS, 1.0, "4", "1") {
        assert!(p4 >= 0.6, "{what}: full fall graded {p4} as tone 4");
        assert!(p1 < 0.5, "{what}: full fall graded {p1} as tone 1");
    }
}

#[test]
fn a_level_tone_1_is_not_heard_as_a_half_fall() {
    for (what, p1, p4) in grades(&cmn(), &T1_READINGS, 3.0, "1", "4") {
        assert!(p1 >= 0.6, "{what}: tone 1 graded {p1}");
        assert!(p4 < 0.5 && p4 < p1, "{what}: tone 1 graded {p4} as tone 4");
    }
}

#[test]
fn a_phrase_final_tone_4_still_expects_the_full_fall() {
    // Only non-final tone 4 changed: phrase-final it is the citation 5-1, so a final half fall
    // grades lower than a final full fall.
    let pack = cmn();
    let speaker = &FLUENT_SPEAKERS[1];
    let grade_final = |end: f32| {
        let pcm = synth_fluent(&FluentSpec {
            floor_hz: speaker.floor_hz,
            ceil_hz: speaker.ceil_hz,
            lead_ms: 200.0,
            tail_ms: 200.0,
            syllables: [knots("2", false), knots("1", false), vec![5.0, end]]
                .into_iter()
                .map(|k| FluentSyllable::at_rate(k, 5.0))
                .collect(),
            glide_ms: 40.0,
            dip_db: 3.0,
            dip_ms: 80.0,
            snr_db: None,
            seed: 1,
        })
        .pcm;
        let a = analyze(
            &pcm,
            RATE,
            Some(&speaker.register()),
            &AnalyzeOptions::default(),
        )
        .unwrap();
        assert_eq!(a.nuclei.len(), 3);
        assess_reading(&a, &pack, &["2", "1", "4"]).syllables[2].p_correct
    };
    let (full, half) = (grade_final(1.0), grade_final(3.0));
    assert!(
        full > half + 0.1,
        "final full fall {full}, final half fall {half}"
    );
}
