//! Neural tone evidence: the forward pass of a small context-window 1D CNN (R139).
//!
//! The model reads one target syllable with a syllable of context on each side, as a
//! channels × frames pitch track plus a few per-syllable scalars, and returns a posterior over
//! the lect's tones and a regression of the target's pitch targets (onset, mid, offset on the
//! Chao scale). Its `p(target tone)` is meant for `Evidence::Neural` in fusion (spec §7.4).
//!
//! [`features`] builds those inputs from an analysis, for training and inference alike (R141).
//!
//! The crate is pure: weights arrive as bytes (a safetensors file), nothing touches the
//! filesystem, clock or randomness, and every sum runs in a fixed order with `libm` maths, so a
//! given input gives the same bits on native targets and on WebAssembly.

mod error;
mod f16;
pub mod features;
mod layers;
mod model;
mod safetensors;

pub use error::NnError;
pub use model::{ToneInput, ToneNet, ToneNetConfig, ToneOutput, ARCH};
pub use safetensors::{Tensor, Tensors};
