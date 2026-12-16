use approx::assert_relative_eq;

use super::*;

fn t(shape: &[usize], data: &[f32]) -> Tensor {
    Tensor {
        shape: shape.to_vec(),
        data: data.to_vec(),
    }
}

/// 1 channel × 4 frames, one conv (2 out, k 1, stride 2), 1 scalar, hidden 2, tones 1 and 2.
fn tiny() -> Tensors {
    let mut w = Tensors::default();
    for (k, v) in [
        ("tonalkit.arch", ARCH),
        ("tonalkit.in_channels", "1"),
        ("tonalkit.frames", "4"),
        ("tonalkit.scalars", "1"),
        ("tonalkit.strides", "2"),
        ("tonalkit.tones", "1,2"),
        ("tonalkit.lect", "cmn"),
    ] {
        w.metadata.insert(k.into(), v.into());
    }
    let ts = [
        ("conv.0.weight", t(&[2, 1, 1], &[1.0, -1.0])),
        ("conv.0.bias", t(&[2], &[0.0, 0.0])),
        ("fc.weight", t(&[2, 3], &[1.0, 0.0, 0.0, 0.0, 0.0, 2.0])),
        ("fc.bias", t(&[2], &[0.0, 0.0])),
        ("tone.weight", t(&[2, 2], &[1.0, 0.0, 0.0, 1.0])),
        ("tone.bias", t(&[2], &[0.0, 0.0])),
        ("target.weight", t(&[3, 2], &[1.0, 0.0, 0.0, 1.0, 1.0, 1.0])),
        ("target.bias", t(&[3], &[0.0, 0.0, -1.0])),
    ];
    for (k, v) in ts {
        w.tensors.insert(k.into(), v);
    }
    w
}

fn input() -> ToneInput {
    ToneInput {
        features: vec![1.0, 2.0, 3.0, 4.0],
        target: vec![false, false, true, true],
        scalars: vec![0.5],
    }
}

fn load(w: &Tensors) -> Result<ToneNet, NnError> {
    ToneNet::from_safetensors(&w.encode_f32())
}

fn shape_err(w: &Tensors, needle: &str) {
    match load(w) {
        Err(NnError::Shape(m)) => assert!(m.contains(needle), "`{m}` lacks `{needle}`"),
        Err(e) => panic!("wanted Shape({needle}), got {e}"),
        Ok(_) => panic!("wanted Shape({needle}), loaded"),
    }
}

#[test]
fn tiny_model_hand_computed() {
    let net = load(&tiny()).unwrap();
    let out = net.forward(&input()).unwrap();
    // pooled [3, 0] ++ [0.5] → fc [3, 1] → logits [3, 1]
    let e2 = 2f32.exp();
    assert_relative_eq!(out.posterior[0], e2 / (1.0 + e2), max_relative = 1e-6);
    assert_relative_eq!(out.posterior[1], 1.0 / (1.0 + e2), max_relative = 1e-6);
    assert_eq!(out.pitch_targets, vec![3.0, 1.0, 3.0]);
}

#[test]
fn config_and_counts() {
    let net = load(&tiny()).unwrap();
    let c = net.config();
    assert_eq!(c.in_channels, 1);
    assert_eq!(c.frames, 4);
    assert_eq!(c.scalars, 1);
    assert_eq!(c.strides, vec![2]);
    assert_eq!(c.tones, vec!["1".to_string(), "2".to_string()]);
    assert_eq!(c.lect, "cmn");
    assert_eq!(net.parameter_count(), 2 + 2 + 6 + 2 + 4 + 2 + 6 + 3);
    assert_eq!(net.total_stride(), 2);
}

#[test]
fn p_tone_looks_up_by_pack_name() {
    let net = load(&tiny()).unwrap();
    let out = net.forward(&input()).unwrap();
    assert_eq!(out.p_tone(net.config(), "2"), Some(out.posterior[1]));
    assert_eq!(out.p_tone(net.config(), "5"), None);
}

