//! The compiler's `Problem` as a constraint-theory-core `ConstraintProblem`, for its other solvers and its analysis.

use constraint_theory_core::csp::{Constraint, ConstraintProblem, Variable};
use pchi_constraint_compiler::analyze::Problem;

/// `[x, allowed, x, allowed, ...]`: some `x` is in its set of allowed values, which is a bit mask.
///
/// A check there is a bare `fn` that captures nothing, so each mask is passed in as a variable with a single value.
fn any_allowed(v: &[i64]) -> bool {
    v.chunks(2).any(|t| t[1] >> t[0] & 1 == 1)
}

/// The variables of `p` come first and in the same order. `None` if one of them has more than 63 values.
pub fn to_constraint_theory(p: &Problem) -> Option<ConstraintProblem> {
    if p.variables.iter().any(|v| v.1 > 63) {
        return None;
    }
    let mut vars: Vec<_> = p.variables.iter().map(|(path, n)| Variable::new(path, (0..*n as i64).collect())).collect();
    let mut constraints = Vec::new();
    for clause in &p.clauses {
        let mut nary = Vec::new();
        for (x, ok) in clause {
            let mask = ok.iter().enumerate().fold(0i64, |m, (i, k)| m | (*k as i64) << i);
            nary.extend([*x, vars.len()]);
            vars.push(Variable::new("allowed", vec![mask]));
        }
        constraints.push(Constraint::Nary { vars: nary, check: any_allowed, desc: "clause" });
    }
    Some(ConstraintProblem::new(vars, constraints))
}

/// Runs the Rust example in the guide to the original tools.
#[cfg(doctest)]
#[doc = include_str!("../../../docs/original-tools.md")]
struct OriginalTools;
