//! UniFFI surface of tonalkit: the same compiled library the Rust tests exercise, callable from
//! Swift (spec §4.3). It is a thin layer over the [`tonalkit`] facade:
//!
//! - [`Pack`] (a Swift class): `Pack.fromToml(packToml:calibJson:)`, then `lect()`,
//!   `baseAccent()` and `inventory()`;
//! - [`analyze`], [`decode`], [`lattice`], [`assess`] and [`roll_register`] (Swift free
//!   functions) with the facade's own types, which carry UniFFI derives under the `ffi` feature:
//!   there are no mirror types.
//!   `AssessRequest` and the ids are the facade's; in Swift the four id types (`Lect`, `AccentId`,
//!   `ToneId`, `CandidateId`) are plain `String`s.
//!
//! Every function returns `Result<_, AssessError>`, which Swift sees as a thrown `AssessError`; a
//! pack the library rejects is `AssessError.Pack(message:)`, a request that cannot be graded
//! (no candidates, a candidate with no targets) `AssessError.InvalidRequest(message:)`, and audio
//! over 30 s `AssessError.TooLong(seconds:max:)`. Bad input comes back as such an error, not a
//! panic (and UniFFI turns any panic into a thrown internal error, never a crash). An external f0
//! track is sanitised inside `analyze` (ruling R43): Swift may pass any floats, and a register
//! that is not usable is replaced by a cold start, flagged `InvalidRegister`.
//!
//! The crate builds as `staticlib` (the iOS XCFramework), `cdylib` (the host build that the
//! bindings generator reads) and `lib` (Rust tests). Build steps are in `scripts/`.
//!
//! The functions take their arguments by value because that is what crosses the FFI boundary:
//! Swift hands over owned copies, and UniFFI lifts them into owned Rust values.

#![forbid(unsafe_code)]

use std::sync::Arc;

use tonalkit::{
    AccentId, Analysis, AnalyzeOptions, AssessError, AssessRequest, Candidate, DecodeResult,
    F0Choice, F0Track, GradingTarget, LanguagePack, Lect, Register, RollingParams, RollingRegister,
    ToneId, ToneLattice, UtteranceAssessment,
};

uniffi::setup_scaffolding!();

/// A validated language pack plus its calibration (a Swift class; immutable, so it is safe to
/// share across threads and to keep for the life of the app).
#[derive(uniffi::Object)]
pub struct Pack {
    inner: LanguagePack,
}

#[uniffi::export]
impl Pack {
    /// Loads a pack from its TOML text and, optionally, its calibration JSON (the pack's own
    /// seeds when `nil`).
    ///
    /// Swift: `try Pack.fromToml(packToml: toml, calibJson: json)`.
    ///
    /// # Errors
    ///
    /// [`AssessError::Pack`] with the loader's message if either text is malformed or breaks a
    /// pack rule.
    #[uniffi::constructor(default(calib_json = None))]
    pub fn from_toml(
        pack_toml: String,
        calib_json: Option<String>,
    ) -> Result<Arc<Self>, AssessError> {
        LanguagePack::from_toml(&pack_toml, calib_json.as_deref())
            .map(|inner| Arc::new(Self { inner }))
            .map_err(|e| AssessError::Pack {
                message: e.to_string(),
            })
    }

    /// The language variety, ISO 639-3 (`"cmn"`).
    pub fn lect(&self) -> Lect {
        self.inner.lect().clone()
    }

    /// The accent to grade against when the caller has no preference (`"cmn-standard"`).
    pub fn base_accent(&self) -> AccentId {
        self.inner.base_accent().clone()
    }

    /// The tone ids of the pack, in pack order (`["1", "2", "3", "4", "5"]` for cmn).
    pub fn inventory(&self) -> Vec<ToneId> {
        self.inner.inventory().to_vec()
    }

    /// How a rolling register forgets for this pack: its calibration's `rolling_register` (ruling
    /// R111), what [`roll_register`] uses when given no parameters.
    pub fn rolling_params(&self) -> RollingParams {
        self.inner.calibration().rolling_register.clone()
    }
}

/// Analyses one utterance of 16 kHz mono `pcm` (floats in -1..1), once, for any number of
/// `decode`, `lattice` and `assess` calls.
///
/// `register` is the speaker's stored pitch register (`nil` for a cold start).
/// `external_f0` replaces the built-in pYIN tracker with a pitch track computed elsewhere, one
/// frame per 10 ms; it is sanitised first, so any floats are safe (ruling R43).
///
/// # Errors
///
/// [`AssessError::EmptyAudio`] for no samples, [`AssessError::UnsupportedSampleRate`] unless
/// `sample_rate` is 16 000 (the caller resamples), and [`AssessError::TooLong`] for more than
/// 30 s of audio.
#[uniffi::export(default(register = None, external_f0 = None))]
pub fn analyze(
    pcm: Vec<f32>,
    sample_rate: u32,
    register: Option<Register>,
    external_f0: Option<F0Track>,
) -> Result<Analysis, AssessError> {
    let options = AnalyzeOptions {
        f0: external_f0.map_or(F0Choice::Pyin, F0Choice::External),
    };
    tonalkit::analyze(&pcm, sample_rate, register.as_ref(), &options)
}

