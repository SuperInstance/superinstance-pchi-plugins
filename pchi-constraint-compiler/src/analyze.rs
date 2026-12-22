//! Asks `constraint-theory-core` whether the invariants can all hold at once.
//!
//! The spec becomes a `ConstraintProblem`: each state path is a variable whose domain is its finite set of regions
//! (see `spec::regions`), each clause of each invariant is a constraint. Its checks are bare `fn` pointers that capture
//! nothing, so a threshold is passed in as a variable with a single value.

use crate::expr::Op;
use crate::spec::{holds, regions, Action, Item, Spec, Type, Value, ENTERING};
use anyhow::{bail, Result};
use constraint_theory_core::backtracking::solve_bt_fc;
use constraint_theory_core::csp::{Constraint, ConstraintProblem, Variable};
use std::collections::HashMap;

/// Beyond this many combinations in one connected group, say "not checked" rather than hang.
const MAX_COMBINATIONS: u128 = 3_000_000;

const OPS: [Op; 6] = [Op::Eq, Op::Ne, Op::Lt, Op::Le, Op::Gt, Op::Ge];
fn int_op(op: i64, a: i64, b: i64) -> bool {
    match OPS[op as usize] {
        Op::Eq => a == b,
        Op::Ne => a != b,
        Op::Lt => a < b,
        Op::Le => a <= b,
        Op::Gt => a > b,
        Op::Ge => a >= b,
    }
}
fn binary(op: Op) -> fn(i64, i64) -> bool {
    match op {
        Op::Eq => |a, b| a == b,
        Op::Ne => |a, b| a != b,
        Op::Lt => |a, b| a < b,
        Op::Le => |a, b| a <= b,
        Op::Gt => |a, b| a > b,
        Op::Ge => |a, b| a >= b,
    }
}
/// `[x, op, c, x, op, c, ...]`: at least one comparison holds.
fn any_holds(v: &[i64]) -> bool {
    v.chunks(3).any(|t| int_op(t[1], t[0], t[2]))
}

/// Build the problem "none of these fires". `fixed` pins one variable to a value.
pub fn problem(spec: &Spec, items: &[&Item], fixed: Option<(usize, &Value)>) -> ConstraintProblem {
    let mut vars = Vec::new();
    let mut constraints = Vec::new();
    let mut index: HashMap<usize, (usize, Vec<Value>)> = HashMap::new();
    let atoms = || items.iter().flat_map(|i| i.fires_when.iter().flatten());
    for (v, var) in spec.vars.iter().enumerate() {
        let used = atoms().filter(|a| a.var == v).map(|a| &a.value).chain(fixed.iter().filter(|f| f.0 == v).map(|f| f.1));
        if atoms().any(|a| a.var == v) || fixed.is_some_and(|f| f.0 == v) {
            let r = regions(var, used);
            let domain = match fixed.filter(|f| f.0 == v) {
                Some((_, want)) => vec![r.iter().position(|x| x == want).unwrap() as i64],
                None => (0..r.len() as i64).collect(),
            };
            index.insert(v, (vars.len(), r));
            vars.push(Variable::new(&var.path, domain));
        }
    }
    for item in items {
        for conj in &item.fires_when {
            // not (a and b) == (not a) or (not b)
            let mut nary = Vec::new();
            for a in conj {
                let (x, r) = &index[&a.var];
                let c = r.iter().position(|v| holds(v, Op::Eq, &a.value)).unwrap() as i64;
                vars.push(Variable::new("const", vec![c]));
                nary.push((*x, a.op.negate(), vars.len() - 1));
            }
            if let [(x, op, c)] = nary[..] {
                constraints.push(Constraint::Binary { a: x, b: c, check: binary(op), desc: op.symbol() });
            } else {
                let flat = nary.iter().flat_map(|(x, op, c)| {
                    vars.push(Variable::new("op", vec![OPS.iter().position(|o| o == op).unwrap() as i64]));
                    [*x, vars.len() - 1, *c]
                });
                let flat = flat.collect();
                constraints.push(Constraint::Nary { vars: flat, check: any_holds, desc: "clause" });
            }
        }
    }
    ConstraintProblem::new(vars, constraints)
}

