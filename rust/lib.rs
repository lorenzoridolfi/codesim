//! Expose Oxc parsing and ordered tree distances to codesim.

mod ecmascript;

use std::time::Instant;

use apted::{APTED, CostModel, Node};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

type Columns = (Vec<i32>, Vec<i32>, Vec<i32>, Vec<i32>);
type Mapping = Vec<(Option<i32>, Option<i32>)>;

#[derive(Debug)]
struct Label {
    kind: i32,
    value: i32,
    spelling: i32,
}

/// Decode a node and its parent after checking the column lengths.
fn read_node(columns: &Columns, i: usize, side: &str) -> PyResult<(usize, Node<Label>)> {
    let (kinds, values, spellings, parents) = columns;
    let label = Label {
        kind: kinds[i],
        value: values[i],
        spelling: spellings[i],
    };
    if label.kind < 0 || label.value < -1 || label.spelling < -1 {
        return Err(PyValueError::new_err(format!(
            "tree {side}: invalid label at node {i}"
        )));
    }
    let parent = parents[i];
    let size = parents.len();
    let target = match usize::try_from(parent) {
        Ok(p) if i < p && p < size => p,
        Err(_) if parent == -1 && i == size - 1 => size,
        _ => {
            return Err(PyValueError::new_err(format!(
                "tree {side}: invalid parent {parent} at node {i}"
            )));
        }
    };
    Ok((target, Node::new(label)))
}

/// Assemble ordered subtrees from contiguous postorder ranges.
fn tree(columns: Columns, side: &str) -> PyResult<Node<Label>> {
    let (kinds, values, spellings, parents) = &columns;
    let size = kinds.len();
    if size == 0 {
        return Err(PyValueError::new_err(format!("tree {side} is empty")));
    }
    if [values.len(), spellings.len(), parents.len()] != [size; 3] {
        return Err(PyValueError::new_err(format!(
            "tree {side}: kind, value, spelling and parent lengths must match"
        )));
    }
    let mut forest: Vec<(usize, Node<Label>)> = Vec::with_capacity(size);
    for i in 0..size {
        let (target, mut node) = read_node(&columns, i, side)?;
        let children = forest
            .iter()
            .rev()
            .take_while(|(parent, _)| *parent == i)
            .count();
        let first = forest.len() - children;
        if first > 0 && forest[first - 1].0 < target {
            return Err(PyValueError::new_err(format!(
                "tree {side}: parent at node {i} violates postorder"
            )));
        }
        for (_, child) in forest.drain(first..) {
            node.add_child(child);
        }
        forest.push((target, node));
    }
    Ok(forest.pop().expect("a nonempty tree ends with its root").1)
}

#[derive(Debug, Clone, Copy)]
struct Costs {
    unit: f32,
    spelling: f32,
}

impl Costs {
    /// Scale the shortest decimal representation to exactly representable integers.
    fn new(weight: f64, nodes: usize) -> PyResult<Self> {
        if !(0.0..=1.0).contains(&weight) {
            return Err(PyValueError::new_err("name_weight must be between 0 and 1"));
        }
        let precision = || {
            PyValueError::new_err(format!(
                "name_weight={weight} exceeds exact Rust cost precision for {nodes} nodes; use ted.engine=python"
            ))
        };
        let decimal = weight.to_string();
        let (mut numerator, mut denominator) = if let Some((_, digits)) = decimal.split_once('.') {
            let places = u32::try_from(digits.len()).map_err(|_| precision())?;
            let scale = 10_u128.checked_pow(places).ok_or_else(precision)?;
            (digits.parse::<u128>().map_err(|_| precision())?, scale)
        } else {
            (u128::from(weight == 1.0), 1)
        };
        for factor in [2, 5] {
            while denominator % factor == 0 && numerator % factor == 0 {
                denominator /= factor;
                numerator /= factor;
            }
        }
        // Deleting and inserting every node bounds the edit costs. All integers
        // through 2^24 are exactly representable in the crate's f32 tables.
        let budget = (1_usize << f32::MANTISSA_DIGITS) / nodes;
        if denominator > budget as u128 {
            return Err(precision());
        }
        Ok(Self {
            unit: denominator as f32,
            spelling: numerator as f32,
        })
    }
}

impl CostModel<Label> for Costs {
    fn del(&self, _: &Node<Label>) -> f32 {
        self.unit
    }

    fn ins(&self, _: &Node<Label>) -> f32 {
        self.unit
    }

