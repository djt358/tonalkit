//! A one-syllable first take must not set the speaker's range on its own (ruling R137).
//!
//! The demo and a fresh app start with no register: the first take is graded from its own cold
//! start, and its `register_update` (or its rolled register, R111) grades the next take. When
//! that first take is a single level tone 1, the register it leaves is a 4 st band around one
//! pitch, and a fluent three-syllable second take by the same speaker used to grade 0.33 on
//! average against 0.81 on the warm register (`first_take_sweep` below). The second take is
//! now graded with the cold register moved toward its own range.

mod sweep;

use sweep::{assess_reading, cmn, cmn_tuned, knots, segmented, substitutions, RATE, READINGS};
use tonalkit::{analyze, roll_register, AnalyzeOptions, LanguagePack, Register, RollingParams};
use tonalkit_testkit::{
    synth, synth_fluent, FluentSpec, FluentSyllable, Speaker, SynthSpec, SynthSyllable,
    FLUENT_SPEAKERS,
};

/// A fluent three-syllable take (5 syllables per second, 40 ms glides) by `speaker`.
fn phrase(reading: &[&str], speaker: &Speaker) -> Vec<f32> {
    let last = reading.len() - 1;
    synth_fluent(&FluentSpec {
        floor_hz: speaker.floor_hz,
        ceil_hz: speaker.ceil_hz,
        lead_ms: 200.0,
        tail_ms: 200.0,
        syllables: reading
            .iter()
            .enumerate()
            .map(|(i, tone)| FluentSyllable::at_rate(knots(tone, i == last), 5.0))
            .collect(),
        glide_ms: 40.0,
        dip_db: 0.0,
        dip_ms: 80.0,
        snr_db: None,
        seed: 1,
    })
    .pcm
}

/// `tones` said one after another by `speaker`, 300 ms each with 80 ms between.
fn takes(tones: &[&str], speaker: &Speaker) -> Vec<f32> {
    synth(&SynthSpec {
        floor_hz: speaker.floor_hz,
        ceil_hz: speaker.ceil_hz,
        lead_ms: 200.0,
        tail_ms: 200.0,
        syllables: tones
            .iter()
            .map(|t| SynthSyllable {
                chao: knots(t, true),
                dur_ms: 300.0,
                gap_after_ms: 80.0,
                unvoiced_onset_ms: 0.0,
                creak: None,
            })
            .collect(),
        snr_db: None,
        seed: 7,
    })
    .pcm
}

/// How the first take's register is carried to the second.
#[derive(Clone, Copy, Debug)]
enum Carry {
    /// `register_update` (what the demo does).
    Update,
    /// `roll_register` with the default parameters (what `tkh eval --register-from rolling` and
    /// Bendy do).
    Rolling,
}

/// The register `first` (a cold start) leaves for the next take.
fn after_first(first: &[&str], speaker: &Speaker, carry: Carry, pack: &LanguagePack) -> Register {
    let a = analyze(
        &takes(first, speaker),
        RATE,
        None,
        &AnalyzeOptions::default(),
    )
    .unwrap();
    let graded = assess_reading(&a, pack, first);
    match carry {
        Carry::Update => graded.register_update,
        Carry::Rolling => {
            roll_register(None, &a, &graded, &RollingParams::DEFAULT)
                .unwrap()
                .register
        }
    }
}

/// `p_correct` of each syllable of `reading` spoken fluently by `speaker`, graded with
/// `register` (a cold start for `None`); `None` if it did not segment into three syllables.
fn graded(
    reading: &[&str],
    speaker: &Speaker,
    register: Option<&Register>,
    pack: &LanguagePack,
) -> Option<Vec<f32>> {
    let a = analyze(
        &phrase(reading, speaker),
        RATE,
        register,
        &AnalyzeOptions::default(),
    )
    .unwrap();
    (a.nuclei.len() == reading.len()).then(|| {
        assess_reading(&a, pack, reading)
            .syllables
            .iter()
            .map(|s| s.p_correct)
            .collect()
    })
}

fn mean(v: &[f32]) -> f32 {
    v.iter().sum::<f32>() / v.len() as f32
}

