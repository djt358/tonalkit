//! The tone model: architecture `tone-cnn-v1` (R139).
//!
//! `conv_0 … conv_{n-1}` (Conv1d, "same" padding, ReLU) → mean over the target's positions →
//! concatenate the per-syllable scalars → `fc` (Linear, ReLU) → two heads: `tone` (Linear,
//! softmax over the lect's tones) and `target` (Linear: pitch targets, e.g. onset, mid and
//! offset on the Chao scale). Tensor names and layouts are PyTorch's (`conv.0.weight` is
//! `out × in × k`, `fc.weight` is `out × in`), so a `state_dict` saved with safetensors loads
//! as it is.

use std::collections::BTreeMap;

use crate::{
    layers::{conv1d_same, conv_out_len, dense, masked_mean, relu, softmax},
    NnError, Tensor, Tensors,
};

/// The architecture id a weights file must declare in `tonalkit.arch`.
pub const ARCH: &str = "tone-cnn-v1";
/// Most convolution layers accepted.
const MAX_CONVS: usize = 8;

/// The sizes a weights file declares, checked against its tensors at load.
#[derive(Clone, Debug, PartialEq)]
pub struct ToneNetConfig {
    /// Input channels per frame.
    pub in_channels: usize,
    /// Frames per input window (prev + target + next syllable).
    pub frames: usize,
    /// Per-syllable scalars concatenated after pooling.
    pub scalars: usize,
    /// Stride of each convolution, in order.
    pub strides: Vec<usize>,
    /// The tone each posterior entry stands for, as the pack names it (e.g. `1` … `5`).
    pub tones: Vec<String>,
    /// The lect the weights were trained for (e.g. `cmn`).
    pub lect: String,
}

struct Conv {
    weight: Vec<f32>,
    bias: Vec<f32>,
    cin: usize,
    k: usize,
    stride: usize,
}

struct Linear {
    weight: Vec<f32>,
    bias: Vec<f32>,
}

/// A loaded model, ready to run.
pub struct ToneNet {
    config: ToneNetConfig,
    convs: Vec<Conv>,
    fc: Linear,
    tone: Linear,
    target: Linear,
    params: usize,
}

/// One target syllable with its context.
#[derive(Clone, Debug, PartialEq)]
pub struct ToneInput {
    /// `in_channels × frames`, channel-major.
    pub features: Vec<f32>,
    /// `frames` flags: which frames belong to the target syllable.
    pub target: Vec<bool>,
    /// `scalars` per-syllable values.
    pub scalars: Vec<f32>,
}

/// What the model says about the target syllable.
#[derive(Clone, Debug, PartialEq)]
pub struct ToneOutput {
    /// One probability per tone, in [`ToneNetConfig::tones`] order; sums to 1.
    pub posterior: Vec<f32>,
    /// The regression head's outputs (onset, mid, offset on the Chao scale for `tone-cnn-v1`).
    pub pitch_targets: Vec<f32>,
}

impl ToneNet {
    /// Loads a safetensors weights file (F32 or F16).
    pub fn from_safetensors(bytes: &[u8]) -> Result<Self, NnError> {
        let mut file = Tensors::parse(bytes)?;
        let config = config(&file)?;
        for (name, t) in &file.tensors {
            if t.data.iter().any(|v| !v.is_finite()) {
                return Err(NnError::NonFiniteWeight(name.clone()));
            }
        }
        let mut params = 0;
        let mut convs = Vec::with_capacity(config.strides.len());
        let mut cin = config.in_channels;
        for (i, &stride) in config.strides.iter().enumerate() {
            let wname = format!("conv.{i}.weight");
            let wshape = file
                .tensors
                .get(&wname)
                .map(|t| t.shape.clone())
                .ok_or_else(|| NnError::MissingTensor(wname.clone()))?;
            let [cout, _, k] = wshape[..] else {
                return Err(shape_err(format!(
                    "`{wname}` is {wshape:?}, expected [out, {cin}, k]"
                )));
            };
            if k % 2 == 0 {
                return Err(shape_err(format!("`{wname}` kernel width {k} must be odd")));
            }
            let weight = take(&mut file.tensors, &mut params, &wname, &[cout, cin, k])?;
            let bias = take(
                &mut file.tensors,
                &mut params,
                &format!("conv.{i}.bias"),
                &[cout],
            )?;
            convs.push(Conv {
                weight,
                bias,
                cin,
                k,
                stride,
            });
            cin = cout;
        }
        let fc_shape = file
            .tensors
            .get("fc.weight")
            .map(|t| t.shape.clone())
            .ok_or_else(|| NnError::MissingTensor("fc.weight".into()))?;
        let hidden = fc_shape.first().copied().unwrap_or(0);
        let fc = Linear {
            weight: take(
                &mut file.tensors,
                &mut params,
                "fc.weight",
                &[hidden, cin + config.scalars],
            )?,
            bias: take(&mut file.tensors, &mut params, "fc.bias", &[hidden])?,
        };
        let n_tones = config.tones.len();
        let tone = Linear {
            weight: take(
                &mut file.tensors,
                &mut params,
                "tone.weight",
                &[n_tones, hidden],
            )?,
            bias: take(&mut file.tensors, &mut params, "tone.bias", &[n_tones])?,
        };
        let t_shape = file
            .tensors
            .get("target.weight")
            .map(|t| t.shape.clone())
            .ok_or_else(|| NnError::MissingTensor("target.weight".into()))?;
        let n_targets = t_shape.first().copied().unwrap_or(0);
        let target = Linear {
            weight: take(
                &mut file.tensors,
                &mut params,
                "target.weight",
                &[n_targets, hidden],
            )?,
            bias: take(&mut file.tensors, &mut params, "target.bias", &[n_targets])?,
        };
        if let Some(extra) = file.tensors.keys().next() {
            return Err(shape_err(format!("unexpected tensor `{extra}` for {ARCH}")));
        }
        Ok(Self {
            config,
            convs,
            fc,
            tone,
            target,
            params,
        })
    }