#[test]
fn f16_weights_give_the_same_answer() {
    // Every weight in `tiny` is exact in f16; write the file by hand with F16 tensors.
    let w = tiny();
    let mut header = serde_json::Map::new();
    let meta: serde_json::Map<_, _> = w
        .metadata
        .iter()
        .map(|(k, v)| (k.clone(), serde_json::Value::from(v.as_str())))
        .collect();
    header.insert("__metadata__".into(), meta.into());
    let mut data = Vec::new();
    for (name, tensor) in &w.tensors {
        let begin = data.len();
        for &x in &tensor.data {
            let bits: u16 = match x {
                0.0 => 0x0000,
                1.0 => 0x3C00,
                -1.0 => 0xBC00,
                2.0 => 0x4000,
                _ => panic!("add {x}"),
            };
            data.extend_from_slice(&bits.to_le_bytes());
        }
        header.insert(
            name.clone(),
            serde_json::json!({"dtype": "F16", "shape": tensor.shape, "data_offsets": [begin, data.len()]}),
        );
    }
    let h = serde_json::Value::Object(header).to_string();
    let mut bytes = (h.len() as u64).to_le_bytes().to_vec();
    bytes.extend_from_slice(h.as_bytes());
    bytes.extend_from_slice(&data);
    let a = ToneNet::from_safetensors(&bytes)
        .unwrap()
        .forward(&input())
        .unwrap();
    let b = load(&w).unwrap().forward(&input()).unwrap();
    assert_eq!(a, b);
}

#[test]
fn malformed_file_is_reported_as_such() {
    assert!(matches!(
        ToneNet::from_safetensors(b"nope"),
        Err(NnError::Malformed(_))
    ));
}

#[test]
fn wrong_or_missing_arch() {
    let mut w = tiny();
    w.metadata
        .insert("tonalkit.arch".into(), "tone-cnn-v9".into());
    shape_err(&w, "tone-cnn-v9");
    w.metadata.remove("tonalkit.arch");
    shape_err(&w, "tonalkit.arch");
}

#[test]
fn bad_metadata_values() {
    for (key, value, needle) in [
        ("tonalkit.in_channels", "0", "tonalkit.in_channels"),
        ("tonalkit.frames", "-3", "tonalkit.frames"),
        ("tonalkit.scalars", "x", "tonalkit.scalars"),
        ("tonalkit.strides", "", "tonalkit.strides"),
        ("tonalkit.strides", "2,0", "tonalkit.strides"),
        ("tonalkit.strides", "1,1,1,1,1,1,1,1,1", "tonalkit.strides"),
        ("tonalkit.tones", "1", "at least two tones"),
        ("tonalkit.tones", "1,1", "twice"),
        ("tonalkit.tones", "1,", "empty"),
        ("tonalkit.lect", "", "tonalkit.lect"),
    ] {
        let mut w = tiny();
        w.metadata.insert(key.into(), value.into());
        shape_err(&w, needle);
    }
    for key in ["tonalkit.frames", "tonalkit.tones", "tonalkit.lect"] {
        let mut w = tiny();
        w.metadata.remove(key);
        shape_err(&w, key);
    }
}

#[test]
fn scalars_may_be_zero() {
    let mut w = tiny();
    w.metadata.insert("tonalkit.scalars".into(), "0".into());
    w.tensors
        .insert("fc.weight".into(), t(&[2, 2], &[1.0, 0.0, 0.0, 1.0]));
    let net = load(&w).unwrap();
    let mut i = input();
    i.scalars.clear();
    let out = net.forward(&i).unwrap();
    // pooled [3, 0] → fc [3, 0] → logits [3, 0]
    assert!(out.posterior[0] > out.posterior[1]);
}

#[test]
fn missing_tensors() {
    for name in [
        "conv.0.weight",
        "conv.0.bias",
        "fc.weight",
        "fc.bias",
        "tone.weight",
        "tone.bias",
        "target.weight",
        "target.bias",
    ] {
        let mut w = tiny();
        w.tensors.remove(name);
        match load(&w) {
            Err(NnError::MissingTensor(n)) => assert_eq!(n, name),
            other => panic!("{name}: {:?}", other.err()),
        }
    }
}

#[test]
fn unexpected_tensor_is_refused() {
    let mut w = tiny();
    w.tensors
        .insert("conv.1.weight".into(), t(&[1, 2, 1], &[1.0, 1.0]));
    shape_err(&w, "conv.1.weight");
}

