//! Trial start sweep only. Python owns availability, qualification, final crew
//! selection, transfer and booking. None requires an explicit reference fallback.
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyInt, PyTuple};

const MINUTES: i64 = 4096;
const HEADS: i64 = 1024;
const INTERVALS: usize = 256;
const PAIRS: usize = 32768;
type Ranges = Vec<(i64, i64)>;

fn number(row: &Bound<'_, PyTuple>, i: usize) -> Option<i64> {
    let item = row.get_item(i).ok()?;
    item.cast_exact::<PyInt>().ok()?.extract().ok()
}

fn intervals(value: &Bound<'_, PyAny>, disjoint: bool) -> Option<Ranges> {
    let items = value.cast_exact::<PyTuple>().ok()?;
    if items.len() > INTERVALS {
        return None;
    }
    let mut out = Vec::with_capacity(items.len());
    let mut previous = i64::MIN;
    for pair in items.iter() {
        let row = pair.cast_exact::<PyTuple>().ok()?;
        if row.len() != 2 {
            return None;
        }
        let a = number(row, 0)?;
        let b = number(row, 1)?;
        if a < previous || a >= b {
            return None;
        }
        previous = if disjoint { b } else { a };
        out.push((a, b));
    }
    Some(out)
}

/// Bounds are (first, last inclusive, elapsed, role count, new activation room).
/// Each person supplies (active, free start ranges, whole-credential intervals).
/// Intervals are half-open. Return feasibility before breaks separately so the
/// caller can retain the exact negative-cache semantics of Python's _possible.
#[pyfunction]
pub fn candidate_starts(
    bounds: &Bound<'_, PyAny>,
    regular: &Bound<'_, PyAny>,
    people: &Bound<'_, PyAny>,
) -> Option<(bool, Ranges)> {
    let bounds = bounds.cast_exact::<PyTuple>().ok()?;
    if bounds.len() != 5 {
        return None;
    }
    let first = number(bounds, 0)?;
    let stop = number(bounds, 1)?.checked_add(1)?;
    let elapsed = number(bounds, 2)?;
    let demand = number(bounds, 3)?;
    let room = number(bounds, 4)?;
    let span = stop.checked_sub(first)?;
    let people = people.cast_exact::<PyTuple>().ok()?;
    if !(1..=MINUTES).contains(&span)
        || !(1..=MINUTES).contains(&elapsed)
        || !(1..=HEADS).contains(&demand)
        || !(-HEADS..=HEADS).contains(&room)
        || people.len() > HEADS as usize
    {
        return None;
    }
    let regular = intervals(regular, true)?;
    // Bound both memory and the nested free × credential intersection work.
    let mut events = vec![(0i64, 0i64); span as usize + 1];
    let mut remaining = PAIRS;
    for member in people.iter() {
        let row = member.cast_exact::<PyTuple>().ok()?;
        if row.len() != 3 {
            return None;
        }
        let active = i64::from(row.get_item(0).ok()?.cast_exact::<PyBool>().ok()?.is_true());
        let free = intervals(&row.get_item(1).ok()?, false)?;
        let qualified = intervals(&row.get_item(2).ok()?, false)?;
        remaining = remaining.checked_sub(free.len().max(1) * qualified.len().max(1))?;
        // Alternatives may overlap. A person contributes at most one seat
        // during any minute, and two adjacent holdings never get stitched.
        let mut previous = first;
        for (left, right) in free {
            if left < first || right > stop {
                return None;
            }
            for &(a, b) in &qualified {
                let l = previous.max(left).max(a);
                let r = right.min(b.checked_sub(elapsed - 1)?);
                if l < r {
                    let begin = (l - first) as usize;
                    let end = (r - first) as usize;
                    events[begin].0 += 1;
                    events[begin].1 += active;
                    events[end].0 -= 1;
                    events[end].1 -= active;
                    previous = r;
                }
            }
        }
    }

    let (mut count, mut reuse, mut window) = (0, 0, 0);
    let mut possible = false;
    let mut open = None;
    let mut starts = Vec::new();
    for (offset, (delta, activated)) in events.into_iter().enumerate() {
        let minute = first + offset as i64;
        count += delta;
        reuse += activated;
        while window < regular.len() && regular[window].1 <= minute {
            window += 1;
        }
        let enough = count >= demand && reuse + room >= demand;
        possible |= enough;
        if enough && window < regular.len() && regular[window].0 <= minute {
            open.get_or_insert(minute);
        } else if let Some(begin) = open.take() {
            starts.push((begin, minute));
        }
    }
    Some((possible, starts))
}