/// Can all of `items` hold together? `None` if there are too many combinations to be sure.
fn satisfiable(spec: &Spec, items: &[&Item], fixed: Option<(usize, &Value)>) -> Option<bool> {
    // Invariants that share no variable are independent, so each connected group is solved on its own.
    let mut groups: Vec<(Vec<usize>, Vec<&Item>)> = Vec::new();
    for item in items {
        let mut vs: Vec<usize> = item.fires_when.iter().flatten().map(|a| a.var).filter(|v| fixed.is_none_or(|f| f.0 != *v)).collect();
        let mut members = vec![*item];
        groups.retain_mut(|(gv, gi)| {
            let touches = gv.iter().any(|v| vs.contains(v));
            if touches {
                vs.append(gv);
                members.append(gi);
            }
            !touches
        });
        groups.push((vs, members));
    }
    let mut sure = true;
    for (_, members) in groups {
        let p = problem(spec, &members, fixed);
        let size: u128 = p.variables.iter().map(|v| v.domain.len() as u128).fold(1, u128::saturating_mul);
        if size > MAX_COMBINATIONS {
            sure = false;
        } else if solve_bt_fc(&p).is_none() {
            return Some(false);
        }
    }
    sure.then_some(true)
}

/// Shrink a contradictory set to one where every member is needed.
fn core<'a>(spec: &Spec, items: &[&'a Item], fixed: Option<(usize, &Value)>) -> Vec<&'a Item> {
    let mut keep = items.to_vec();
    let mut i = 0;
    while i < keep.len() {
        let mut without = keep.clone();
        without.remove(i);
        if satisfiable(spec, &without, fixed) == Some(false) {
            keep = without;
        } else {
            i += 1;
        }
    }
    keep
}

/// Errors make the rules useless or unsafe to load; the returned strings are warnings.
pub fn analyze(spec: &Spec) -> Result<Vec<String>> {
    let mut warnings = Vec::new();
    let ids = |v: &[&Item]| v.iter().map(|i| format!("`{}`", i.id)).collect::<Vec<_>>().join(", ");
    let denies: Vec<&Item> = spec.items.iter().filter(|i| matches!(i.action, Action::Deny(_))).collect();
    let unsure = |what: &str| format!("{what}: too many combinations to prove the invariants can all hold; not checked");

    for i in &spec.items {
        if i.fires_when.is_empty() {
            warnings.push(format!("`{}` can never fire, so it compiles to no rule", i.id));
        }
        if i.fires_when.iter().any(Vec::is_empty) {
            bail!("`{}` always fires, whatever the state", i.id);
        }
    }
    let ordinary: Vec<&Item> = denies.iter().filter(|i| !i.transition).copied().collect();
    match satisfiable(spec, &ordinary, None) {
        Some(false) => bail!("no state satisfies these invariants together, so every message would be denied: {}", ids(&core(spec, &ordinary, None))),
        None => warnings.push(unsure("all states")),
        _ => {}
    }
    if let Some(e) = spec.vars.iter().position(|v| v.path == ENTERING) {
        let Type::Enum { values, .. } = &spec.vars[e].ty else { unreachable!() };
        for s in values {
            let v = Value::Str(s.clone());
            match satisfiable(spec, &denies, Some((e, &v))) {
                Some(false) => bail!("the show could never enter {s}: no state satisfies {}", ids(&core(spec, &denies, Some((e, &v))))),
                None => warnings.push(unsure(&format!("entering {s}"))),
                _ => {}
            }
        }
    }

    // How the conductor treats what this compiles to, where that is not what a reader would assume.
    for i in spec.items.iter().filter(|i| !i.transition && !i.fires_when.is_empty()) {
        let paths = || i.fires_when.iter().flatten().map(|a| spec.vars[a.var].path.as_str());
        if paths().any(|p| p.starts_with("readiness.") || p.starts_with("show.")) {
            warnings.push(format!("`{}` reads show state but not {ENTERING}: PCHI does not evaluate rules on show_state messages, so it is only checked when some other message arrives", i.id));
        }
    }
    if spec.harmony != 1e-12 {
        warnings.push("harmony is parsed by primeswarm-pchi but not used: the conductor always runs at 1e-12".into());
    }
    Ok(warnings)
}
