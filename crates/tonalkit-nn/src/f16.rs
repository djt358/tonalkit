//! IEEE 754 binary16 → f32, exactly (every f16 is representable as an f32).

/// Widens the half-precision value with these bits to `f32`. Exact for every input, including
/// subnormals, infinities and NaN (NaN stays NaN; loading rejects it as non-finite).
pub fn f16_to_f32(bits: u16) -> f32 {
    let sign = u32::from(bits & 0x8000) << 16;
    let exp = u32::from((bits >> 10) & 0x1F);
    let mant = u32::from(bits & 0x03FF);
    let out = match (exp, mant) {
        (0, 0) => sign,
        // Subnormal: mant · 2^-24, exact in f32 (a normal there), built by multiplication.
        (0, m) => {
            let v = m as f32 * f32::from_bits(0x3380_0000); // 2^-24
            return if sign != 0 { -v } else { v };
        }
        (0x1F, 0) => sign | 0x7F80_0000,
        (0x1F, m) => sign | 0x7FC0_0000 | (m << 13),
        (e, m) => sign | ((e + 112) << 23) | (m << 13),
    };
    f32::from_bits(out)
}

#[cfg(test)]
mod tests {
    use super::f16_to_f32;

    #[test]
    fn known_values() {
        let cases: &[(u16, f32)] = &[
            (0x0000, 0.0),
            (0x3C00, 1.0),
            (0xBC00, -1.0),
            (0x4000, 2.0),
            (0x3800, 0.5),
            (0x3555, 0.333_251_95),
            (0x7BFF, 65504.0),
            (0xFBFF, -65504.0),
            (0x0400, 6.103_515_6e-5), // smallest normal
            (0x0001, 5.960_464_5e-8), // smallest subnormal
            (0x03FF, 6.097_555e-5),   // largest subnormal
            (0x4248, 3.140_625),
        ];
        for &(bits, want) in cases {
            assert_eq!(f16_to_f32(bits), want, "bits {bits:#06x}");
        }
    }

    #[test]
    fn negative_zero_keeps_its_sign() {
        let z = f16_to_f32(0x8000);
        assert_eq!(z, 0.0);
        assert!(z.is_sign_negative());
    }

    #[test]
    fn infinities_and_nan() {
        assert_eq!(f16_to_f32(0x7C00), f32::INFINITY);
        assert_eq!(f16_to_f32(0xFC00), f32::NEG_INFINITY);
        assert!(f16_to_f32(0x7E00).is_nan());
        assert!(f16_to_f32(0x7C01).is_nan());
        assert!(f16_to_f32(0xFE00).is_nan());
    }

    /// Exhaustive: every finite f16 widens to a value that rounds back to the same bits, using an
    /// independent narrowing (round to nearest even) written only for this test.
    #[test]
    fn every_finite_value_round_trips() {
        for bits in 0u16..=u16::MAX {
            let exp = (bits >> 10) & 0x1F;
            let v = f16_to_f32(bits);
            if exp == 0x1F {
                assert!(!v.is_finite(), "bits {bits:#06x}");
                continue;
            }
            assert_eq!(narrow(v), bits, "bits {bits:#06x} -> {v}");
        }
    }

    /// Reference f32 → f16 for values that are exactly representable in f16.
    fn narrow(v: f32) -> u16 {
        let sign = if v.is_sign_negative() { 0x8000u16 } else { 0 };
        let a = v.abs();
        if a == 0.0 {
            return sign;
        }
        let min_normal = 2f32.powi(-14);
        if a < min_normal {
            // subnormal: a = m · 2^-24
            let m = (a / 2f32.powi(-24)) as u16;
            return sign | m;
        }
        let mut e = 0i32;
        let mut x = a;
        while x >= 2.0 {
            x /= 2.0;
            e += 1;
        }
        while x < 1.0 {
            x *= 2.0;
            e -= 1;
        }
        let mant = ((x - 1.0) * 1024.0) as u16;
        sign | (((e + 15) as u16) << 10) | mant
    }
}
