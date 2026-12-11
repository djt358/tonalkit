//! `tonalkit_wasm`: the tonalkit facade for JavaScript, JSON in and JSON out.
//!
//! The functions mirror the Python module (`crates/tonalkit-py`): `analyze`, `decode`, `lattice`,
//! `assess`, plus `explain` (ruling R128). Everything but the audio passes as JSON text in the
//! facade's own serde format (spec §5), so a browser gets exactly the numbers the CLI, Swift and
//! Python give: it is the same code, compiled for `wasm32-unknown-unknown`.
//!
//! - Audio goes in as a `Float32Array` of 16 kHz mono samples in -1..1.
//! - The language pack goes in as its TOML text and, optionally, its calibration JSON
//!   (`undefined` or `null` for the pack's own seeds).
//! - Failures (an `AssessError`, a pack the library rejects, JSON that does not parse) throw an
//!   `Error` whose message is the library's.
//!
//! Build with `scripts/build-wasm.sh OUT_DIR [--target web|nodejs]`.

#![forbid(unsafe_code)]

use tonalkit::{
    Analysis, AnalyzeOptions, AssessRequest, Candidate, F0Choice, F0Track, GradingTarget,
    LanguagePack, Register, SAMPLE_RATE,
};
use wasm_bindgen::prelude::*;

/// Parses `$text` as a `$ty`; on failure the error names the JavaScript argument (`$arg`).
macro_rules! parse {
    ($ty:ty, $arg:literal, $text:expr) => {
        serde_json::from_str::<$ty>($text).map_err(|e| format!("invalid {}: {e}", $arg))
    };
}

/// Serialises a result to compact JSON.
macro_rules! emit {
    ($value:expr) => {
        serde_json::to_string(&$value).map_err(|e| format!("cannot serialise the result: {e}"))
    };
}

/// The library's failure text.
fn failure(e: impl std::fmt::Display) -> String {
    e.to_string()
}

/// A failure as the `Error` JavaScript sees thrown.
fn thrown(message: String) -> JsError {
    JsError::new(&message)
}

fn load_pack(pack_toml: &str, calib_json: Option<&str>) -> Result<LanguagePack, String> {
    LanguagePack::from_toml(pack_toml, calib_json).map_err(failure)
}

/// A JavaScript number as the library's `u32` rate: a whole number from 0 to `u32::MAX`, or the
/// library's own message for an unsupported rate.
fn sample_rate(rate: f64) -> Result<u32, String> {
    if rate.fract() == 0.0 && (0.0..=f64::from(u32::MAX)).contains(&rate) {
        return Ok(rate as u32);
    }
    Err(format!(
        "unsupported sample rate {rate} Hz (expected {SAMPLE_RATE} Hz)"
    ))
}

fn analyze_json(
    pcm: &[f32],
    rate: f64,
    register_json: Option<&str>,
    f0_json: Option<&str>,
) -> Result<String, String> {
    let register = register_json
        .map(|text| parse!(Register, "register_json", text))
        .transpose()?;
    let options = AnalyzeOptions {
        f0: match f0_json {
            Some(text) => F0Choice::External(parse!(F0Track, "f0_json", text)?),
            None => F0Choice::Pyin,
        },
    };
    let rate = sample_rate(rate)?;
    let analysis = tonalkit::analyze(pcm, rate, register.as_ref(), &options).map_err(failure)?;
    emit!(analysis)
}

fn decode_json(
    analysis_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    grading_json: &str,
    candidates_json: &str,
) -> Result<String, String> {
    let analysis = parse!(Analysis, "analysis_json", analysis_json)?;
    let grading = parse!(GradingTarget, "grading_json", grading_json)?;
    let candidates = parse!(Vec<Candidate>, "candidates_json", candidates_json)?;
    let pack = load_pack(pack_toml, calib_json)?;
    let decoded = tonalkit::decode(&analysis, &pack, &grading, &candidates).map_err(failure)?;
    emit!(decoded)
}

fn lattice_json(
    analysis_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    grading_json: &str,
) -> Result<String, String> {
    let analysis = parse!(Analysis, "analysis_json", analysis_json)?;
    let grading = parse!(GradingTarget, "grading_json", grading_json)?;
    let pack = load_pack(pack_toml, calib_json)?;
    let lattice = tonalkit::lattice(&analysis, &pack, &grading).map_err(failure)?;
    emit!(lattice)
}

fn assess_json(
    analysis_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    request_json: &str,
) -> Result<String, String> {
    let analysis = parse!(Analysis, "analysis_json", analysis_json)?;
    let request = parse!(AssessRequest, "request_json", request_json)?;
    let pack = load_pack(pack_toml, calib_json)?;
    let assessment = tonalkit::assess(&analysis, &pack, &request).map_err(failure)?;
    emit!(assessment)
}

