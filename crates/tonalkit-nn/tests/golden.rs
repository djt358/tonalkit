//! The recommended `tone-cnn-v1` shape (5 channels × 96 frames, convs 32/48/64 with strides
//! 1/2/2, 10 scalars, hidden 64, 5 tones, 3 pitch targets) with seeded pseudo-random weights.
//! Its outputs are pinned bit for bit in `fixtures/golden-tone-cnn-v1.json`; CI runs this test
//! natively and on wasm32-wasip1 (scripts/ci/wasm.sh), so the two must agree exactly (R137).
//! `UPDATE_FIXTURES=1 cargo test -p tonalkit-nn --test golden` rewrites the fixture (native only).

use tonalkit_nn::{Tensor, Tensors, ToneInput, ToneNet, ARCH};

const FIXTURE: &str = include_str!("fixtures/golden-tone-cnn-v1.json");

/// xorshift64*: a fixed stream, so the weights are the same everywhere.
struct Rng(u64);
impl Rng {
    fn next(&mut self) -> f32 {
        self.0 ^= self.0 >> 12;
        self.0 ^= self.0 << 25;
        self.0 ^= self.0 >> 27;
        let v = self.0.wrapping_mul(0x2545_F491_4F6C_DD1D) >> 40; // 24 bits
        (v as f32 / (1u32 << 24) as f32) * 2.0 - 1.0 // [-1, 1)
    }
    fn tensor(&mut self, shape: &[usize], scale: f32) -> Tensor {
        let n = shape.iter().product();
        Tensor {
            shape: shape.to_vec(),
            data: (0..n).map(|_| self.next() * scale).collect(),
        }
    }
}

fn weights() -> Vec<u8> {
    let mut rng = Rng(0x7041_A1C1_7000_0001);
    let mut w = Tensors::default();
    for (k, v) in [
        ("tonalkit.arch", ARCH),
        ("tonalkit.in_channels", "5"),
        ("tonalkit.frames", "96"),
        ("tonalkit.scalars", "10"),
        ("tonalkit.strides", "1,2,2"),
        ("tonalkit.tones", "1,2,3,4,5"),
        ("tonalkit.lect", "cmn"),
    ] {
        w.metadata.insert(k.into(), v.into());
    }
    let mut cin = 5;
    for (i, (cout, k)) in [(32, 5), (48, 5), (64, 3)].into_iter().enumerate() {
        let scale = 1.0 / ((cin * k) as f32).sqrt();
        w.tensors.insert(
            format!("conv.{i}.weight"),
            rng.tensor(&[cout, cin, k], scale),
        );
        w.tensors
            .insert(format!("conv.{i}.bias"), rng.tensor(&[cout], 0.1));
        cin = cout;
    }
    let s = 1.0 / 74f32.sqrt();
    w.tensors
        .insert("fc.weight".into(), rng.tensor(&[64, 74], s));
    w.tensors.insert("fc.bias".into(), rng.tensor(&[64], 0.1));
    w.tensors
        .insert("tone.weight".into(), rng.tensor(&[5, 64], 0.125));
    w.tensors.insert("tone.bias".into(), rng.tensor(&[5], 0.1));
    w.tensors
        .insert("target.weight".into(), rng.tensor(&[3, 64], 0.125));
    w.tensors
        .insert("target.bias".into(), rng.tensor(&[3], 0.1));
    w.encode_f32()
}

/// A rising-then-falling pitch track with the target at `span`.
fn input(span: std::ops::Range<usize>, seed: u64) -> ToneInput {
    let mut rng = Rng(seed);
    let mut features = Vec::with_capacity(5 * 96);
    for ch in 0..5 {
        for f in 0..96 {
            let x = f as f32 / 95.0;
            let v = match ch {
                0 => 3.0 + 2.0 * (x * std::f32::consts::PI * 1.5).sin(), // semitones re register
                1 => {
                    if (f / 7) % 5 == 4 {
                        0.1
                    } else {
                        0.95
                    }
                } // voicing
                2 => {
                    2.0 * std::f32::consts::PI * 1.5 / 95.0 * (x * std::f32::consts::PI * 1.5).cos()
                }
                3 => -1.0 + 0.3 * rng.next(), // log energy
                _ => f32::from(u8::from(span.contains(&f))), // target marker
            };
            features.push(v);
        }
    }
    let scalars = (0..10)
        .map(|i| 0.1 * i as f32 + 0.05 * rng.next())
        .collect();
    ToneInput {
        features,
        target: (0..96).map(|f| span.contains(&f)).collect(),
        scalars,
    }
}

fn cases() -> Vec<(&'static str, ToneInput)> {
    vec![
        ("middle", input(32..64, 11)),
        ("short", input(40..44, 12)),
        ("at_start", input(0..32, 13)),
        ("at_end", input(64..96, 14)),
    ]
}

fn run() -> serde_json::Value {
    let net = ToneNet::from_safetensors(&weights()).unwrap();
    let mut out = serde_json::Map::new();
    for (name, i) in cases() {
        let o = net.forward(&i).unwrap();
        let bits = |v: &[f32]| {
            v.iter()
                .map(|x| format!("{:08x}", x.to_bits()))
                .collect::<Vec<_>>()
        };
        out.insert(
            name.into(),
            serde_json::json!({
                "posterior_bits": bits(&o.posterior),
                "pitch_target_bits": bits(&o.pitch_targets),
                "posterior": o.posterior,
                "pitch_targets": o.pitch_targets,
            }),
        );
    }
    serde_json::Value::Object(out)
}

#[test]
fn recommended_shape_has_the_planned_size() {
    let net = ToneNet::from_safetensors(&weights()).unwrap();
    // 832 + 7,728 + 9,280 (convs) + 4,800 (fc) + 325 (tone) + 195 (target)
    assert_eq!(net.parameter_count(), 23_160);
    assert_eq!(net.total_stride(), 4);
}

#[test]
fn outputs_match_the_pinned_bits() {
    let got = run();
    #[cfg(not(target_family = "wasm"))]
    if std::env::var_os("UPDATE_FIXTURES").is_some() {
        let path = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/tests/fixtures/golden-tone-cnn-v1.json"
        );
        std::fs::write(path, serde_json::to_string_pretty(&got).unwrap() + "\n").unwrap();
        return;
    }
    let want: serde_json::Value = serde_json::from_str(FIXTURE).unwrap();
    for (name, _) in cases() {
        for key in ["posterior_bits", "pitch_target_bits"] {
            assert_eq!(got[name][key], want[name][key], "{name}.{key}");
        }
    }
}

#[test]
fn posteriors_are_distributions_and_differ_by_span() {
    let got = run();
    let p = |n: &str| -> Vec<f64> {
        got[n]["posterior"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_f64().unwrap())
            .collect()
    };
    for (name, _) in cases() {
        let s: f64 = p(name).iter().sum();
        assert!((s - 1.0).abs() < 1e-5, "{name}: {s}");
    }
    assert_ne!(p("middle"), p("at_start"));
}

/// Rough latency, for the PR: `cargo test --release -p tonalkit-nn --test golden -- --ignored --nocapture`.
#[test]
#[ignore]
fn latency_per_syllable() {
    let net = ToneNet::from_safetensors(&weights()).unwrap();
    let i = input(32..64, 11);
    let n = 2000;
    let t = std::time::Instant::now();
    for _ in 0..n {
        std::hint::black_box(net.forward(std::hint::black_box(&i)).unwrap());
    }
    println!(
        "tone-cnn-v1: {:.1} µs per syllable",
        t.elapsed().as_secs_f64() * 1e6 / n as f64
    );
}