    fn ren(&self, a: &Node<Label>, b: &Node<Label>) -> f32 {
        let (a, b) = (a.node_data(), b.node_data());
        if a.kind != b.kind {
            return self.unit;
        }
        let spelling = if a.spelling >= 0 && b.spelling >= 0 {
            self.spelling
        } else {
            0.0
        };
        let name_cost = if a.spelling == b.spelling {
            0.0
        } else {
            spelling
        };
        let value_cost = if a.value == b.value {
            0.0
        } else {
            self.unit - spelling
        };
        name_cost + value_cost
    }
}

#[derive(Debug)]
struct ResultData {
    cost: f64,
    mapping: Mapping,
    mapping_seconds: Option<f64>,
}

/// Recover an edit mapping only when the normalized cost qualifies for publication.
fn compute(a: Columns, b: Columns, weight: f64, limit: Option<(u32, f64)>) -> PyResult<ResultData> {
    let count =
        a.0.len()
            .checked_add(b.0.len())
            .ok_or_else(|| PyValueError::new_err("tree sizes overflow"))?;
    let left = tree(a, "a")?;
    let right = tree(b, "b")?;
    let costs = Costs::new(weight, count)?;
    let mut apted = APTED::new(costs);
    let raw = apted
        .try_compute_edit_distance(&left, &right)
        .map_err(|error| PyValueError::new_err(format!("Rust APTED distance: {error}")))?;
    let cost = f64::from(raw) / f64::from(costs.unit);
    let mut result = ResultData {
        cost,
        mapping: Vec::new(),
        mapping_seconds: None,
    };
    if limit.is_some_and(|(size, threshold)| cost / f64::from(size) <= threshold) {
        let start = Instant::now();
        let pairs = apted
            .try_compute_edit_mapping()
            .map_err(|error| PyValueError::new_err(format!("Rust APTED mapping: {error}")))?;
        result.mapping = pairs
            .into_iter()
            .map(|[x, y]| ((x != 0).then_some(x - 1), (y != 0).then_some(y - 1)))
            .collect();
        result.mapping_seconds = Some(start.elapsed().as_secs_f64());
    }
    Ok(result)
}

/// Return the raw edit cost without reconstructing the mapping.
#[pyfunction]
fn distance(py: Python<'_>, a: Columns, b: Columns, weight: f64) -> PyResult<f64> {
    py.detach(|| compute(a, b, weight, None))
        .map(|result| result.cost)
}

/// Return the raw cost and zero-based postorder pairs, using None for missing nodes.
#[pyfunction]
fn distance_with_mapping(
    py: Python<'_>,
    a: Columns,
    b: Columns,
    weight: f64,
) -> PyResult<(f64, Mapping)> {
    let result = py.detach(|| compute(a, b, weight, Some((1, f64::INFINITY))))?;
    Ok((result.cost, result.mapping))
}

/// Share a single APTED computation between thresholding, explanation and profiling.
#[pyfunction]
fn measure(
    py: Python<'_>,
    a: Columns,
    b: Columns,
    weight: f64,
    size: u32,
    threshold: f64,
) -> PyResult<(f64, Mapping, Option<f64>)> {
    if size == 0 {
        return Err(PyValueError::new_err("normalization size must be positive"));
    }
    let result = py.detach(|| compute(a, b, weight, Some((size, threshold))))?;
    Ok((result.cost, result.mapping, result.mapping_seconds))
}

/// Expose the native operations as `codesim._ted`.
#[pymodule]
fn _ted(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(ecmascript::parse_ecmascript, module)?)?;
    module.add_function(wrap_pyfunction!(distance, module)?)?;
    module.add_function(wrap_pyfunction!(distance_with_mapping, module)?)?;
    module.add_function(wrap_pyfunction!(measure, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::{Costs, compute};

    /// Accept the last exact integer in an f32 table and reject the next size.
    #[test]
    fn reduces_decimal_weights_before_checking_precision() {
        let costs = Costs::new(0.25, 1 << 22).unwrap();
        assert_eq!((costs.unit, costs.spelling), (4.0, 1.0));
        assert!(Costs::new(0.25, (1 << 22) + 1).is_err());
    }

    /// Keep a missing partner distinct from the first zero-based node.
    #[test]
    fn maps_an_inserted_sibling_after_a_fractional_rename() {
        let a = (vec![0, 1], vec![2, -1], vec![3, -1], vec![1, -1]);
        let b = (
            vec![0, 4, 1],
            vec![2, -1, -1],
            vec![5, -1, -1],
            vec![2, 2, -1],
        );
        let result = compute(a, b, 0.33, Some((5, 1.0))).unwrap();
        assert_eq!(result.cost, 1.33);
        assert_eq!(
            result.mapping,
            [(Some(0), Some(0)), (None, Some(1)), (Some(1), Some(2))]
        );
    }
}
