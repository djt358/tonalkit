//! `tonalkit_py`: the tonalkit facade for Python, JSON in and JSON out.
//!
//! The functions mirror the Rust facade (`analyze`, `decode`, `lattice`, `assess`,
//! `roll_register`, `roll_register_lite`, and `rolling_params` for a pack's own), plus the
//! neural model's `nn_inputs` and `nn_forward` (R141, not yet part of the facade) and pass
//! everything else as JSON text in the facade's own serde format (spec §5), so a Python caller
//! gets exactly the numbers the CLI and the Swift package give: it is the same compiled code.
//! There are no Python-side mirror types to drift out of step.
//!
//! - Audio goes in as 16 kHz mono floats in -1..1: a list or tuple of floats, or a
//!   one-dimensional `float32`/`float64` buffer such as a numpy array.
//! - The language pack goes in as its TOML text and, optionally, its calibration JSON.
//! - Failures (an `AssessError`, a pack the library rejects, JSON that does not parse) raise
//!   `ValueError` with the error's message; a container that is not audio raises `TypeError`.
//!   The facade reports bad input as errors, not panics (silence, NaN samples and inconsistent
//!   analyses included); a panic it did make would reach Python as an exception, never abort the
//!   interpreter.
//! - The GIL is released while Rust computes, so Python threads can run alongside.

// No unsafe code of our own. (`forbid` is not possible: PyO3's macros expand to unsafe.)
#![deny(unsafe_code)]

use std::ffi::CStr;

use pyo3::buffer::{ElementType, PyUntypedBuffer};
use pyo3::exceptions::{PyOverflowError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyByteArray, PyBytes};
use serde_json::{json, Value};
use tonalkit::{
    Analysis, AnalyzeOptions, AssessRequest, Candidate, F0Choice, F0Track, GradingTarget,
    LanguagePack, Register, RollingParams, RollingRegister, TbuSpan, UtteranceAssessment,
    SAMPLE_RATE,
};
use tonalkit_nn::features::{syllable_inputs_with, FeatureSet};
use tonalkit_nn::{ToneInput, ToneNet};

/// Parses `$text` as a `$ty`; on failure the error names the Python argument (`$arg`).
///
/// A macro rather than a generic function so that this crate needs no `serde` dependency of its
/// own: the facade's types are `Deserialize`, and `serde_json` does the rest.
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

/// The library's failure text, as `ValueError` carries it.
fn failure(e: impl std::fmt::Display) -> String {
    e.to_string()
}

fn value_error(message: String) -> PyErr {
    PyValueError::new_err(message)
}

fn load_pack(pack_toml: &str, calib_json: Option<&str>) -> Result<LanguagePack, String> {
    LanguagePack::from_toml(pack_toml, calib_json).map_err(failure)
}

/// Whether a buffer `format` string has no byte-order character, or the native one that the
/// buffer protocol spells `@` or `=`. Byte order is decided here and not left to `PyBuffer`,
/// whose own check takes `>f` for native on little-endian hosts (pyo3 0.29): a big-endian numpy
/// array would then be read as garbage without a word.
fn is_native_order(format: &CStr) -> bool {
    matches!(format.to_bytes(), [_] | [b'@' | b'=', _])
}

