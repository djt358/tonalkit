//! The demo's seed packs beyond Mandarin: Cantonese (`yue`), Yoruba (`yor`) and English intonation
//! (`eng`). None is fitted; each is citation tone letters from the literature (ruling R129). What
//! is pinned here is that each loads with the engine's seed calibration, declares the inventory the
//! demo's cards use, and that a synthetic speaker producing a tone's own citation contour, with a
//! warm register, is heard as that tone by the open-set lattice. That is the least a pack must do
//! before a person tries it; it says nothing about real speech.

use tonalkit::{
    analyze, assess, lattice, AccentId, AnalyzeOptions, AssessRequest, Candidate, CandidateId,
    GradingTarget, LanguagePack, ToneId, ToneTarget,
};
use tonalkit_testkit::{
    synth, Speaker, SynthSpec, SynthSyllable, FEMALE, MALE_LOW, OCTAVE_SPANNING,
};

const YUE_TOML: &str = include_str!("../../../packs/yue/yue.toml");
const YOR_TOML: &str = include_str!("../../../packs/yor/yor.toml");
const ENG_TOML: &str = include_str!("../../../packs/eng/eng.toml");
const RATE: u32 = 16_000;
/// The speaker of every test but the citation sweep, which also tries a low and a high voice.
const SPEAKER: Speaker = OCTAVE_SPANNING;

struct Seed {
    toml: &'static str,
    lect: &'static str,
    accent: &'static str,
    /// Each tone id and the contour the synthetic speaker produces for it (its citation form).
    tones: &'static [(&'static str, &'static [f32])],
}

const YUE: Seed = Seed {
    toml: YUE_TOML,
    lect: "yue",
    accent: "yue-HK",
    tones: &[
        ("1", &[5.0, 5.0]),
        ("2", &[2.0, 5.0]),
        ("3", &[3.0, 3.0]),
        ("4", &[2.0, 1.0]),
        ("5", &[2.0, 3.0]),
        ("6", &[2.0, 2.0]),
    ],
};

const YOR: Seed = Seed {
    toml: YOR_TOML,
    lect: "yor",
    accent: "yor-standard",
    tones: &[("H", &[4.0, 4.0]), ("M", &[3.0, 3.0]), ("L", &[2.0, 2.0])],
};

const ENG: Seed = Seed {
    toml: ENG_TOML,
    lect: "eng",
    accent: "eng-general",
    tones: &[
        ("fall", &[5.0, 1.0]),
        ("rise", &[2.0, 5.0]),
        ("high", &[4.0, 4.0]),
        ("mid", &[3.0, 3.0]),
        ("low", &[1.0, 1.0]),
    ],
};

const SEEDS: [&Seed; 3] = [&YUE, &YOR, &ENG];

fn load(seed: &Seed) -> LanguagePack {
    LanguagePack::from_toml(seed.toml, None)
        .unwrap_or_else(|e| panic!("{} does not load: {e}", seed.lect))
}

/// A spaced clip of `contours`, one syllable each, from `speaker`.
fn clip(speaker: Speaker, contours: &[&[f32]]) -> Vec<f32> {
    let last = contours.len() - 1;
    synth(&SynthSpec {
        floor_hz: speaker.floor_hz,
        ceil_hz: speaker.ceil_hz,
        lead_ms: 300.0,
        tail_ms: 300.0,
        syllables: contours
            .iter()
            .enumerate()
            .map(|(i, c)| SynthSyllable {
                chao: c.to_vec(),
                dur_ms: 250.0,
                gap_after_ms: if i == last { 0.0 } else { 150.0 },
                unvoiced_onset_ms: 0.0,
                creak: None,
            })
            .collect(),
        snr_db: None,
        seed: 0,
    })
    .pcm
}

fn grading(seed: &Seed) -> GradingTarget {
    GradingTarget {
        accent: AccentId(seed.accent.into()),
        style: None,
        style_weight: 0.0,
    }
}

#[test]
fn each_seed_pack_loads_with_the_seed_calibration() {
    for seed in SEEDS {
        let pack = load(seed);
        assert_eq!(pack.lect().0, seed.lect);
        assert_eq!(pack.base_accent().0, seed.accent);
        assert!(pack.has_accent(&AccentId(seed.accent.into())));
        let calib = pack.calibration();
        assert_eq!(calib.temperature, 1.0, "{}", seed.lect);
        assert!(
            calib.unpitched.is_none() && calib.creaky_tail.is_none(),
            "{}",
            seed.lect
        );
    }
}

#[test]
fn each_seed_pack_declares_the_inventory_the_demo_uses() {
    for seed in SEEDS {
        let pack = load(seed);
        let ids: Vec<&str> = pack.inventory().iter().map(|t| t.0.as_str()).collect();
        let want: Vec<&str> = seed.tones.iter().map(|(id, _)| *id).collect();
        assert_eq!(ids, want, "{}", seed.lect);
    }
}

#[test]
fn each_seed_pack_rejects_a_calibration_for_other_tones() {
    // The Mandarin calibration names tones 1 to 5: no other pack may take it silently.
    let cmn_calib = include_str!("../../../packs/cmn/cmn.calib.json");
    for seed in [&YOR, &ENG, &YUE] {
        assert!(
            LanguagePack::from_toml(seed.toml, Some(cmn_calib)).is_err(),
            "{} took cmn.calib.json",
            seed.lect
        );
    }
}

