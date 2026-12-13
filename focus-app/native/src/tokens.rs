//! Exact first-use dictionary for a single resolved V2 or V3 canonical block.
//! Compression, framing, outer checks and promotion remain Python-owned.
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

fn mismatch() -> PyErr {
    pyo3::exceptions::PyValueError::new_err("SNAPSHOT_REBUILD_MISMATCH")
}

// Every expansion consists solely of lowercase hex, preceded by a literal
// prefix. No other digest can start inside it or span that prefix. Therefore
// exact retokenization requires checking only the untouched literal regions.
fn verify_literal(raw: &[u8]) -> PyResult<()> {
    let mut at = 0;
    while at + 65 <= raw.len() {
        let Some(ahead) = memchr::memchr2(b'"', b'-', &raw[at..raw.len() - 64]) else {
            break;
        };
        at += ahead + 1;
        if digest(&raw[at..at + 64]).is_some() {
            return Err(mismatch());
        }
    }
    Ok(())
}

fn expand(
    keys: &[[u8; 32]],
    stream: &[u8],
    mut remaining: usize,
    mut out: &mut [u8],
) -> PyResult<()> {
    let mut unique = std::collections::HashSet::with_capacity(keys.len());
    let mut at = 0;
    while let Some(ahead) = memchr::memchr(0xff, &stream[at..]) {
        let hit = at + ahead;
        let literal = &stream[at..hit];
        if remaining == 0 || !matches!(literal.last().copied(), Some(b'"' | b'-')) {
            return Err(mismatch());
        }
        let token = stream.get(hit..hit + 4).ok_or_else(mismatch)?;
        let ordinal = u32::from_le_bytes([token[1], token[2], token[3], 0]) as usize;
        let key = keys.get(ordinal).ok_or_else(mismatch)?;
        if ordinal > unique.len() || (ordinal == unique.len() && !unique.insert(key)) {
            return Err(mismatch());
        }
        verify_literal(literal)?;
        // The output length invariant is unconsumed input + 60 * remaining.
        // A full four-byte token and positive remaining guarantee room here.
        out[..ahead].copy_from_slice(literal);
        let (encoded, tail) = out[ahead..].split_at_mut(64);
        const HEX: &[u8; 16] = b"0123456789abcdef";
        for (pair, byte) in encoded.as_chunks_mut::<2>().0.iter_mut().zip(key) {
            pair[0] = HEX[(byte >> 4) as usize];
            pair[1] = HEX[(byte & 15) as usize];
        }
        out = tail;
        at = hit + 4;
        remaining -= 1;
    }
    if remaining != 0 || unique.len() != keys.len() || stream.len() - at != out.len() {
        return Err(mismatch());
    }
    verify_literal(&stream[at..])?;
    out.copy_from_slice(&stream[at..]);
    Ok(())
}

/// Isolated trial for one decompressed block with its resolved local dictionary.
/// Unsupported ABI types return None. Corrupt bytes must never trigger fallback.
/// Python retains shape, offsets, compression, SHA and cross-frame verification.
#[pyfunction]
pub fn restore_digest_tokens<'py>(
    dictionary: &Bound<'py, PyAny>,
    stream: &Bound<'py, PyAny>,
    expected: &Bound<'py, PyAny>,
) -> PyResult<Option<Bound<'py, PyBytes>>> {
    let (Ok(dictionary), Ok(stream), Ok(expected)) = (
        dictionary.cast_exact::<PyBytes>(),
        stream.cast_exact::<PyBytes>(),
        expected.cast_exact::<pyo3::types::PyInt>(),
    ) else {
        return Ok(None);
    };
    let limit = || pyo3::exceptions::PyValueError::new_err("PAYLOAD_TOO_LARGE");
    let size: usize = expected.extract().map_err(|_| limit())?;
    if size > BLOCK
        || dictionary.as_bytes().len() > (BLOCK / 65) * 32
        || stream.as_bytes().len() > BLOCK
    {
        return Err(limit());
    }
    let (keys, residue) = dictionary.as_bytes().as_chunks::<32>();
    let growth = size
        .checked_sub(stream.as_bytes().len())
        .ok_or_else(mismatch)?;
    let refs = growth / 60;
    if size == 0
        || !residue.is_empty()
        || !growth.is_multiple_of(60)
        || refs > size / 65
        || keys.len() > refs
        || keys.is_empty() != (refs == 0)
    {
        return Err(mismatch());
    }
    if refs == 0 {
        if memchr::memchr(0xff, stream.as_bytes()).is_some() {
            return Err(mismatch());
        }
        verify_literal(stream.as_bytes())?;
        return Ok(Some(stream.clone()));
    }
    PyBytes::new_with(stream.py(), size, |out| {
        expand(keys, stream.as_bytes(), refs, out)
    })
    .map(Some)
}
