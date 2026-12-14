//! Optional accelerators. The Python implementation owns all public behavior.
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyBytes, PyDict, PyInt, PyList, PyString, PyTuple};
use sha2::{Digest, Sha256};
mod fragment;
mod sweep;
mod tokens;
mod window;

const MAX_BYTES: usize = 8 << 20;

fn quoted(out: &mut Vec<u8>, value: &str) -> Option<()> {
    if value.len() > MAX_BYTES.saturating_sub(out.len()) {
        return None;
    }
    serde_json::to_writer(out, value).ok()
}

fn encode(obj: &Bound<'_, PyAny>, out: &mut Vec<u8>, depth: usize) -> Option<()> {
    if depth > 64 || out.len() >= MAX_BYTES {
        return None;
    }
    if obj.is_none() {
        out.extend_from_slice(b"null");
    } else if let Ok(text) = obj.cast_exact::<PyString>() {
        quoted(out, text.to_str().ok()?)?;
    } else if let Ok(flag) = obj.cast_exact::<PyBool>() {
        out.extend_from_slice(if flag.is_true() { b"true" } else { b"false" });
    } else if obj.is_exact_instance_of::<PyInt>() {
        serde_json::to_writer(&mut *out, &obj.extract::<i64>().ok()?).ok()?;
    } else if let Ok(dict) = obj.cast_exact::<PyDict>() {
        if dict.len() > 65536 {
            return None;
        }
        let mut pairs = Vec::with_capacity(dict.len());
        for (key, value) in dict.iter() {
            key.cast_exact::<PyString>().ok()?;
            pairs.push((key, value));
        }
        let mut fields = Vec::with_capacity(pairs.len());
        for (key, value) in &pairs {
            fields.push((key.cast_exact::<PyString>().ok()?.to_str().ok()?, value));
        }
        // UTF-8 lexicographic order equals Unicode code point order.
        fields.sort_unstable_by_key(|(k, _)| *k);
        out.push(b'{');
        for (i, (key, value)) in fields.into_iter().enumerate() {
            if i != 0 {
                out.push(b',');
            }
            quoted(out, key)?;
            out.push(b':');
            encode(value, out, depth + 1)?;
        }
        out.push(b'}');
    } else if let Ok(array) = obj.cast_exact::<PyList>() {
        sequence(array.iter(), out, depth)?;
    } else if let Ok(array) = obj.cast_exact::<PyTuple>() {
        sequence(array.iter(), out, depth)?;
    } else {
        return None;
    }
    (out.len() <= MAX_BYTES).then_some(())
}

fn sequence<'py>(
    values: impl Iterator<Item = Bound<'py, PyAny>>,
    out: &mut Vec<u8>,
    depth: usize,
) -> Option<()> {
    out.push(b'[');
    for (i, value) in values.enumerate() {
        if i != 0 {
            out.push(b',');
        }
        encode(&value, out, depth + 1)?;
    }
    out.push(b']');
    Some(())
}

fn encoded(obj: &Bound<'_, PyAny>) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(256);
    encode(obj, &mut out, 0)?;
    Some(out)
}

#[pyfunction]
fn canonical_bytes<'py>(obj: &Bound<'py, PyAny>) -> Option<Bound<'py, PyBytes>> {
    let raw = encoded(obj)?;
    Some(PyBytes::new(obj.py(), &raw))
}

#[pyfunction]
fn content_sha256(obj: &Bound<'_, PyAny>) -> Option<String> {
    Some(format!("{:x}", Sha256::digest(encoded(obj)?)))
}

#[pymodule]
fn focus_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("PROTOCOL", 3)?;
    m.add_class::<window::DigestWindow>()?;
    m.add_function(wrap_pyfunction!(fragment::checked_ascii_group, m)?)?;
    m.add_function(wrap_pyfunction!(sweep::candidate_starts, m)?)?;
    m.add_function(wrap_pyfunction!(tokens::digest_tokens, m)?)?;
    m.add_function(wrap_pyfunction!(tokens::restore_digest_tokens, m)?)?;
    m.add_function(wrap_pyfunction!(canonical_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(content_sha256, m)?)?;
    Ok(())
}
