use thiserror::Error;

/// Everything that can go wrong loading weights or running the model.
#[derive(Debug, Error, Clone, PartialEq)]
pub enum NnError {
    /// The bytes are not a well-formed safetensors file (or break one of its limits).
    #[error("weights file is malformed: {0}")]
    Malformed(String),
    /// A tensor the architecture needs is missing.
    #[error("weights file has no tensor `{0}`")]
    MissingTensor(String),
    /// A tensor or a metadata value doesn't fit the architecture.
    #[error("weights don't fit the architecture: {0}")]
    Shape(String),
    /// A weight is NaN or infinite.
    #[error("tensor `{0}` holds a value that is not a finite number")]
    NonFiniteWeight(String),
    /// The input doesn't match the model's declared sizes.
    #[error("input doesn't fit the model: {0}")]
    Input(String),
    /// An input value is NaN or infinite.
    #[error("input holds a value that is not a finite number")]
    NonFiniteInput,
    /// The forward pass overflowed: a logit or pitch target came out NaN or infinite (R12: no
    /// non-finite number leaves the library).
    #[error("the model's output is not a finite number")]
    NonFiniteOutput,
    /// The target mask selects no position after the strided convolutions.
    #[error("the target mask selects no frame the model can pool")]
    EmptyTarget,
}
