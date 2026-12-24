//! Can the invariants all hold at once?
//!
//! Each state path is a variable with a finite set of regions (see `spec::regions`), and each clause of each invariant
//! says that at least one of a few variables lies in a certain set of them. `solve` looks for a state that satisfies
//! every clause. `interop/constraint-theory` checks it against constraint-theory-core and hands problems over to it.

use crate::spec::{holds, regions, Action, Item, Spec, Type, Value, ENTERING};
use anyhow::{bail, Result};
use std::collections::HashMap;

/// Beyond this many combinations in one connected group, say "not checked" rather than hang.
const MAX_COMBINATIONS: u128 = 3_000_000;

/// A variable, and for each value of its domain whether that makes the clause true.
pub type Literal = (usize, Vec<bool>);

/// Give every variable one value of its domain so that in each clause at least one literal is true.
#[derive(Debug, Default)]
pub struct Problem {
    /// The path of each variable and how many values it can take.
    pub variables: Vec<(String, usize)>,
    pub clauses: Vec<Vec<Literal>>,
}

impl Problem {
    pub fn combinations(&self) -> u128 {
        self.variables.iter().map(|v| v.1 as u128).fold(1, u128::saturating_mul)
    }

    pub fn is_satisfied(&self, values: &[usize]) -> bool {
        self.clauses.iter().all(|c| c.iter().any(|(v, ok)| ok[values[*v]]))
    }

    /// One solution, or `None` if there is none. Complete: it only skips what the clauses rule out.
    pub fn solve(&self) -> Option<Vec<usize>> {
        self.search(self.variables.iter().map(|v| vec![true; v.1]).collect())
    }

    /// `open[v][x]`: variable `v` may still take value `x`.
    fn search(&self, mut open: Vec<Vec<bool>>) -> Option<Vec<usize>> {
        // A clause with one literal left that can be true needs that literal. Repeat until nothing changes.
        loop {
            let mut changed = false;
            for clause in &self.clauses {
                let mut possible = clause.iter().filter(|(v, ok)| open[*v].iter().zip(ok).any(|(o, k)| *o && *k));
                let (v, ok) = possible.next()?;
                if possible.next().is_none() {
                    for (o, k) in open[*v].iter_mut().zip(ok) {
                        changed |= *o && !k;
                        *o &= k;
                    }
                }
            }
            if !changed {
                break;
            }
        }
        let left = |v: usize| open[v].iter().filter(|o| **o).count();
        // The variable with the fewest values left goes first: a wrong turn shows sooner.
        let Some(v) = (0..open.len()).filter(|&v| left(v) != 1).min_by_key(|&v| left(v)) else {
            return Some(open.iter().map(|o| o.iter().position(|x| *x).unwrap()).collect());
        };
        (0..open[v].len()).filter(|&x| open[v][x]).find_map(|x| {
            let mut next = open.clone();
            next[v] = (0..open[v].len()).map(|y| y == x).collect();
            self.search(next)
        })
    }
}

/// Build the problem "none of these fires". `fixed` pins one variable to a value.
pub fn problem(spec: &Spec, items: &[&Item], fixed: Option<(usize, &Value)>) -> Problem {
    let mut p = Problem::default();
    let mut index: HashMap<usize, (usize, Vec<Value>)> = HashMap::new();
    let atoms = || items.iter().flat_map(|i| i.fires_when.iter().flatten());
    for (v, var) in spec.vars.iter().enumerate() {
        let used = atoms().filter(|a| a.var == v).map(|a| &a.value).chain(fixed.iter().filter(|f| f.0 == v).map(|f| f.1));
        if atoms().any(|a| a.var == v) || fixed.is_some_and(|f| f.0 == v) {
            let mut r = regions(var, used);
            if let Some((_, want)) = fixed.filter(|f| f.0 == v) {
                r.retain(|x| x == want);
            }
            index.insert(v, (p.variables.len(), r.clone()));
            p.variables.push((var.path.clone(), r.len()));
        }
    }
    for conj in items.iter().flat_map(|i| &i.fires_when) {
        // not (a and b) == (not a) or (not b)
        p.clauses.push(conj.iter().map(|a| {
            let (x, r) = &index[&a.var];
            (*x, r.iter().map(|v| !holds(v, a.op, &a.value)).collect())
        }).collect());
    }
    p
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
        if p.combinations() > MAX_COMBINATIONS {
            sure = false;
        } else if p.solve().is_none() {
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
