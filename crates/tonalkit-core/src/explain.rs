//! What a readout draws for one graded utterance (ruling R128): the pitch track, and per syllable
//! where it was measured, its measured and target contours and its grade.

use serde::{Deserialize, Serialize};

use crate::ids::ToneId;
use crate::judgement::{Measured, ShapeDelta};
use crate::register::Register;

/// `Explanation::schema` of this version.
pub const EXPLAIN_SCHEMA: &str = "tonalkit.explain.v1";

/// One utterance, explained: everything `tonalkit::explain` gives a front end to draw.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
pub struct Explanation {
    /// [`EXPLAIN_SCHEMA`].
    pub schema: String,
    /// Milliseconds between pitch frames (10).
    pub frame_ms: u32,
    /// The time the frames cover: frame count × `frame_ms`.
    pub duration_ms: f32,
    /// One point per analysis frame, in time order.
    pub pitch: Vec<PitchPoint>,
    /// One per syllable of the intended reading, in order.
    pub syllables: Vec<SyllableExplanation>,
    /// The assessment's `overall`; `None` when a syllable was not measured.
    pub overall: Option<f32>,
    /// The assessment's `intended_rank`.
    pub intended_rank: u32,
    /// The assessment's `register_update`: the register to analyse this speaker's next take with.
    /// Keep it only if `n_syllables > 0`.
    pub register_update: Register,
}

/// One analysis frame of the pitch track.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
pub struct PitchPoint {
    /// The frame's time: its index × `frame_ms`.
    pub t_ms: f32,
    /// The frame's pitch on the Chao scale of the analysis's register; `None` when unvoiced.
    pub chao: Option<f32>,
    /// The tracker's voicing probability, 0 to 1.
    pub voiced_p: f32,
}

/// One syllable of the intended reading, explained.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
pub struct SyllableExplanation {
    /// The target's label (the syllable's text), if the request gave one.
    pub label: Option<String>,
    pub expected: ToneId,
    /// As the assessment reports it.
    pub heard: Option<ToneId>,
    /// As the assessment reports it.
    pub p_correct: f32,
    /// Where the syllable's tone was measured, from closed-set decoding of the intended reading.
    /// Syllables run in time order and never overlap; an unmeasured one may be empty.
    pub start_ms: f32,
    pub end_ms: f32,
    /// The contour it was judged on (Chao, `CONTOUR_POINTS` long), or `None` when there was none.
    pub measured: Option<Vec<f32>>,
    /// The expected contour in context: the pack's components for the target, weight-averaged
    /// (Chao, `CONTOUR_POINTS` long).
    pub target: Vec<f32>,
    /// As the assessment reports them ("start higher").
    pub deltas: Vec<ShapeDelta>,
    pub status: MeasureStatus,
}

/// The assessment's `Measured`, without its issues.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ffi", derive(uniffi::Enum))]
#[serde(rename_all = "snake_case")]
pub enum MeasureStatus {
    Measured,
    Partial,
    NotMeasured,
}

impl From<&Measured> for MeasureStatus {
    fn from(m: &Measured) -> Self {
        match m {
            Measured::Full => MeasureStatus::Measured,
            Measured::Partial { .. } => MeasureStatus::Partial,
            Measured::NotMeasured { .. } => MeasureStatus::NotMeasured,
        }
    }
}