/// The lattice's best tone for the middle syllable of a three-syllable clip: `tone` between two
/// syllables that span the speaker's range (the lowest and highest citation onsets of the pack),
/// analysed with `speaker`'s warm register.
fn heard_as(seed: &Seed, pack: &LanguagePack, speaker: Speaker, tone: &[f32]) -> String {
    let low: &[f32] = &[1.0, 1.0];
    let high: &[f32] = &[5.0, 5.0];
    let analysis = analyze(
        &clip(speaker, &[low, tone, high]),
        RATE,
        Some(&speaker.register()),
        &AnalyzeOptions::default(),
    )
    .unwrap();
    let l = lattice(&analysis, pack, &grading(seed)).unwrap();
    assert_eq!(l.tbus.len(), 3, "{}: syllables {}", seed.lect, l.tbus.len());
    let p = &l.tbus[1].posterior;
    let best = (0..p.len()).max_by(|&a, &b| p[a].total_cmp(&p[b])).unwrap();
    l.inventory[best].0.clone()
}

#[test]
fn a_synthetic_citation_contour_is_heard_as_its_own_tone() {
    let mut wrong = Vec::new();
    for seed in SEEDS {
        let pack = load(seed);
        for speaker in [MALE_LOW, OCTAVE_SPANNING, FEMALE] {
            for (id, contour) in seed.tones {
                let heard = heard_as(seed, &pack, speaker, contour);
                if heard != *id {
                    wrong.push(format!(
                        "{} ({}): tone {id} heard as {heard}",
                        seed.lect, speaker.name
                    ));
                }
            }
        }
    }
    assert!(wrong.is_empty(), "{wrong:#?}");
}

/// `p_correct` of each syllable when `intended` is graded on a clip of `produced` contours.
fn p_correct(seed: &Seed, produced: &[&[f32]], intended: &[&str]) -> Vec<f32> {
    let pack = load(seed);
    let analysis = analyze(
        &clip(SPEAKER, produced),
        RATE,
        Some(&SPEAKER.register()),
        &AnalyzeOptions::default(),
    )
    .unwrap();
    let request = AssessRequest {
        grading: grading(seed),
        intended: Candidate {
            id: CandidateId("intended".into()),
            targets: intended
                .iter()
                .map(|t| ToneTarget {
                    tone: ToneId((*t).into()),
                    lexical_variants: Vec::new(),
                    label: None,
                })
                .collect(),
        },
        distractors: Vec::new(),
        external: Vec::new(),
        compare_accents: Vec::new(),
    };
    assess(&analysis, &pack, &request)
        .unwrap()
        .syllables
        .iter()
        .map(|s| s.p_correct)
        .collect()
}

#[test]
fn english_a_question_rise_is_not_credited_as_a_statement_fall() {
    // "Yes?" against "Yes.": the one contrast the English cards rest on.
    let rise: &[f32] = &[2.0, 5.0];
    let fall: &[f32] = &[5.0, 1.0];
    let right = p_correct(&ENG, &[fall], &["fall"])[0];
    let wrong = p_correct(&ENG, &[rise], &["fall"])[0];
    assert!(
        wrong < right - 0.3,
        "rise graded as fall {wrong:.3}, fall as fall {right:.3}"
    );
    let right = p_correct(&ENG, &[rise], &["rise"])[0];
    let wrong = p_correct(&ENG, &[fall], &["rise"])[0];
    assert!(
        wrong < right - 0.3,
        "fall graded as rise {wrong:.3}, rise as rise {right:.3}"
    );
}

#[test]
fn cantonese_the_two_rising_tones_are_told_apart_by_how_high_they_end() {
    // 馬馬虎虎 maa5 maa5 fu2 fu2: the hard card rests on 5 (low rise) against 2 (high rise).
    let t5: &[f32] = &[2.0, 3.0];
    let t2: &[f32] = &[2.0, 5.0];
    let p = p_correct(&YUE, &[t5, t5, t2, t2], &["5", "5", "2", "2"]);
    let swapped = p_correct(&YUE, &[t2, t2, t5, t5], &["5", "5", "2", "2"]);
    for i in 0..4 {
        assert!(
            swapped[i] < p[i],
            "syllable {i}: swapped {:.3} vs right {:.3}",
            swapped[i],
            p[i]
        );
    }
}

#[test]
fn yoruba_a_high_after_a_low_is_credited_for_its_rise() {
    // àrún (L H): the H after an L is realised rising, and the pack expects it (h-after-l).
    let low: &[f32] = &[2.0, 2.0];
    let rising_high: &[f32] = &[2.0, 4.0];
    let p = p_correct(&YOR, &[low, rising_high], &["L", "H"]);
    let as_mid = p_correct(&YOR, &[low, rising_high], &["L", "M"]);
    assert!(as_mid[1] < p[1], "as M {:.3}, as H {:.3}", as_mid[1], p[1]);
}

#[test]
fn seed_packs_are_deterministic() {
    for seed in SEEDS {
        let pack = load(seed);
        let (id, contour) = seed.tones[0];
        assert_eq!(heard_as(seed, &pack, SPEAKER, contour), id);
        assert_eq!(
            heard_as(seed, &pack, SPEAKER, contour),
            heard_as(seed, &pack, SPEAKER, contour)
        );
    }
}