#[test]
fn a_lone_tone_1_first_take_does_not_wreck_the_next_take() {
    let pack = cmn();
    for carry in [Carry::Update, Carry::Rolling] {
        for speaker in FLUENT_SPEAKERS.iter() {
            let register = after_first(&["1"], speaker, carry, &pack);
            for reading in [["4", "1", "2"], ["2", "3", "4"]] {
                let Some(cold) = graded(&reading, speaker, None, &pack) else {
                    continue;
                };
                let after = graded(&reading, speaker, Some(&register), &pack)
                    .expect("segments the same with any register");
                let what = format!("{carry:?}, {}, {}", speaker.name, reading.join("-"));
                // No worse than having no register at all, give or take, and every syllable
                // still more likely right than wrong.
                assert!(
                    mean(&after) >= mean(&cold) - 0.05,
                    "{what}: {after:?} after a lone tone 1, {cold:?} from a cold start"
                );
                assert!(
                    after.iter().all(|&p| p >= 0.5),
                    "{what}: {after:?} after a lone tone 1"
                );
            }
        }
    }
}

#[test]
fn a_warm_register_grades_exactly_as_before() {
    // R137 touches only cold registers: the warm one is used as given, whatever the take.
    let pack = cmn();
    let speaker = &FLUENT_SPEAKERS[0];
    let warm = speaker.register();
    let reading = ["4", "1", "2"];
    let a = analyze(
        &phrase(&reading, speaker),
        RATE,
        Some(&warm),
        &AnalyzeOptions::default(),
    )
    .unwrap();
    assert_eq!(tonalkit::grading_register(&a), warm);
    assert_eq!(a.register, warm);
    let _ = assess_reading(&a, &pack, &reading);
}

#[test]
fn the_analysis_keeps_the_given_register_and_the_update_learns_the_take_once() {
    // Grading blends; `a.register` stays what the caller gave, so `register_update` merges the
    // take into the given register once (R38), not into the blend.
    let pack = cmn();
    let speaker = &FLUENT_SPEAKERS[2];
    let given = after_first(&["1"], speaker, Carry::Update, &pack);
    let reading = ["4", "1", "2"];
    let a = analyze(
        &phrase(&reading, speaker),
        RATE,
        Some(&given),
        &AnalyzeOptions::default(),
    )
    .unwrap();
    assert_eq!(a.register, given);
    let blended = tonalkit::grading_register(&a);
    assert_ne!(blended, given);
    assert_eq!(blended.n_syllables, given.n_syllables);
    let update = assess_reading(&a, &pack, &reading).register_update;
    assert_eq!(
        update,
        tonalkit_shape::merge_register(&given, &a.voiced_st, 3),
        "register_update merges into the given register"
    );
}

/// The table for ruling R137: how a fluent second take grades after each kind of first take,
/// every reading and every speaker, with the substitution sweep's counts.
/// `cargo test --release -p tonalkit --test first_take -- --ignored --nocapture`
#[test]
#[ignore = "about a minute in release; prints the R137 table"]
fn first_take_sweep() {
    let pack = cmn_tuned(); // TONALKIT_SEGMENTATION=FILE reads the table under tuned settings (R154)
    let mut table = String::new();
    let firsts: [(&str, Option<&[&str]>); 7] = [
        ("cold start", None),
        ("after tone 1", Some(&["1"])),
        ("after tone 2", Some(&["2"])),
        ("after tone 3", Some(&["3"])),
        ("after tone 4", Some(&["4"])),
        ("after 1-2-3-4", Some(&["1", "2", "3", "4"])),
        ("warm", None),
    ];
    for carry in [Carry::Update, Carry::Rolling] {
        for (label, first) in firsts {
            let (mut too_well, mut heard, mut total, mut p, mut n) = (0, 0, 0, 0.0f32, 0);
            for speaker in FLUENT_SPEAKERS.iter() {
                let register = match (label, first) {
                    ("warm", _) => Some(speaker.register()),
                    (_, Some(first)) => Some(after_first(first, speaker, carry, &pack)),
                    _ => None,
                };
                for reading in READINGS.iter() {
                    let a = segmented(
                        analyze(
                            &phrase(reading, speaker),
                            RATE,
                            register.as_ref(),
                            &AnalyzeOptions::default(),
                        )
                        .unwrap(),
                    );
                    if a.nuclei.len() != 3 {
                        continue;
                    }
                    for s in assess_reading(&a, &pack, reading).syllables {
                        p += s.p_correct;
                        n += 1;
                    }
                    for s in substitutions(&a, &pack, reading) {
                        total += 1;
                        too_well += usize::from(s.graded_too_well());
                        heard += usize::from(s.p_wrong() >= 0.6);
                    }
                }
            }
            table += &format!(
                "{carry:?} {label:14} mean p_correct {:.3}, graded too well {too_well}/{total}, \
                 heard wrong >= 0.6 {heard}\n",
                p / n as f32
            );
        }
    }
    eprintln!("{table}");
}