    /// Runs the model on one syllable.
    pub fn forward(&self, input: &ToneInput) -> Result<ToneOutput, NnError> {
        let c = &self.config;
        let check = |what: &str, got: usize, want: usize| {
            if got == want {
                Ok(())
            } else {
                Err(NnError::Input(format!(
                    "{what} has {got} values, the model takes {want}"
                )))
            }
        };
        check("features", input.features.len(), c.in_channels * c.frames)?;
        check("target", input.target.len(), c.frames)?;
        check("scalars", input.scalars.len(), c.scalars)?;
        if input
            .features
            .iter()
            .chain(&input.scalars)
            .any(|v| !v.is_finite())
        {
            return Err(NnError::NonFiniteInput);
        }
        let mut x = input.features.clone();
        let mut len = c.frames;
        for conv in &self.convs {
            x = conv1d_same(
                &x,
                conv.cin,
                len,
                &conv.weight,
                &conv.bias,
                conv.k,
                conv.stride,
            );
            len = conv_out_len(len, conv.stride);
            relu(&mut x);
        }
        let stride = self.total_stride();
        let keep: Vec<usize> = (0..len).filter(|&i| input.target[i * stride]).collect();
        if keep.is_empty() {
            return Err(NnError::EmptyTarget);
        }
        let mut pooled = masked_mean(&x, len, &keep);
        pooled.extend_from_slice(&input.scalars);
        let mut h = dense(&pooled, &self.fc.weight, &self.fc.bias);
        relu(&mut h);
        let logits = dense(&h, &self.tone.weight, &self.tone.bias);
        let pitch_targets = dense(&h, &self.target.weight, &self.target.bias);
        if logits.iter().chain(&pitch_targets).any(|v| !v.is_finite()) {
            return Err(NnError::NonFiniteOutput);
        }
        Ok(ToneOutput {
            posterior: softmax(&logits),
            pitch_targets,
        })
    }

    /// The sizes the weights declared.
    pub fn config(&self) -> &ToneNetConfig {
        &self.config
    }

    /// Number of weights and biases.
    pub fn parameter_count(&self) -> usize {
        self.params
    }

    /// Product of the convolution strides: pooled position `i` is centred on frame `i · this`.
    pub fn total_stride(&self) -> usize {
        self.convs.iter().map(|c| c.stride).product()
    }
}

impl ToneOutput {
    /// The probability of the tone the pack names `tone`, if the model knows it.
    pub fn p_tone(&self, config: &ToneNetConfig, tone: &str) -> Option<f32> {
        config
            .tones
            .iter()
            .position(|t| t == tone)
            .map(|i| self.posterior[i])
    }
}

fn take(
    tensors: &mut BTreeMap<String, Tensor>,
    params: &mut usize,
    name: &str,
    shape: &[usize],
) -> Result<Vec<f32>, NnError> {
    let t = tensors
        .remove(name)
        .ok_or_else(|| NnError::MissingTensor(name.into()))?;
    if t.shape != shape {
        return Err(shape_err(format!(
            "`{name}` is {:?}, expected {shape:?}",
            t.shape
        )));
    }
    *params += t.data.len();
    Ok(t.data)
}

fn shape_err(msg: impl Into<String>) -> NnError {
    NnError::Shape(msg.into())
}

fn config(file: &Tensors) -> Result<ToneNetConfig, NnError> {
    let get = |key: &str| {
        file.metadata
            .get(key)
            .ok_or_else(|| shape_err(format!("metadata has no `{key}`")))
    };
    let size = |key: &str, allow_zero: bool| -> Result<usize, NnError> {
        get(key)?
            .parse::<usize>()
            .ok()
            .filter(|&n| allow_zero || n > 0)
            .ok_or_else(|| shape_err(format!("`{key}` must be a positive whole number")))
    };
    let arch = get("tonalkit.arch")?;
    if arch != ARCH {
        return Err(shape_err(format!("architecture `{arch}` is not `{ARCH}`")));
    }
    let strides: Vec<usize> = get("tonalkit.strides")?
        .split(',')
        .map(|s| s.trim().parse::<usize>().ok().filter(|&n| n > 0))
        .collect::<Option<_>>()
        .filter(|v: &Vec<usize>| (1..=MAX_CONVS).contains(&v.len()))
        .ok_or_else(|| {
            shape_err(format!(
                "`tonalkit.strides` must be 1 to {MAX_CONVS} positive whole numbers"
            ))
        })?;
    let tones: Vec<String> = get("tonalkit.tones")?
        .split(',')
        .map(|s| s.trim().to_string())
        .collect();
    if tones.iter().any(String::is_empty) {
        return Err(shape_err("`tonalkit.tones` has an empty tone name"));
    }
    if tones.len() < 2 {
        return Err(shape_err("`tonalkit.tones` must name at least two tones"));
    }
    for (i, t) in tones.iter().enumerate() {
        if tones[..i].contains(t) {
            return Err(shape_err(format!("`tonalkit.tones` names `{t}` twice")));
        }
    }
    let lect = get("tonalkit.lect")?.trim().to_string();
    if lect.is_empty() {
        return Err(shape_err("`tonalkit.lect` is empty"));
    }
    Ok(ToneNetConfig {
        in_channels: size("tonalkit.in_channels", false)?,
        frames: size("tonalkit.frames", false)?,
        scalars: size("tonalkit.scalars", true)?,
        strides,
        tones,
        lect,
    })
}

#[cfg(test)]
mod tests;
