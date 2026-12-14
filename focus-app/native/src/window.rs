//! Optional decoder for the shared V3 dictionary. The encoder remains in
//! Python. Each reader owns one private fixed-size table for one document.
use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyBytes, PyInt},
};

const SLOTS: usize = 1 << 22;
const MAX_KEYS: usize = (96 << 20) / 65;
type Key = [u8; 32];
// Absence is distinct from an all-zero digest. Keep the same 132 MiB ceiling
// as the Python table, including the presence byte.
const _: () = assert!(size_of::<Option<Key>>() == 33);

fn mismatch() -> PyErr {
    PyValueError::new_err("SNAPSHOT_REBUILD_MISMATCH")
}

#[pyclass(module = "focus_native")]
pub struct DigestWindow {
    cells: Vec<Option<Key>>,
}

#[pymethods]
impl DigestWindow {
    #[new]
    fn new() -> Self {
        Self { cells: Vec::new() }
    }

    fn unpack<'py>(
        &mut self,
        data: &Bound<'py, PyAny>,
        capacity: &Bound<'py, PyAny>,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let raw = data
            .cast_exact::<PyBytes>()
            .map_err(|_| mismatch())?
            .as_bytes();
        let limit = capacity
            .cast_exact::<PyInt>()
            .map_err(|_| mismatch())?
            .extract::<usize>()
            .map_err(|_| mismatch())?;
        if limit > MAX_KEYS || raw.len() > 33 * limit {
            return Err(mismatch());
        }
        // Charge every entry before allocating a single exact-size output.
        // A reference is exactly three bytes with high bits 10.
        let mut count = 0;
        let mut remaining = raw;
        while let Some(&tag) = remaining.first() {
            let size = match tag {
                0 => 33,
                0x80..=0xbf => 3,
                _ => return Err(mismatch()),
            };
            count += 1;
            if count > limit {
                return Err(mismatch());
            }
            remaining = remaining.get(size..).ok_or_else(mismatch)?;
        }
        PyBytes::new_with(data.py(), count * 32, |out| {
            let mut tail = raw;
            for row in out.as_chunks_mut::<32>().0 {
                if tail[0] == 0 {
                    let key: Key = tail[1..33].try_into().map_err(|_| mismatch())?;
                    let index = u32::from_be_bytes([0, key[0], key[1], key[2]]) >> 2;
                    if self.cells.is_empty() {
                        self.cells = vec![None; SLOTS];
                    }
                    let cell = &mut self.cells[index as usize];
                    if cell.as_ref() == Some(&key) {
                        return Err(mismatch()); // a reference was mandatory
                    }
                    *cell = Some(key); // replace a prefix collision
                    *row = key;
                    tail = &tail[33..];
                } else {
                    let index = u32::from_be_bytes([0, tail[0] & 0x3f, tail[1], tail[2]]);
                    *row = self
                        .cells
                        .get(index as usize)
                        .copied()
                        .flatten()
                        .ok_or_else(mismatch)?;
                    tail = &tail[3..];
                }
            }
            Ok(())
        })
    }
}