/// The samples of `pcm` as `f32`, or the reason it is not audio.
///
/// A buffer (numpy array, `array.array`, `memoryview`) must be one-dimensional and hold native
/// `float32` or `float64`; anything else that is a sequence of numbers (a list, a tuple) is read
/// element by element. Integer buffers are refused rather than guessed at: the samples are floats
/// in -1..1, and int16 counts would be silently mis-scaled.
fn extract_pcm(pcm: &Bound<'_, PyAny>) -> PyResult<Vec<f32>> {
    const EXPECTED: &str = "pcm must be a one-dimensional float32 or float64 buffer (a numpy \
                            array, say) or a sequence of floats";
    let py = pcm.py();

    if let Ok(buffer) = PyUntypedBuffer::get(pcm) {
        if buffer.dimensions() != 1 {
            return Err(PyValueError::new_err(format!(
                "pcm must be one-dimensional (mono), got {} dimensions",
                buffer.dimensions()
            )));
        }
        let format = buffer.format().to_string_lossy().into_owned();
        if !is_native_order(buffer.format()) {
            return Err(PyTypeError::new_err(format!(
                "{EXPECTED}; this buffer (format {format:?}) is not in native byte order, so \
                 convert it first (numpy: `samples.astype(numpy.float32)`)"
            )));
        }
        let unusable = |why: PyErr| PyTypeError::new_err(format!("{EXPECTED} ({why})"));
        return match ElementType::from_format(buffer.format()) {
            ElementType::Float { bytes: 4 } => buffer
                .into_typed::<f32>()
                .and_then(|samples| samples.to_vec(py))
                .map_err(unusable),
            ElementType::Float { bytes: 8 } => buffer
                .into_typed::<f64>()
                .and_then(|samples| samples.to_vec(py))
                // Narrowing to the f32 the pipeline works in is the point of this arm.
                .map(|samples| samples.into_iter().map(|x| x as f32).collect())
                .map_err(unusable),
            _ => Err(PyTypeError::new_err(format!(
                "{EXPECTED}, not a buffer of format {format:?}"
            ))),
        };
    }

    pcm.extract::<Vec<f32>>()
        .map_err(|e| PyTypeError::new_err(format!("{EXPECTED} ({e})")))
}

/// The `sample_rate` argument as an `i64`.
///
/// An integer too large for `i64` is as unsupported as any other wrong rate, so it is a
/// `ValueError` naming the valid range, not the `OverflowError` PyO3's own conversion would raise.
/// A value that is not an integer at all (a string, a float) stays a `TypeError`.
fn extract_sample_rate(rate: &Bound<'_, PyAny>) -> PyResult<i64> {
    rate.extract::<i64>().map_err(|e| {
        let py = rate.py();
        if e.is_instance_of::<PyOverflowError>(py) {
            let shown = rate.str().map_or_else(
                |_| "(unprintable)".to_owned(),
                |s| s.to_string_lossy().into_owned(),
            );
            PyValueError::new_err(format!(
                "unsupported sample rate {shown} Hz (expected {SAMPLE_RATE} Hz; \
                 sample_rate must be an integer from 0 to {})",
                u32::MAX
            ))
        } else if e.is_instance_of::<PyTypeError>(py) {
            PyTypeError::new_err(format!("sample_rate must be an integer ({e})"))
        } else {
            e
        }
    })
}