#[test]
fn shape_mismatches() {
    let cases: Vec<(&str, Tensor, &str)> = vec![
        ("conv.0.weight", t(&[2, 1], &[1.0, -1.0]), "conv.0.weight"),
        (
            "conv.0.weight",
            t(&[2, 2, 1], &[1.0, -1.0, 0.0, 0.0]),
            "conv.0.weight",
        ),
        (
            "conv.0.weight",
            t(&[2, 1, 2], &[1.0, -1.0, 0.0, 0.0]),
            "odd",
        ),
        ("conv.0.bias", t(&[3], &[0.0; 3]), "conv.0.bias"),
        ("fc.weight", t(&[2, 4], &[0.0; 8]), "fc.weight"),
        ("fc.bias", t(&[3], &[0.0; 3]), "fc.bias"),
        ("tone.weight", t(&[3, 2], &[0.0; 6]), "tone.weight"),
        ("tone.weight", t(&[2, 3], &[0.0; 6]), "tone.weight"),
        ("tone.bias", t(&[1], &[0.0]), "tone.bias"),
        ("target.weight", t(&[3, 3], &[0.0; 9]), "target.weight"),
        ("target.bias", t(&[2], &[0.0; 2]), "target.bias"),
    ];
    for (name, tensor, needle) in cases {
        let mut w = tiny();
        w.tensors.insert(name.into(), tensor);
        shape_err(&w, needle);
    }
}

#[test]
fn non_finite_weights_are_refused() {
    for bad in [f32::NAN, f32::INFINITY, f32::NEG_INFINITY] {
        let mut w = tiny();
        w.tensors.get_mut("fc.bias").unwrap().data[1] = bad;
        match load(&w) {
            Err(NnError::NonFiniteWeight(n)) => assert_eq!(n, "fc.bias"),
            other => panic!("{:?}", other.err()),
        }
    }
}

#[test]
fn input_size_errors() {
    let net = load(&tiny()).unwrap();
    let mut i = input();
    i.features.push(0.0);
    assert!(matches!(net.forward(&i), Err(NnError::Input(m)) if m.contains("features")));
    let mut i = input();
    i.target.pop();
    assert!(matches!(net.forward(&i), Err(NnError::Input(m)) if m.contains("target")));
    let mut i = input();
    i.scalars.push(1.0);
    assert!(matches!(net.forward(&i), Err(NnError::Input(m)) if m.contains("scalars")));
}

#[test]
fn non_finite_input_is_refused() {
    let net = load(&tiny()).unwrap();
    for bad in [f32::NAN, f32::INFINITY] {
        let mut i = input();
        i.features[1] = bad;
        assert_eq!(net.forward(&i), Err(NnError::NonFiniteInput));
        let mut i = input();
        i.scalars[0] = bad;
        assert_eq!(net.forward(&i), Err(NnError::NonFiniteInput));
    }
}

#[test]
fn empty_target_is_refused() {
    let net = load(&tiny()).unwrap();
    let mut i = input();
    i.target = vec![false; 4];
    assert_eq!(net.forward(&i), Err(NnError::EmptyTarget));
    // Frames 1 and 3 are never a pooled centre at stride 2.
    i.target = vec![false, true, false, true];
    assert_eq!(net.forward(&i), Err(NnError::EmptyTarget));
}

#[test]
fn pooling_uses_only_target_centres() {
    let net = load(&tiny()).unwrap();
    let mut i = input();
    i.target = vec![true, true, false, false];
    // pooled = conv at centre 0 = [1, 0]; fc [1, 1] → equal logits
    let out = net.forward(&i).unwrap();
    assert_eq!(out.posterior, vec![0.5, 0.5]);
    assert_eq!(out.pitch_targets, vec![1.0, 1.0, 1.0]);
}

#[test]
fn overflow_is_an_error_not_a_nan() {
    let mut w = tiny();
    w.tensors
        .insert("conv.0.weight".into(), t(&[2, 1, 1], &[3e38, -1.0]));
    w.tensors.insert(
        "fc.weight".into(),
        t(&[2, 3], &[3e38, 0.0, 0.0, 0.0, 0.0, 2.0]),
    );
    let net = load(&w).unwrap();
    assert_eq!(net.forward(&input()), Err(NnError::NonFiniteOutput));
}

#[test]
fn forward_is_repeatable_bit_for_bit() {
    let net = load(&tiny()).unwrap();
    let a = net.forward(&input()).unwrap();
    let b = net.forward(&input()).unwrap();
    let bits = |o: &ToneOutput| -> Vec<u32> {
        o.posterior
            .iter()
            .chain(&o.pitch_targets)
            .map(|v| v.to_bits())
            .collect()
    };
    assert_eq!(bits(&a), bits(&b));
}