fn explain_json(
    analysis_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    request_json: &str,
) -> Result<String, String> {
    let analysis = parse!(Analysis, "analysis_json", analysis_json)?;
    let request = parse!(AssessRequest, "request_json", request_json)?;
    let pack = load_pack(pack_toml, calib_json)?;
    let explanation = tonalkit::explain(&analysis, &pack, &request).map_err(failure)?;
    emit!(explanation)
}

/// Analyses one utterance, once, for any number of `decode`, `lattice`, `assess` and `explain`
/// calls.
///
/// `pcm` is 16 kHz mono audio in -1..1; `sampleRate` must be 16000 (the caller resamples).
/// `registerJson` is the speaker's stored `Register`; without it the utterance's own cold-start
/// register is used. `f0Json` is an `F0Track` computed elsewhere, used instead of pYIN.
///
/// Returns the `Analysis` as JSON. Throws for empty audio, more than 30 s of audio, a sample
/// rate other than 16000, or JSON that does not parse.
#[wasm_bindgen]
pub fn analyze(
    pcm: &[f32],
    #[wasm_bindgen(js_name = sampleRate)] sample_rate: f64,
    #[wasm_bindgen(js_name = registerJson)] register_json: Option<String>,
    #[wasm_bindgen(js_name = f0Json)] f0_json: Option<String>,
) -> Result<String, JsError> {
    analyze_json(
        pcm,
        sample_rate,
        register_json.as_deref(),
        f0_json.as_deref(),
    )
    .map_err(thrown)
}

/// Scores candidate readings of any syllable count against an analysis, best first.
///
/// `gradingJson` is a `GradingTarget` and `candidatesJson` a JSON list of `Candidate` objects.
/// Returns the `DecodeResult` as JSON.
#[wasm_bindgen]
pub fn decode(
    #[wasm_bindgen(js_name = analysisJson)] analysis_json: &str,
    #[wasm_bindgen(js_name = packToml)] pack_toml: &str,
    #[wasm_bindgen(js_name = calibJson)] calib_json: Option<String>,
    #[wasm_bindgen(js_name = gradingJson)] grading_json: &str,
    #[wasm_bindgen(js_name = candidatesJson)] candidates_json: &str,
) -> Result<String, JsError> {
    decode_json(
        analysis_json,
        pack_toml,
        calib_json.as_deref(),
        grading_json,
        candidates_json,
    )
    .map_err(thrown)
}

/// The open-set tone lattice: per-syllable likelihoods over the pack's tones, with no candidates.
/// Returns the `ToneLattice` as JSON (schema `"tonalkit.lattice.v1"`).
#[wasm_bindgen]
pub fn lattice(
    #[wasm_bindgen(js_name = analysisJson)] analysis_json: &str,
    #[wasm_bindgen(js_name = packToml)] pack_toml: &str,
    #[wasm_bindgen(js_name = calibJson)] calib_json: Option<String>,
    #[wasm_bindgen(js_name = gradingJson)] grading_json: &str,
) -> Result<String, JsError> {
    lattice_json(
        analysis_json,
        pack_toml,
        calib_json.as_deref(),
        grading_json,
    )
    .map_err(thrown)
}

/// Grades an intended reading. `requestJson` is an `AssessRequest` (`grading` and `intended`
/// required). Returns the `UtteranceAssessment` as JSON (schema `"tonalkit.assessment.v1"`).
#[wasm_bindgen]
pub fn assess(
    #[wasm_bindgen(js_name = analysisJson)] analysis_json: &str,
    #[wasm_bindgen(js_name = packToml)] pack_toml: &str,
    #[wasm_bindgen(js_name = calibJson)] calib_json: Option<String>,
    #[wasm_bindgen(js_name = requestJson)] request_json: &str,
) -> Result<String, JsError> {
    assess_json(
        analysis_json,
        pack_toml,
        calib_json.as_deref(),
        request_json,
    )
    .map_err(thrown)
}

/// Everything a readout draws for the request `assess` would grade: the pitch track, and per
/// syllable its span, measured and target contours and grade. Arguments as for `assess`. Returns
/// the `Explanation` as JSON (schema `"tonalkit.explain.v1"`); throws exactly what `assess`
/// throws.
#[wasm_bindgen]
pub fn explain(
    #[wasm_bindgen(js_name = analysisJson)] analysis_json: &str,
    #[wasm_bindgen(js_name = packToml)] pack_toml: &str,
    #[wasm_bindgen(js_name = calibJson)] calib_json: Option<String>,
    #[wasm_bindgen(js_name = requestJson)] request_json: &str,
) -> Result<String, JsError> {
    explain_json(
        analysis_json,
        pack_toml,
        calib_json.as_deref(),
        request_json,
    )
    .map_err(thrown)
}
