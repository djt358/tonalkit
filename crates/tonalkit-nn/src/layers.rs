//! The layers, as plain loops over row-major slices. Each output is accumulated in one fixed
//! order (bias, then inputs in index order) with separate multiply and add, so results are
//! bit-identical wherever IEEE f32 arithmetic is (R139).

/// A 1D convolution with "same" zero padding (`k / 2` each side, odd `k` only) and a stride.
/// `input` is `cin × len`, `weight` is `cout × cin × k` (PyTorch's `Conv1d` layout), and the
/// output is `cout × ceil(len / stride)`: output `i` is centred on input frame `i · stride`,
/// which is what PyTorch gives with `padding = k // 2`.
pub fn conv1d_same(
    input: &[f32],
    cin: usize,
    len: usize,
    weight: &[f32],
    bias: &[f32],
    k: usize,
    stride: usize,
) -> Vec<f32> {
    debug_assert!(k % 2 == 1 && stride >= 1);
    debug_assert_eq!(input.len(), cin * len);
    let cout = bias.len();
    debug_assert_eq!(weight.len(), cout * cin * k);
    let out_len = conv_out_len(len, stride);
    let half = k / 2;
    let mut out = vec![0.0f32; cout * out_len];
    // Loop order co → ci → j → i: each output still adds bias, then channels in order, then
    // taps in order (taps that land in the zero padding are skipped), exactly as a per-output
    // loop would, but the inner loop runs across independent outputs, so it pipelines and
    // vectorises without reassociating any sum.
    for co in 0..cout {
        let acc = &mut out[co * out_len..(co + 1) * out_len];
        acc.fill(bias[co]);
        for ci in 0..cin {
            let row = &input[ci * len..(ci + 1) * len];
            let taps = &weight[(co * cin + ci) * k..(co * cin + ci + 1) * k];
            for (j, &w) in taps.iter().enumerate() {
                // outputs i with 0 ≤ i·stride + j − half < len
                let i_lo = half.saturating_sub(j).div_ceil(stride);
                let i_hi = out_len.min((len + half).saturating_sub(j).div_ceil(stride));
                if i_lo >= i_hi {
                    continue;
                }
                let first = i_lo * stride + j - half;
                let src = row[first..].iter().step_by(stride);
                for (a, &x) in acc[i_lo..i_hi].iter_mut().zip(src) {
                    *a += w * x;
                }
            }
        }
    }
    out
}

/// Output length of [`conv1d_same`].
pub fn conv_out_len(len: usize, stride: usize) -> usize {
    len.div_ceil(stride)
}

/// `out = W · x + b`, with `W` as `out × in` (PyTorch's `Linear` layout).
pub fn dense(x: &[f32], weight: &[f32], bias: &[f32]) -> Vec<f32> {
    let n_in = x.len();
    debug_assert_eq!(weight.len(), bias.len() * n_in);
    bias.iter()
        .enumerate()
        .map(|(o, &b)| {
            let row = &weight[o * n_in..(o + 1) * n_in];
            let mut acc = b;
            for (w, v) in row.iter().zip(x) {
                acc += w * v;
            }
            acc
        })
        .collect()
}

/// ReLU in place.
pub fn relu(x: &mut [f32]) {
    for v in x {
        // `max` would keep −0.0; write a plain zero so the bits never depend on the sign.
        if *v <= 0.0 {
            *v = 0.0;
        }
    }
}

/// Mean over the positions in `keep` of each channel of a `channels × len` tensor. `keep` must
/// be non-empty and every index `< len`.
pub fn masked_mean(x: &[f32], len: usize, keep: &[usize]) -> Vec<f32> {
    debug_assert!(!keep.is_empty() && x.len() % len == 0);
    let n = keep.len() as f32;
    x.chunks_exact(len)
        .map(|row| {
            let mut acc = 0.0f32;
            for &i in keep {
                acc += row[i];
            }
            acc / n
        })
        .collect()
}