fn analyze_json(
    pcm: &[f32],
    sample_rate: i64,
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
    // The library itself only knows u32 rates; anything outside that range is wrong the same way.
    let sample_rate = u32::try_from(sample_rate).map_err(|_| {
        format!("unsupported sample rate {sample_rate} Hz (expected {SAMPLE_RATE} Hz)")
    })?;
    let analysis =
        tonalkit::analyze(pcm, sample_rate, register.as_ref(), &options).map_err(failure)?;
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

fn roll_register_json(
    previous_json: Option<&str>,
    analysis_json: &str,
    assessment_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    params_json: Option<&str>,
) -> Result<String, String> {
    let previous = previous_json
        .map(|text| parse!(RollingRegister, "previous_json", text))
        .transpose()?;
    let analysis = parse!(Analysis, "analysis_json", analysis_json)?;
    let assessment = parse!(UtteranceAssessment, "assessment_json", assessment_json)?;
    let params = params_or_the_packs(pack_toml, calib_json, params_json)?;
    let rolled = tonalkit::roll_register(previous.as_ref(), &analysis, &assessment, &params)
        .map_err(failure)?;
    emit!(rolled)
}

fn roll_register_lite_json(
    previous_json: Option<&str>,
    analysis_json: &str,
    assessment_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    params_json: Option<&str>,
) -> Result<String, String> {
    let previous = previous_json
        .map(|text| parse!(Register, "previous_json", text))
        .transpose()?;
    let analysis = parse!(Analysis, "analysis_json", analysis_json)?;
    let assessment = parse!(UtteranceAssessment, "assessment_json", assessment_json)?;
    let params = params_or_the_packs(pack_toml, calib_json, params_json)?;
    let rolled = tonalkit::roll_register_lite(previous.as_ref(), &analysis, &assessment, &params)
        .map_err(failure)?;
    emit!(rolled)
}

/// `params_json` as `RollingParams`, or without it the pack calibration's `rolling_register` (the
/// pack is read only then).
fn nn_inputs_json(
    analysis_json: &str,
    spans_json: &str,
    features: Option<&str>,
) -> Result<String, String> {
    let set = match features {
        None => FeatureSet::V1,
        Some(id) => FeatureSet::from_id(id).ok_or_else(|| format!("unknown feature set {id:?}"))?,
    };
    let analysis = parse!(Analysis, "analysis_json", analysis_json)?;
    let spans = parse!(Vec<TbuSpan>, "spans_json", spans_json)?;
    let register = tonalkit::grading_register(&analysis);
    let inputs: Vec<Value> = syllable_inputs_with(&analysis, &register, &spans, set)
        .into_iter()
        .map(|x| match x {
            Some(x) => json!({"features": x.features, "target": x.target, "scalars": x.scalars}),
            None => Value::Null,
        })
        .collect();
    emit!(inputs)
}

fn resegment_json(
    analysis_json: &str,
    dip_db: f32,
    min_nucleus_gap: u32,
) -> Result<String, String> {
    let analysis = parse!(Analysis, "analysis_json", analysis_json)?;
    let out = tonalkit::resegment(&analysis, dip_db, min_nucleus_gap).map_err(|e| e.to_string())?;
    emit!(out)
}

/// One `{"features", "target", "scalars"}` object, as `nn_inputs` writes it.
fn tone_input(i: usize, v: &Value) -> Result<ToneInput, String> {
    let bad =
        |what: &str| format!("invalid inputs_json: input {i}: `{what}` must be a list of numbers");
    let floats = |key: &str| -> Result<Vec<f32>, String> {
        v.get(key)
            .and_then(Value::as_array)
            .ok_or_else(|| bad(key))?
            .iter()
            .map(|n| n.as_f64().map(|n| n as f32).ok_or_else(|| bad(key)))
            .collect()
    };
    let target = v
        .get("target")
        .and_then(Value::as_array)
        .ok_or_else(|| {
            format!("invalid inputs_json: input {i}: `target` must be a list of booleans")
        })?
        .iter()
        .map(|b| {
            b.as_bool().ok_or_else(|| {
                format!("invalid inputs_json: input {i}: `target` must be a list of booleans")
            })
        })
        .collect::<Result<_, _>>()?;
    Ok(ToneInput {
        features: floats("features")?,
        target,
        scalars: floats("scalars")?,
    })
}

fn nn_forward_json(weights: &[u8], inputs_json: &str) -> Result<String, String> {
    let inputs = parse!(Vec<Value>, "inputs_json", inputs_json)?;
    let net = ToneNet::from_safetensors(weights).map_err(failure)?;
    let out = inputs
        .iter()
        .enumerate()
        .map(|(i, v)| {
            let y = net
                .forward(&tone_input(i, v)?)
                .map_err(|e| format!("input {i}: {e}"))?;
            Ok(json!({"posterior": y.posterior, "pitch_targets": y.pitch_targets}))
        })
        .collect::<Result<Vec<Value>, String>>()?;
    emit!(out)
}

fn extract_bytes(weights: &Bound<'_, PyAny>) -> PyResult<Vec<u8>> {
    if let Ok(b) = weights.cast::<PyBytes>() {
        return Ok(b.as_bytes().to_vec());
    }
    if let Ok(b) = weights.cast::<PyByteArray>() {
        return Ok(b.to_vec());
    }
    Err(PyTypeError::new_err("weights must be bytes or a bytearray"))
}

fn params_or_the_packs(
    pack_toml: &str,
    calib_json: Option<&str>,
    params_json: Option<&str>,
) -> Result<RollingParams, String> {
    match params_json {
        Some(text) => parse!(RollingParams, "params_json", text),
        None => Ok(load_pack(pack_toml, calib_json)?
            .calibration()
            .rolling_register
            .clone()),
    }
}

/// Analyses one utterance, once, for any number of `decode`, `lattice` and `assess` calls.
///
/// `pcm` is 16 kHz mono audio as floats in -1..1: a list or tuple of floats, or a
/// one-dimensional float32 or float64 buffer (a numpy array). `sample_rate` must be 16000; the
/// caller resamples. `register_json` is the speaker's stored register (a `Register` object,
/// `{"floor_st": .., "median_st": .., "ceil_st": .., "n_syllables": ..}`); without it the
/// utterance's own cold-start register is used. `f0_json` is an `F0Track` computed elsewhere
/// (`{"frames": [{"hz": 123.4 or null, "voiced_p": 0.9}, ..], "provider": ".."}`, one frame per
/// 10 ms), used instead of the built-in pYIN tracker.
///
/// Returns the `Analysis` as JSON.
///
/// Raises `ValueError` for empty audio, audio longer than 30 seconds (`audio is 31 s long; at most
/// 30 s can be assessed`, ruling R52), a sample rate other than 16000 (including one too large
/// for a 64-bit integer) or JSON that does not parse, and `TypeError` if `pcm` is not a sequence
/// or buffer of floats or `sample_rate` is not an integer.
#[pyfunction]
#[pyo3(signature = (pcm, sample_rate, register_json=None, f0_json=None))]
fn analyze(
    py: Python<'_>,
    pcm: &Bound<'_, PyAny>,
    sample_rate: &Bound<'_, PyAny>,
    register_json: Option<&str>,
    f0_json: Option<&str>,
) -> PyResult<String> {
    let pcm = extract_pcm(pcm)?;
    let sample_rate = extract_sample_rate(sample_rate)?;
    py.detach(|| analyze_json(&pcm, sample_rate, register_json, f0_json))
        .map_err(value_error)
}

/// Scores candidate readings of any syllable count against an analysis, best first (closed set).
///
/// `analysis_json` is what `analyze` returned. `pack_toml` is the language pack's TOML and
/// `calib_json` its calibration JSON, or `None` for the pack's own seeds. `grading_json` is a
/// `GradingTarget` (`{"accent": "cmn-standard", "style": null, "style_weight": 0.0}`) and
/// `candidates_json` a JSON list of `Candidate` objects.
///
/// Returns the `DecodeResult` as JSON. Raises `ValueError` for anything the library rejects
/// (an unknown tone or accent, duplicate candidate ids, a bad pack) or JSON that does not parse.
#[pyfunction]
#[pyo3(signature = (analysis_json, pack_toml, calib_json, grading_json, candidates_json))]
fn decode(
    py: Python<'_>,
    analysis_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    grading_json: &str,
    candidates_json: &str,
) -> PyResult<String> {
    py.detach(|| {
        decode_json(
            analysis_json,
            pack_toml,
            calib_json,
            grading_json,
            candidates_json,
        )
    })
    .map_err(value_error)
}

/// The open-set tone lattice: per-syllable likelihoods over the pack's tone inventory, with no
/// candidates at all.
///
/// Arguments as for `decode`, without the candidates. Returns the `ToneLattice` as JSON (schema
/// `"tonalkit.lattice.v1"`). Raises `ValueError` as `decode` does.
#[pyfunction]
#[pyo3(signature = (analysis_json, pack_toml, calib_json, grading_json))]
fn lattice(
    py: Python<'_>,
    analysis_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    grading_json: &str,
) -> PyResult<String> {
    py.detach(|| lattice_json(analysis_json, pack_toml, calib_json, grading_json))
        .map_err(value_error)
}

/// Grades an intended reading against an analysis.
///
/// `request_json` is an `AssessRequest`: `grading` and `intended` are required; `distractors`,
/// `external` and `compare_accents` default to empty. The other arguments are as for `decode`.
///
/// Returns the `UtteranceAssessment` as JSON (schema `"tonalkit.assessment.v1"`). Raises
/// `ValueError` for anything the library rejects (an unknown tone or accent, duplicate candidate
/// ids, evidence of the wrong length, a bad pack) or JSON that does not parse.
#[pyfunction]
#[pyo3(signature = (analysis_json, pack_toml, calib_json, request_json))]
fn assess(
    py: Python<'_>,
    analysis_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    request_json: &str,
) -> PyResult<String> {
    py.detach(|| assess_json(analysis_json, pack_toml, calib_json, request_json))
        .map_err(value_error)
}

/// The register to keep after grading an utterance, following the speaker as their register
/// drifts (ruling R111): `previous_json` (a `RollingRegister`, or `None` for a speaker with nothing
/// rolled in yet) with the utterance's voiced speech rolled in, older evidence decaying.
///
/// `analysis_json` is what `analyze` returned and `assessment_json` what `assess` returned for it;
/// an utterance with no measured syllable changes nothing. `params_json` is a `RollingParams`
/// (`{"half_life_s": 30.0, "max_share": 0.03}`; both `null` is plain pooling); without it the
/// pack calibration's `rolling_register` applies, so `pack_toml` and `calib_json` are read only
/// then. Pass the result's `register` to the next `analyze` as `register_json`.
///
/// Returns the `RollingRegister` as JSON. Raises `ValueError` for unusable parameters, a bad pack
/// or JSON that does not parse.
#[pyfunction]
#[pyo3(signature = (previous_json, analysis_json, assessment_json, pack_toml, calib_json, params_json=None))]
fn roll_register(
    py: Python<'_>,
    previous_json: Option<&str>,
    analysis_json: &str,
    assessment_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    params_json: Option<&str>,
) -> PyResult<String> {
    py.detach(|| {
        roll_register_json(
            previous_json,
            analysis_json,
            assessment_json,
            pack_toml,
            calib_json,
            params_json,
        )
    })
    .map_err(value_error)
}

/// The four-number form of `roll_register` (ruling R120), for a caller that keeps only the
/// register between utterances: `previous_json` is a `Register` (what `analyze` takes as
/// `register_json`), or `None` for a speaker with nothing rolled in yet. The same half-life and
/// per-utterance cap as `roll_register`, but each utterance moves floor, median and ceiling part of
/// the way to its own percentiles instead of adding its frames to a pool; without decay or cap it
/// is `register_update`. Arguments as for `roll_register`.
///
/// Returns the `Register` as JSON. Raises `ValueError` for unusable parameters, a bad pack or JSON
/// that does not parse.
#[pyfunction]
#[pyo3(signature = (previous_json, analysis_json, assessment_json, pack_toml, calib_json, params_json=None))]
fn roll_register_lite(
    py: Python<'_>,
    previous_json: Option<&str>,
    analysis_json: &str,
    assessment_json: &str,
    pack_toml: &str,
    calib_json: Option<&str>,
    params_json: Option<&str>,
) -> PyResult<String> {
    py.detach(|| {
        roll_register_lite_json(
            previous_json,
            analysis_json,
            assessment_json,
            pack_toml,
            calib_json,
            params_json,
        )
    })
    .map_err(value_error)
}

/// The pack's parameters for `roll_register`: its calibration's `rolling_register` (ruling R111),
/// or tonalkit's default when the calibration has none (or is `None`). Returns the `RollingParams`
/// as JSON. Raises `ValueError` for a bad pack.
#[pyfunction]
#[pyo3(signature = (pack_toml, calib_json))]
fn rolling_params(pack_toml: &str, calib_json: Option<&str>) -> PyResult<String> {
    load_pack(pack_toml, calib_json)
        .and_then(|pack| emit!(pack.calibration().rolling_register))
        .map_err(value_error)
}

/// Lexical-tone assessment: the tonalkit Rust library for Python, JSON in and JSON out.
/// The neural tone model's input for each syllable span, in feature set `features` (an id such as
/// `tone-features-v2-context2-spectral`, R150; `tone-features-v1` when `None`, R141).
///
/// `analysis_json` is what `analyze` returned; `spans_json` a JSON list of `TbuSpan` objects
/// (`{"start_frame": 10, "end_frame": 30}`), such as a decoded candidate's syllable spans. The
/// features are read in the register the utterance is graded with (`grading_register`). Returns a
/// JSON list with one entry per span: `null` for an empty span, else
/// `{"features": [...], "target": [...], "scalars": [...]}` (channels × frames, channel-major).
/// Raises `ValueError` for JSON that does not parse or an unknown feature set.
#[pyfunction]
#[pyo3(signature = (analysis_json, spans_json, features=None))]
fn nn_inputs(
    py: Python<'_>,
    analysis_json: &str,
    spans_json: &str,
    features: Option<&str>,
) -> PyResult<String> {
    py.detach(|| nn_inputs_json(analysis_json, spans_json, features))
        .map_err(value_error)
}

/// The analysis with its nuclei and candidate boundaries found again under other nucleus settings
/// (ruling R154): `dip_db` (0 to 40 dB) and `min_nucleus_gap` (1 to 100 frames), as the segmenter's
/// `SegmentParams`; the speech margin stays the default. Tracks, speech region and issues are kept;
/// a cold-start register is drawn again for the new nucleus count. The defaults (2.0, 6) give the
/// analysis back unchanged. For tuning the segmentation over cached analyses.
///
/// Raises `ValueError` for settings out of range or JSON that does not parse.
#[pyfunction]
#[pyo3(signature = (analysis_json, dip_db, min_nucleus_gap))]
fn resegment(
    py: Python<'_>,
    analysis_json: &str,
    dip_db: f32,
    min_nucleus_gap: u32,
) -> PyResult<String> {
    py.detach(|| resegment_json(analysis_json, dip_db, min_nucleus_gap))
        .map_err(value_error)
}

/// Runs a `tone-cnn-v1` weights file (safetensors bytes) on each input, in order.
///
/// `inputs_json` is a JSON list of the objects `nn_inputs` returns. Returns a JSON list of
/// `{"posterior": [...], "pitch_targets": [...]}`, the posterior in the order of the weights'
/// `tonalkit.tones`. Raises `ValueError` for weights the loader refuses, an input that does not
/// fit the model (naming its index) or JSON that does not parse, and `TypeError` if `weights` is
/// neither bytes nor a bytearray.
#[pyfunction]
#[pyo3(signature = (weights, inputs_json))]
fn nn_forward(py: Python<'_>, weights: &Bound<'_, PyAny>, inputs_json: &str) -> PyResult<String> {
    let weights = extract_bytes(weights)?;
    py.detach(|| nn_forward_json(&weights, inputs_json))
        .map_err(value_error)
}

#[pymodule]
fn tonalkit_py(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(analyze, m)?)?;
    m.add_function(wrap_pyfunction!(decode, m)?)?;
    m.add_function(wrap_pyfunction!(lattice, m)?)?;
    m.add_function(wrap_pyfunction!(assess, m)?)?;
    m.add_function(wrap_pyfunction!(roll_register, m)?)?;
    m.add_function(wrap_pyfunction!(roll_register_lite, m)?)?;
    m.add_function(wrap_pyfunction!(rolling_params, m)?)?;
    m.add_function(wrap_pyfunction!(nn_inputs, m)?)?;
    m.add_function(wrap_pyfunction!(nn_forward, m)?)?;
    m.add_function(wrap_pyfunction!(resegment, m)?)?;
    Ok(())
}
