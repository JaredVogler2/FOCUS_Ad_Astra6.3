//! Exact first-use dictionary for a single V2 canonical byte block.
//! Compression, framing, verification and promotion remain Python-owned.
use pyo3::{prelude::*, types::PyBytes};
use std::collections::HashMap;

const BLOCK: usize = 96 << 20;
fn hex(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        _ => None,
    }
}

fn digest(key: &[u8]) -> Option<[u8; 32]> {
    let mut bytes = [0; 32];
    for (i, pair) in key.as_chunks::<2>().0.iter().enumerate() {
        bytes[i] = (hex(pair[0])? << 4) | hex(pair[1])?;
    }
    Some(bytes)
}

type Tokens<'a> = (Bound<'a, PyBytes>, Bound<'a, PyBytes>);
#[pyfunction]
pub fn digest_tokens<'py>(py: Python<'py>, raw: &[u8]) -> Option<Tokens<'py>> {
    if raw.len() > BLOCK {
        return None;
    }
    let mut dictionary = Vec::new();
    let mut tokens = Vec::with_capacity(raw.len());
    let mut ids = HashMap::new();
    let mut start = 0;
    let mut at = 0;
    while at + 65 <= raw.len() {
        let Some(ahead) = memchr::memchr2(b'"', b'-', &raw[at..raw.len() - 64]) else {
            break;
        };
        at += ahead + 1;
        if let Some(key) = digest(&raw[at..at + 64]) {
            let index = ids.entry(key).or_insert_with(|| {
                let i = (dictionary.len() / 32) as u32;
                dictionary.extend_from_slice(&key);
                i.to_le_bytes()
            });
            tokens.extend_from_slice(&raw[start..at]);
            tokens.push(0xff);
            tokens.extend_from_slice(&index[..3]);
            at += 64;
            start = at;
        }
    }
    tokens.extend_from_slice(&raw[start..]);
    drop(ids);
    Some((PyBytes::new(py, &dictionary), PyBytes::new(py, &tokens)))
}
