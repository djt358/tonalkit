//! A strict reader (and a small writer) for the safetensors format: an 8-byte little-endian
//! header length, a JSON header naming each tensor's dtype, shape and byte range, then the data.
//! Only F32 and F16 are read; both widen to f32. Limits keep a hostile file from asking for
//! unbounded memory.

use std::collections::BTreeMap;

use serde_json::{Map, Value};

use crate::{f16::f16_to_f32, NnError};

/// Largest JSON header accepted.
pub const MAX_HEADER_BYTES: u64 = 1 << 20;
/// Largest number of elements in one tensor (16 Mi, far above any tonalkit model).
pub const MAX_ELEMENTS: usize = 1 << 24;

/// One tensor, widened to f32, row-major.
#[derive(Clone, Debug, PartialEq)]
pub struct Tensor {
    pub shape: Vec<usize>,
    pub data: Vec<f32>,
}

/// The tensors of a file by name, and its `__metadata__` strings.
#[derive(Clone, Debug, PartialEq, Default)]
pub struct Tensors {
    pub tensors: BTreeMap<String, Tensor>,
    pub metadata: BTreeMap<String, String>,
}

impl Tensors {
    /// Parses a safetensors file.
    pub fn parse(bytes: &[u8]) -> Result<Self, NnError> {
        let len_bytes: [u8; 8] = bytes
            .get(..8)
            .and_then(|b| b.try_into().ok())
            .ok_or_else(|| malformed("file is shorter than its 8-byte header length"))?;
        let header_len = u64::from_le_bytes(len_bytes);
        if header_len > MAX_HEADER_BYTES {
            return Err(malformed(format!(
                "header is larger than {MAX_HEADER_BYTES} bytes ({header_len})"
            )));
        }
        // header_len ≤ 1 MiB, so it fits usize on every target.
        let header_end = 8 + header_len as usize;
        let header = bytes
            .get(8..header_end)
            .ok_or_else(|| malformed("header runs past the end of the file"))?;
        let data = &bytes[header_end..];
        let root: Value = serde_json::from_slice(header)
            .map_err(|e| malformed(format!("header is not JSON: {e}")))?;
        let Value::Object(entries) = root else {
            return Err(malformed("header is not an object"));
        };
        let mut out = Tensors::default();
        for (name, entry) in &entries {
            if name == "__metadata__" {
                out.metadata = metadata(entry)?;
            } else {
                out.tensors.insert(name.clone(), tensor(name, entry, data)?);
            }
        }
        Ok(out)
    }

    /// Writes these tensors as an F32 safetensors file, in name order. For tests and tooling.
    pub fn encode_f32(&self) -> Vec<u8> {
        let mut header = Map::new();
        if !self.metadata.is_empty() {
            let meta = self
                .metadata
                .iter()
                .map(|(k, v)| (k.clone(), Value::from(v.as_str())));
            header.insert("__metadata__".into(), Value::Object(meta.collect()));
        }
        let mut data = Vec::new();
        for (name, t) in &self.tensors {
            let begin = data.len();
            data.extend(t.data.iter().flat_map(|x| x.to_le_bytes()));
            let entry = serde_json::json!({
                "dtype": "F32",
                "shape": t.shape,
                "data_offsets": [begin, data.len()],
            });
            header.insert(name.clone(), entry);
        }
        let header = Value::Object(header).to_string();
        let mut out = (header.len() as u64).to_le_bytes().to_vec();
        out.extend_from_slice(header.as_bytes());
        out.extend_from_slice(&data);
        out
    }
}

fn malformed(msg: impl Into<String>) -> NnError {
    NnError::Malformed(msg.into())
}

fn metadata(entry: &Value) -> Result<BTreeMap<String, String>, NnError> {
    let Value::Object(map) = entry else {
        return Err(malformed("__metadata__ is not an object"));
    };
    map.iter()
        .map(|(k, v)| match v {
            Value::String(s) => Ok((k.clone(), s.clone())),
            _ => Err(malformed(format!("metadata value `{k}` is not a string"))),
        })
        .collect()
}