/// Softmax, max-subtracted, with `libm::expf` so it is the same code on every target.
pub fn softmax(logits: &[f32]) -> Vec<f32> {
    let max = logits.iter().copied().fold(f32::NEG_INFINITY, f32::max);
    let exps: Vec<f32> = logits.iter().map(|&z| libm::expf(z - max)).collect();
    let mut sum = 0.0f32;
    for e in &exps {
        sum += e;
    }
    exps.into_iter().map(|e| e / sum).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use approx::assert_relative_eq;
    #[cfg(not(target_family = "wasm"))]
    use proptest::prelude::*;

    #[test]
    fn conv_hand_computed_stride_1() {
        let out = conv1d_same(&[1.0, 2.0, 3.0, 4.0], 1, 4, &[1.0, 2.0, 3.0], &[0.5], 3, 1);
        assert_eq!(out, vec![8.5, 14.5, 20.5, 11.5]);
    }

    #[test]
    fn conv_stride_keeps_centres_at_multiples_of_stride() {
        let out = conv1d_same(&[1.0, 2.0, 3.0, 4.0], 1, 4, &[1.0, 2.0, 3.0], &[0.5], 3, 2);
        assert_eq!(out, vec![8.5, 20.5]);
        let x: Vec<f32> = (0..7).map(|i| i as f32).collect();
        assert_eq!(
            conv1d_same(&x, 1, 7, &[1.0], &[0.0], 1, 3),
            vec![0.0, 3.0, 6.0]
        );
    }

    #[test]
    fn conv_multichannel_is_a_matrix_at_k1() {
        // cin = 2, len = 2: channel 0 = [1, 2], channel 1 = [10, 20]
        // cout = 2: out0 = 1·c0 + 0.5·c1 + 1, out1 = −1·c0 + 0·c1
        let out = conv1d_same(
            &[1.0, 2.0, 10.0, 20.0],
            2,
            2,
            &[1.0, 0.5, -1.0, 0.0],
            &[1.0, 0.0],
            1,
            1,
        );
        assert_eq!(out, vec![7.0, 13.0, -1.0, -2.0]);
    }

    #[test]
    fn conv_kernel_wider_than_input() {
        // len 1, k 5: only the centre tap sees data.
        let out = conv1d_same(&[2.0], 1, 1, &[9.0, 9.0, 3.0, 9.0, 9.0], &[0.0], 5, 1);
        assert_eq!(out, vec![6.0]);
        // stride longer than the input still gives one output.
        assert_eq!(
            conv1d_same(&[2.0, 5.0], 1, 2, &[1.0], &[0.0], 1, 4),
            vec![2.0]
        );
    }

    #[test]
    fn conv_out_len_is_ceiling() {
        assert_eq!(conv_out_len(96, 1), 96);
        assert_eq!(conv_out_len(96, 2), 48);
        assert_eq!(conv_out_len(97, 2), 49);
        assert_eq!(conv_out_len(1, 4), 1);
    }

    #[test]
    fn dense_hand_computed() {
        let out = dense(
            &[1.0, 2.0, 3.0],
            &[1.0, 0.0, -1.0, 0.5, 0.5, 0.5],
            &[0.0, 1.0],
        );
        assert_eq!(out, vec![-2.0, 4.0]);
    }

    #[test]
    fn relu_zeroes_negatives_only() {
        let mut x = vec![-1.0, 0.0, 2.5, -0.0, -1e-30];
        relu(&mut x);
        assert_eq!(x, vec![0.0, 0.0, 2.5, 0.0, 0.0]);
        assert!(x.iter().all(|v| v.is_sign_positive()));
    }

    #[test]
    fn masked_mean_per_channel() {
        // 2 channels × 4: [1, 2, 3, 4], [10, 20, 30, 40]; keep 1 and 3.
        let x = [1.0, 2.0, 3.0, 4.0, 10.0, 20.0, 30.0, 40.0];
        assert_eq!(masked_mean(&x, 4, &[1, 3]), vec![3.0, 30.0]);
        assert_eq!(masked_mean(&x, 4, &[0]), vec![1.0, 10.0]);
    }

    #[test]
    fn softmax_known_values() {
        let p = softmax(&[0.0, std::f32::consts::LN_2]);
        assert_relative_eq!(p[0], 1.0 / 3.0, max_relative = 1e-6);
        assert_relative_eq!(p[1], 2.0 / 3.0, max_relative = 1e-6);
        assert_eq!(softmax(&[3.0, 3.0, 3.0, 3.0]), vec![0.25; 4]);
        assert_eq!(softmax(&[5.0]), vec![1.0]);
    }

    #[test]
    fn softmax_extreme_logits_stay_finite() {
        let p = softmax(&[1e30, 0.0, -1e30]);
        assert_eq!(p, vec![1.0, 0.0, 0.0]);
        let p = softmax(&[-1e30, -1e30]);
        assert_eq!(p, vec![0.5, 0.5]);
    }

    #[cfg(not(target_family = "wasm"))]
    proptest! {
        #[test]
        fn softmax_is_a_distribution(v in proptest::collection::vec(-80f32..80.0, 1..12)) {
            let p = softmax(&v);
            prop_assert!(p.iter().all(|x| x.is_finite() && *x >= 0.0 && *x <= 1.0));
            let s: f32 = p.iter().sum();
            prop_assert!((s - 1.0).abs() < 1e-5);
            // order preserved
            for i in 0..v.len() { for j in 0..v.len() {
                if v[i] > v[j] { prop_assert!(p[i] >= p[j]); }
            }}
        }

        #[test]
        fn identity_kernel_is_identity(x in proptest::collection::vec(-1e3f32..1e3, 1..40)) {
            let len = x.len();
            prop_assert_eq!(conv1d_same(&x, 1, len, &[0.0, 1.0, 0.0], &[0.0], 3, 1), x);
        }

        #[test]
        fn conv_is_deterministic(x in proptest::collection::vec(-1e3f32..1e3, 3..40)) {
            let len = x.len();
            let w = [0.3, -1.7, 2.1, 0.01, -0.5];
            let a = conv1d_same(&x, 1, len, &w, &[0.2], 5, 2);
            let b = conv1d_same(&x, 1, len, &w, &[0.2], 5, 2);
            prop_assert_eq!(a.iter().map(|v| v.to_bits()).collect::<Vec<_>>(),
                            b.iter().map(|v| v.to_bits()).collect::<Vec<_>>());
        }
    }
}