/// Scores candidate readings (of any syllable count) against an analysed utterance, best first.
///
/// # Errors
///
/// [`AssessError::InvalidRequest`] (an empty candidate set, a candidate with no targets),
/// [`AssessError::UnknownTone`], [`AssessError::DuplicateCandidate`] or [`AssessError::Pack`]
/// (an unknown accent).
#[uniffi::export]
pub fn decode(
    analysis: Analysis,
    pack: Arc<Pack>,
    grading: GradingTarget,
    candidates: Vec<Candidate>,
) -> Result<DecodeResult, AssessError> {
    tonalkit::decode(&analysis, &pack.inner, &grading, &candidates)
}

/// The open-set tone lattice: per-syllable likelihoods over the pack's inventory, with no
/// candidates at all.
///
/// # Errors
///
/// [`AssessError::Pack`] if the pack rejects `grading` (an unknown accent).
#[uniffi::export]
pub fn lattice(
    analysis: Analysis,
    pack: Arc<Pack>,
    grading: GradingTarget,
) -> Result<ToneLattice, AssessError> {
    tonalkit::lattice(&analysis, &pack.inner, &grading)
}

/// Grades the intended reading in `request` against an analysed utterance.
///
/// # Errors
///
/// [`AssessError::DuplicateCandidate`], [`AssessError::EvidenceLengthMismatch`],
/// [`AssessError::InvalidRequest`], [`AssessError::UnknownTone`] or [`AssessError::Pack`].
#[uniffi::export]
pub fn assess(
    analysis: Analysis,
    pack: Arc<Pack>,
    request: AssessRequest,
) -> Result<UtteranceAssessment, AssessError> {
    tonalkit::assess(&analysis, &pack.inner, &request)
}

/// The register to keep after grading an utterance, following the speaker as their register
/// drifts (ruling R111): `previous` (`nil` for a speaker with nothing rolled in yet) with the
/// utterance's voiced speech rolled in, older evidence decaying. Pass `register` of the result to
/// the next `analyze`, and keep the whole value for the next call; persist it only if
/// `register.nSyllables > 0`.
///
/// Seed it with the register drill (roll each drill utterance in, starting from `nil`) or with
/// the first graded utterances. `assessment` must be `assess`'s result for `analysis`; an
/// utterance with no measured syllable changes nothing. `params` default to the pack's
/// ([`Pack::rolling_params`]); [`RollingParams::POOLED`] (both `nil`) is plain pooling.
///
/// # Errors
///
/// [`AssessError::InvalidRequest`] for unusable `params` (a half-life that is not a positive
/// number, a share outside 0 to 1, a share without a half-life).
#[uniffi::export(default(params = None))]
pub fn roll_register(
    previous: Option<RollingRegister>,
    analysis: Analysis,
    assessment: UtteranceAssessment,
    pack: Arc<Pack>,
    params: Option<RollingParams>,
) -> Result<RollingRegister, AssessError> {
    let params = params.unwrap_or_else(|| pack.rolling_params());
    tonalkit::roll_register(previous.as_ref(), &analysis, &assessment, &params)
}

/// [`roll_register`] for an app that keeps only the four numbers of a `Register` between
/// utterances, not a pitch histogram (ruling R120): the same half-life and per-utterance cap, but
/// each utterance moves floor, median and ceiling part of the way to its own percentiles. It is
/// narrower than the full register, and one far-off utterance moves all three numbers in
/// proportion to how far off it is. Pass the result to the next `analyze`; persist it only if
/// `nSyllables > 0`. With [`RollingParams::POOLED`] it equals `register_update`.
///
/// `previous` is `nil` for a speaker with nothing rolled in yet (or one that cannot be graded
/// against, which starts afresh); `params` default to the pack's ([`Pack::rolling_params`]).
///
/// # Errors
///
/// [`AssessError::InvalidRequest`] for unusable `params`.
#[uniffi::export(default(params = None))]
pub fn roll_register_lite(
    previous: Option<Register>,
    analysis: Analysis,
    assessment: UtteranceAssessment,
    pack: Arc<Pack>,
    params: Option<RollingParams>,
) -> Result<Register, AssessError> {
    let params = params.unwrap_or_else(|| pack.rolling_params());
    tonalkit::roll_register_lite(previous.as_ref(), &analysis, &assessment, &params)
}