fn tensor(name: &str, entry: &Value, data: &[u8]) -> Result<Tensor, NnError> {
    let bad = |what: &str| malformed(format!("entry `{name}`: {what}"));
    let Value::Object(e) = entry else {
        return Err(bad("is not an object"));
    };
    let elem_size = match e.get("dtype").and_then(Value::as_str) {
        Some("F32") => 4,
        Some("F16") => 2,
        Some(other) => return Err(bad(&format!("dtype {other} is not supported (F32, F16)"))),
        None => return Err(bad("has no dtype")),
    };
    let shape: Vec<u64> = e
        .get("shape")
        .and_then(Value::as_array)
        .ok_or_else(|| bad("has no shape"))?
        .iter()
        .map(|d| {
            d.as_u64()
                .ok_or_else(|| bad("shape holds a value that is not a size"))
        })
        .collect::<Result<_, _>>()?;
    let count = shape
        .iter()
        .try_fold(1u64, |acc, &d| acc.checked_mul(d))
        .filter(|&n| n <= MAX_ELEMENTS as u64)
        .ok_or_else(|| bad(&format!("has too many elements (limit {MAX_ELEMENTS})")))?
        as usize;
    let offsets: Vec<u64> = e
        .get("data_offsets")
        .and_then(Value::as_array)
        .map(|a| a.iter().filter_map(Value::as_u64).collect())
        .unwrap_or_default();
    let [begin, end] = offsets[..] else {
        return Err(bad("data_offsets must be two sizes [begin, end]"));
    };
    if begin > end {
        return Err(bad("data_offsets begin after they end"));
    }
    let need = (count * elem_size) as u64;
    if end - begin != need {
        return Err(bad(&format!(
            "needs {need} bytes but data_offsets span {}",
            end - begin
        )));
    }
    if end > data.len() as u64 {
        return Err(bad("runs past the end of the data"));
    }
    let raw = &data[begin as usize..end as usize];
    let values = if elem_size == 4 {
        raw.chunks_exact(4)
            .map(|c| f32::from_le_bytes([c[0], c[1], c[2], c[3]]))
            .collect()
    } else {
        raw.chunks_exact(2)
            .map(|c| f16_to_f32(u16::from_le_bytes([c[0], c[1]])))
            .collect()
    };
    let shape = shape.into_iter().map(|d| d as usize).collect();
    Ok(Tensor {
        shape,
        data: values,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn bad(msg: &str) -> impl Fn(NnError) -> bool + '_ {
        move |e| matches!(&e, NnError::Malformed(m) if m.contains(msg))
    }

    fn file(header: &str, data: &[u8]) -> Vec<u8> {
        let mut out = (header.len() as u64).to_le_bytes().to_vec();
        out.extend_from_slice(header.as_bytes());
        out.extend_from_slice(data);
        out
    }

    fn f32_bytes(v: &[f32]) -> Vec<u8> {
        v.iter().flat_map(|x| x.to_le_bytes()).collect()
    }

    #[test]
    fn reads_f32_tensor_and_metadata() {
        let h = r#"{"__metadata__":{"arch":"x","n":"3"},"w":{"dtype":"F32","shape":[2,2],"data_offsets":[0,16]}}"#;
        let t = Tensors::parse(&file(h, &f32_bytes(&[1.0, -2.0, 0.5, 4.0]))).unwrap();
        assert_eq!(
            t.tensors["w"],
            Tensor {
                shape: vec![2, 2],
                data: vec![1.0, -2.0, 0.5, 4.0]
            }
        );
        assert_eq!(t.metadata["arch"], "x");
        assert_eq!(t.metadata["n"], "3");
    }

    #[test]
    fn reads_f16_tensor_widened() {
        let h = r#"{"b":{"dtype":"F16","shape":[3],"data_offsets":[0,6]}}"#;
        let data: Vec<u8> = [0x3C00u16, 0xC000, 0x3800]
            .iter()
            .flat_map(|b| b.to_le_bytes())
            .collect();
        let t = Tensors::parse(&file(h, &data)).unwrap();
        assert_eq!(t.tensors["b"].data, vec![1.0, -2.0, 0.5]);
    }

    #[test]
    fn scalar_and_empty_tensors() {
        let h = r#"{"s":{"dtype":"F32","shape":[],"data_offsets":[0,4]},"e":{"dtype":"F32","shape":[0,3],"data_offsets":[4,4]}}"#;
        let t = Tensors::parse(&file(h, &f32_bytes(&[7.0]))).unwrap();
        assert_eq!(t.tensors["s"].data, vec![7.0]);
        assert!(t.tensors["e"].data.is_empty());
    }

    #[test]
    fn tensors_may_sit_in_any_order_in_the_buffer() {
        let h = r#"{"a":{"dtype":"F32","shape":[1],"data_offsets":[4,8]},"b":{"dtype":"F32","shape":[1],"data_offsets":[0,4]}}"#;
        let t = Tensors::parse(&file(h, &f32_bytes(&[1.0, 2.0]))).unwrap();
        assert_eq!(t.tensors["a"].data, vec![2.0]);
        assert_eq!(t.tensors["b"].data, vec![1.0]);
    }

    #[test]
    fn header_padding_spaces_are_allowed() {
        let h = r#"{"w":{"dtype":"F32","shape":[1],"data_offsets":[0,4]}}    "#;
        assert!(Tensors::parse(&file(h, &f32_bytes(&[1.0]))).is_ok());
    }

    #[test]
    fn rejects_short_files() {
        assert!(bad("shorter than")(Tensors::parse(&[]).unwrap_err()));
        assert!(bad("shorter than")(Tensors::parse(&[1, 0, 0]).unwrap_err()));
    }

    #[test]
    fn rejects_header_longer_than_file() {
        let mut b = 100u64.to_le_bytes().to_vec();
        b.extend_from_slice(b"{}");
        assert!(bad("header runs past")(Tensors::parse(&b).unwrap_err()));
    }

    #[test]
    fn rejects_huge_header_length_without_allocating() {
        let b = u64::MAX.to_le_bytes();
        assert!(bad("header is larger")(Tensors::parse(&b).unwrap_err()));
    }

    #[test]
    fn rejects_non_json_and_non_object_headers() {
        assert!(bad("not JSON")(
            Tensors::parse(&file("{nope", &[])).unwrap_err()
        ));
        assert!(bad("not an object")(
            Tensors::parse(&file("[1]", &[])).unwrap_err()
        ));
        assert!(bad("not JSON")(
            Tensors::parse(&file("\u{0}", &[])).unwrap_err()
        ));
    }

    #[test]
    fn rejects_bad_entries() {
        let cases = [
            (r#"{"w":1}"#, "entry `w`"),
            (
                r#"{"w":{"dtype":"F64","shape":[1],"data_offsets":[0,8]}}"#,
                "dtype F64",
            ),
            (
                r#"{"w":{"dtype":"F32","shape":[-1],"data_offsets":[0,4]}}"#,
                "shape",
            ),
            (r#"{"w":{"dtype":"F32","shape":[1]}}"#, "data_offsets"),
            (
                r#"{"w":{"dtype":"F32","shape":[1],"data_offsets":[4,0]}}"#,
                "data_offsets",
            ),
            (
                r#"{"w":{"dtype":"F32","shape":[1],"data_offsets":[0,4,8]}}"#,
                "data_offsets",
            ),
            (
                r#"{"w":{"dtype":"F32","shape":[2],"data_offsets":[0,4]}}"#,
                "needs 8 bytes",
            ),
            (
                r#"{"w":{"dtype":"F32","shape":[2],"data_offsets":[0,8]}}"#,
                "runs past",
            ),
            (r#"{"__metadata__":{"k":1}}"#, "metadata"),
            (r#"{"__metadata__":[]}"#, "metadata"),
        ];
        let data = f32_bytes(&[1.0]);
        for (h, msg) in cases {
            let e = Tensors::parse(&file(h, &data)).unwrap_err();
            assert!(bad(msg)(e.clone()), "{h}: {e}");
        }
    }

    #[test]
    fn rejects_overflowing_and_oversized_shapes() {
        let h = r#"{"w":{"dtype":"F32","shape":[4294967296,4294967296],"data_offsets":[0,4]}}"#;
        assert!(bad("too many elements")(
            Tensors::parse(&file(h, &[0; 4])).unwrap_err()
        ));
        let h = r#"{"w":{"dtype":"F32","shape":[16777217],"data_offsets":[0,4]}}"#;
        assert!(bad("too many elements")(
            Tensors::parse(&file(h, &[0; 4])).unwrap_err()
        ));
    }

    #[test]
    fn encode_round_trips() {
        let mut t = Tensors::default();
        t.metadata.insert("arch".into(), "tone-cnn-v1".into());
        t.tensors.insert(
            "a".into(),
            Tensor {
                shape: vec![2, 1],
                data: vec![1.5, -0.25],
            },
        );
        t.tensors.insert(
            "b".into(),
            Tensor {
                shape: vec![],
                data: vec![3.0],
            },
        );
        t.tensors.insert(
            "c".into(),
            Tensor {
                shape: vec![0],
                data: vec![],
            },
        );
        let bytes = t.encode_f32();
        assert_eq!(Tensors::parse(&bytes).unwrap(), t);
    }

    #[test]
    fn encode_is_deterministic() {
        let mut t = Tensors::default();
        t.tensors.insert(
            "z".into(),
            Tensor {
                shape: vec![1],
                data: vec![1.0],
            },
        );
        t.tensors.insert(
            "a".into(),
            Tensor {
                shape: vec![1],
                data: vec![2.0],
            },
        );
        assert_eq!(t.encode_f32(), t.clone().encode_f32());
    }
}
