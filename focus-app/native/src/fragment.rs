//! Isolated experiment for discarded dense snapshot rows. Accept exactly a
//! small grammar whose sole possible JSON encoding is the input itself.
//! Return a prefix of complete entries or decline without consuming input.
use pyo3::{
    prelude::*,
    types::{PyBool, PyInt, PyString},
};

const MAX_DEPTH: usize = 16;
const MAX_PIECE: usize = 1 << 20;
const MAX_ROWS: usize = 256;

struct Fragment<'a> {
    bytes: &'a [u8],
    at: usize,
}

impl<'a> Fragment<'a> {
    fn next(&self) -> Option<u8> {
        self.bytes.get(self.at).copied()
    }

    fn consume(&mut self, token: u8) -> Option<()> {
        (self.next()? == token).then_some(())?;
        self.at += 1;
        Some(())
    }

    // No escapes, controls or Unicode. Lexicographic order of these
    // unescaped ASCII key slices is exactly Python string order.
    fn text(&mut self) -> Option<&'a [u8]> {
        self.consume(b'"')?;
        let start = self.at;
        let tail = &self.bytes[start..];
        let len = memchr::memchr(b'"', tail)?;
        let key = &tail[..len];
        if key.iter().any(|&b| b < 32 || b == b'\\' || b >= 127) {
            return None;
        }
        self.at += len + 1;
        Some(key)
    }

    fn key(&mut self, prev: Option<&[u8]>) -> Option<&'a [u8]> {
        let key = self.text()?;
        if prev.is_some_and(|p| p >= key) {
            return None;
        }
        self.consume(b':')?;
        Some(key)
    }

    fn literal(&mut self, word: &[u8]) -> Option<()> {
        if !self.bytes[self.at..].starts_with(word) {
            return None;
        }
        self.at += word.len();
        Some(())
    }

    fn integer(&mut self) -> Option<()> {
        if self.next()? == b'0' {
            self.at += 1;
            return Some(());
        }
        if self.next()? == b'-' {
            self.at += 1;
        }
        if !matches!(self.next()?, b'1'..=b'9') {
            return None;
        }
        let start = self.at;
        while self.next()?.is_ascii_digit() {
            self.at += 1;
            if self.at - start > 18 {
                return None;
            }
        }
        Some(())
    }

    fn value(&mut self, depth: usize) -> Option<()> {
        if depth > MAX_DEPTH {
            return None;
        }
        match self.next()? {
            b'"' => self.text().map(|_| ()),
            b't' => self.literal(b"true"),
            b'f' => self.literal(b"false"),
            b'n' => self.literal(b"null"),
            b'-' | b'0'..=b'9' => self.integer(),
            opening @ (b'{' | b'[') => {
                let object = opening == b'{';
                let close = if object { b'}' } else { b']' };
                self.at += 1;
                let mut prev = None;
                if self.next()? != close {
                    loop {
                        if object {
                            prev = Some(self.key(prev)?);
                        }
                        self.value(depth + 1)?;
                        if self.next()? == close {
                            break;
                        }
                        self.consume(b',')?;
                    }
                }
                self.consume(close)
            }
            _ => None,
        }
    }

    fn entry(
        &mut self,
        mapping: bool,
        prev: Option<&[u8]>,
        width: usize,
    ) -> Option<(Option<&'a [u8]>, u8)> {
        let key = if mapping {
            let start = self.at;
            let key = self.key(prev)?;
            // The input reader checks the quoted key and value separately.
            if self.at - start - 1 > width {
                return None;
            }
            Some(key)
        } else {
            None
        };
        let start = self.at;
        self.value(0)?;
        let end = self.next()?;
        if self.at - start > width || (end != b',' && end != if mapping { b'}' } else { b']' }) {
            return None;
        }
        Some((key, end))
    }
}

fn number(value: &Bound<'_, PyAny>) -> Option<usize> {
    value.cast_exact::<PyInt>().ok()?.extract().ok()
}

/// Index of the untouched separator, complete entry count, end of first
/// quoted key, and start/end of last quoted key (key positions zero for arrays).
#[pyfunction]
pub fn checked_ascii_group(
    data: &Bound<'_, PyAny>,
    start: &Bound<'_, PyAny>,
    mapping: &Bound<'_, PyAny>,
    rows: &Bound<'_, PyAny>,
    width: &Bound<'_, PyAny>,
) -> Option<(usize, usize, usize, usize, usize)> {
    let input = data.cast_exact::<PyString>().ok()?;
    if input.len().ok()? > MAX_PIECE {
        return None;
    }
    let bytes = input.to_str().ok()?.as_bytes();
    if !bytes.is_ascii() {
        return None;
    }
    let at = number(start)?;
    let mapping = mapping.cast_exact::<PyBool>().ok()?.is_true();
    let rows = number(rows)?;
    let width = number(width)?;
    if rows > MAX_ROWS || width > super::MAX_BYTES {
        return None;
    }
    let mut cursor = Fragment { bytes, at };
    let mut previous = None;
    let mut result = None;
    let mut first_end = 0;
    for count in 1..=rows {
        let begin = cursor.at;
        let Some((key, end)) = cursor.entry(mapping, previous, width) else {
            break;
        };
        previous = key;
        let (left, right) = if let Some(k) = key {
            let right = begin + k.len() + 2;
            if count == 1 {
                first_end = right;
            }
            (begin, right)
        } else {
            (0, 0)
        };
        result = Some((cursor.at, count, first_end, left, right));
        if end != b',' {
            break;
        }
        cursor.at += 1;
    }
    result
}
