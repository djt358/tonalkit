//! `tonalkit`: the one entry point for grading lexical tone (spec §4.1).
//!
//! Analyse the audio once, then ask as many questions of the [`Analysis`] as you like:
//!
//! - [`analyze`] turns 16 kHz mono PCM into an [`Analysis`]: f0, energy, syllable nuclei,
//!   candidate boundaries, the speaker's register and any signal-quality issues.
//! - [`decode`] scores candidate readings of any syllable count against it (closed set).
//! - [`lattice`] gives per-syllable tone likelihoods with no candidates at all (open set).
//! - [`assess`] grades an intended reading: `decode` of the intended candidate and its
//!   distractors, fused with any external evidence, plus accent fit and the updated register.
//! - [`roll_register`] carries a speaker's register from utterance to utterance, following them
//!   as their register drifts (a time-weighted pool of their voiced speech, ruling R111), and
//!   [`roll_register_lite`] does so keeping only the register's four numbers (ruling R120).
//!
//! The facade holds no policy. It reports likelihoods, probabilities and diagnostics; thresholds,
//! mastery scaling and UI belong to the consumer.
//!
//! ```
//! use tonalkit::{analyze, assess, AssessError, AssessRequest, LanguagePack, UtteranceAssessment};
//!
//! fn grade(
//!     pcm: &[f32],
//!     pack: &LanguagePack,
//!     request: &AssessRequest,
//! ) -> Result<UtteranceAssessment, AssessError> {
//!     let analysis = analyze(pcm, 16_000, None, &Default::default())?;
//!     assess(&analysis, pack, request)
//! }
//! ```
//!
//! Like the crates beneath it, `tonalkit` uses no threads, filesystem, clock or randomness: the
//! same input always gives the same output.

#![forbid(unsafe_code)]

// With the `ffi` feature `AssessRequest` derives UniFFI's traits, which are generic over this
// crate's own `UniFfiTag`; that needs the crate's scaffolding (Task 12).
#[cfg(feature = "ffi")]
uniffi::setup_scaffolding!();

mod analyze;
mod assess;
mod explain;
mod roll;

pub use analyze::{analyze, resegment, AnalyzeOptions, F0Choice, SegmentError};
pub use assess::{assess, AssessRequest};
pub use explain::explain;
pub use roll::{roll_register, roll_register_lite};
pub use tonalkit_core::*;
pub use tonalkit_decode::{decode, grading_register, lattice};
pub use tonalkit_pack::LanguagePack;
