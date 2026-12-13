//! Grade one recorded word: 一杯水 (yī bēi shuǐ), said aiming for tones 4 1 3.
//! The docs quickstart (site/docs) shows this file as is.
//!
//!   cargo run -p tonalkit --example grade_word

use tonalkit::{analyze, assess, AccentId, AssessRequest, Candidate, CandidateId};
use tonalkit::{GradingTarget, LanguagePack, ToneId, ToneTarget};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // 16 kHz mono f32 samples in -1..1, from anywhere: here, a WAV.
    let pcm: Vec<f32> = hound::WavReader::open("fixtures/spoken-413.wav")?
        .samples::<f32>()
        .collect::<Result<_, _>>()?;
    let pack = LanguagePack::from_toml(
        &std::fs::read_to_string("packs/cmn/cmn.toml")?,
        Some(&std::fs::read_to_string("packs/cmn/cmn.calib.json")?),
    )?;

    let tone = |t: &str| ToneTarget {
        tone: ToneId(t.into()),
        lexical_variants: vec![],
        label: None,
    };
    let request = AssessRequest {
        grading: GradingTarget {
            accent: AccentId("cmn-standard".into()),
            style: None,
            style_weight: 0.0,
        },
        intended: Candidate {
            id: CandidateId("yi bei shui".into()),
            targets: vec![tone("4"), tone("1"), tone("3")],
        },
        distractors: vec![],
        external: vec![],
        compare_accents: vec![],
    };

    // Analyse once; ask the analysis as many questions as you like.
    let analysis = analyze(&pcm, 16_000, None, &Default::default())?;
    let graded = assess(&analysis, &pack, &request)?;

    for s in &graded.syllables {
        println!(
            "tone {}: p_correct {:.2}, heard {:?}",
            s.expected.0,
            s.p_correct,
            s.heard.as_ref().map(|t| &t.0)
        );
    }
    Ok(())
}
