//! The invariant spec: variables over PCHI state, and what must always hold between them.

use crate::expr::{self, Expr, Op, Operand};
use anyhow::{anyhow, bail, Context, Result};
use serde::Deserialize;
use std::collections::BTreeSet;

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawSpec {
    #[serde(default)]
    name: String,
    #[serde(default = "default_harmony")]
    harmony: f64,
    #[serde(default, rename = "variable")]
    variables: Vec<RawVar>,
    #[serde(default, rename = "invariant")]
    invariants: Vec<RawInvariant>,
    #[serde(default, rename = "trigger")]
    triggers: Vec<RawTrigger>,
}
fn default_harmony() -> f64 {
    1e-12
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawVar {
    name: String,
    path: String,
    values: Option<Vec<String>>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawInvariant {
    id: String,
    when: Option<String>,
    require: String,
    #[serde(default)]
    on_violation: OnViolation,
    message: String,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawTrigger {
    id: String,
    when: String,
    evolve: (String, String),
}

#[derive(Debug, Deserialize, Default, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum OnViolation {
    #[default]
    Deny,
    Escalate,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Value {
    Num(f64),
    Bool(bool),
    Str(String),
}

#[derive(Debug, Clone, PartialEq)]
pub enum Type {
    Num,
    Bool,
    /// `closed` means the conductor can produce no other value.
    Enum { values: Vec<String>, closed: bool },
}

#[derive(Debug, Clone)]
pub struct Var {
    pub name: String,
    pub path: String,
    pub ty: Type,
}

/// `var op value`: the only thing a `.only-pchi` term can say.
#[derive(Debug, Clone, PartialEq)]
pub struct Atom {
    pub var: usize,
    pub op: Op,
    pub value: Value,
}
pub type Conj = Vec<Atom>;

#[derive(Debug, Clone)]
pub enum Action {
    Deny(String),
    Escalate(String),
    Evolve(String, String),
}

/// One invariant or trigger, lowered: it fires when any of `fires_when` holds.
#[derive(Debug, Clone)]
pub struct Item {
    pub id: String,
    pub fires_when: Vec<Conj>,
    pub action: Action,
    pub transition: bool,
}

#[derive(Debug)]
pub struct Spec {
    pub name: String,
    pub harmony: f64,
    pub vars: Vec<Var>,
    pub items: Vec<Item>,
}

pub const ENTERING: &str = "show.entering";
const READINESS: [&str; 5] = ["ready", "degraded", "not_ready", "offline", "unknown"];
const MAX_TERMS: usize = 512;

/// What `primeswarm-pchi`'s `resolve_path` yields for a path, or why it never yields anything.
fn type_of(path: &str, values: Option<Vec<String>>) -> Result<Type> {
    if path.is_empty() || path.chars().any(|c| c.is_whitespace() || "\"#=<>!()".contains(c)) {
        bail!("path `{path}` cannot be written in .only-pchi");
    }
    let open = |v: Option<Vec<String>>| Type::Enum { values: v.unwrap_or_default(), closed: false };
    let fixed = |t: Type, v: &Option<Vec<String>>| if v.is_some() { Err(anyhow!("`values` only applies to text paths, not `{path}`")) } else { Ok(t) };
    if let Some(f) = path.strip_prefix("musical_context.") {
        return match f {
            "bpm" | "beat" => fixed(Type::Num, &values),
            "kick" | "snare" => fixed(Type::Bool, &values),
            "section" => Ok(open(values)),
            _ => bail!("`{path}` never resolves: musical_context has bpm, beat, kick, snare and section"),
        };
    }
    if let Some(f) = path.strip_prefix("artist_tracking.position.") {
        return if matches!(f, "x" | "y" | "z") { fixed(Type::Num, &values) } else { bail!("`{path}` never resolves: position has x, y and z") };
    }
    if path.starts_with("readiness.") {
        return fixed(Type::Enum { values: READINESS.map(String::from).to_vec(), closed: true }, &values);
    }
    match path {
        "show.entering" | "show.current" => Ok(open(values)),
        "show.blockers" | "equilibrium" => fixed(Type::Num, &values),
        // Anything else is looked up as a control parameter, `{target_id}.{parameter}`.
        p if p.contains('.') => fixed(Type::Num, &values),
        p => bail!("`{p}` never resolves: a control parameter path is `target.parameter`"),
    }
}

/// Text that survives `.only-pchi`: it has no escapes, and `#` starts a comment even inside quotes.
fn check_text(what: &str, s: &str) -> Result<()> {
    if s.trim().is_empty() {
        bail!("{what} is empty");
    }
    if let Some(c) = s.chars().find(|c| matches!(c, '"' | '#') || c.is_control()) {
        bail!("{what} `{s}` contains {c:?}, which .only-pchi cannot carry (no escapes; `#` starts a comment even inside quotes)");
    }
    Ok(())
}

impl Spec {
    pub fn parse(src: &str) -> Result<Spec> {
        let raw: RawSpec = toml::from_str(src).context("reading the constraint spec")?;
        if !(raw.harmony.is_finite() && raw.harmony > 0.0) {
            bail!("harmony must be a positive number");
        }
        let mut vars = Vec::new();
        let mut seen = BTreeSet::new();
        for v in raw.variables {
            if !seen.insert(v.name.clone()) {
                bail!("variable `{}` is declared twice", v.name);
            }
            for s in v.values.iter().flatten() {
                check_text(&format!("a value of `{}`", v.name), s)?;
            }
            let ty = type_of(&v.path, v.values).with_context(|| format!("variable `{}`", v.name))?;
            vars.push(Var { name: v.name, path: v.path, ty });
        }
        let mut spec = Spec { name: raw.name, harmony: raw.harmony, vars, items: vec![] };
        let mut ids = BTreeSet::new();
        for i in raw.invariants {
            check_text("invariant id", &i.id)?;
            check_text(&format!("invariant `{}`: message", i.id), &i.message)?;
            let require = Expr::Not(Box::new(expr::parse(&i.require)?));
            let broken = match &i.when {
                Some(w) => Expr::And(vec![expr::parse(w)?, require]),
                None => require,
            };
            let action = match i.on_violation {
                OnViolation::Deny => Action::Deny(i.message),
                OnViolation::Escalate => Action::Escalate(i.message),
            };
            spec.add(&mut ids, i.id, broken, action)?;
        }
        for t in raw.triggers {
            check_text("trigger id", &t.id)?;
            for s in [&t.evolve.0, &t.evolve.1] {
                check_text(&format!("trigger `{}`: evolve", t.id), s)?;
                if s.contains([',', '(', ')']) {
                    bail!("trigger `{}`: evolve argument `{s}` cannot contain a comma or parentheses", t.id);
                }
            }
            spec.add(&mut ids, t.id, expr::parse(&t.when)?, Action::Evolve(t.evolve.0, t.evolve.1))?;
        }
        if spec.items.is_empty() {
            bail!("the spec has no invariants or triggers: the conductor would run ungoverned");
        }
        Ok(spec)
    }

    fn add(&mut self, ids: &mut BTreeSet<String>, id: String, e: Expr, action: Action) -> Result<()> {
        if !ids.insert(id.clone()) {
            bail!("`{id}` is declared twice");
        }
        let mut dnf = self.dnf(&e, false).with_context(|| format!("in `{id}`"))?;
        dnf.retain(|c| self.possible(c));
        let mut fires_when: Vec<Conj> = Vec::new();
        for mut c in dnf {
            let mut once: Conj = Vec::new();
            c.drain(..).for_each(|a| {
                if !once.contains(&a) {
                    once.push(a)
                }
            });
            // A term that is a stricter version of another adds nothing.
            if fires_when.iter().any(|k| k.iter().all(|a| once.contains(a))) {
                continue;
            }
            fires_when.retain(|k| !once.iter().all(|a| k.contains(a)));
            fires_when.push(once);
        }
        let entering = |c: &Conj| c.iter().any(|a| self.vars[a.var].path == ENTERING);
        let transition = fires_when.iter().any(entering);
        if transition && !fires_when.iter().all(entering) {
            bail!("`{id}` mixes a condition on {ENTERING} with one that is not about a transition. PCHI judges the two at different moments (before an `enter`, and on every other message), so write it as two invariants");
        }
        self.items.push(Item { id, fires_when, action, transition });
        Ok(())
    }

    fn lookup(&self, n: &str) -> Option<usize> {
        self.vars.iter().position(|v| v.name == n)
    }

    fn dnf(&self, e: &Expr, neg: bool) -> Result<Vec<Conj>> {
        let (parts, conj) = match e {
            Expr::Not(x) => return self.dnf(x, !neg),
            Expr::Cmp(a, op, b) => return self.cmp(a, if neg { op.negate() } else { *op }, b),
            Expr::And(v) => (v, !neg),
            Expr::Or(v) => (v, neg),
        };
        let mut acc: Vec<Conj> = if conj { vec![vec![]] } else { vec![] };
        for p in parts {
            let d = self.dnf(p, neg)?;
            if conj {
                acc = acc.iter().flat_map(|x| d.iter().map(move |y| [x.clone(), y.clone()].concat())).filter(|c| self.possible(c)).collect();
            } else {
                acc.extend(d);
            }
            if acc.len() > MAX_TERMS {
                bail!("this expands to more than {MAX_TERMS} rules: split it into smaller invariants");
            }
        }
        Ok(acc)
    }

    fn cmp(&self, a: &Operand, op: Op, b: &Operand) -> Result<Vec<Conj>> {
        let var = |o: &Operand| if let Operand::Name(n) = o { self.lookup(n) } else { None };
        match (var(a), var(b)) {
            (Some(x), Some(y)) => self.pair(x, op, y),
            (Some(x), None) => Ok(vec![vec![self.atom(x, op, b)?]]),
            (None, Some(y)) => Ok(vec![vec![self.atom(y, op.flip(), a)?]]),
            (None, None) => bail!("{a:?} {} {b:?} names no declared variable", op.symbol()),
        }
    }

    fn atom(&self, var: usize, op: Op, o: &Operand) -> Result<Atom> {
        let v = &self.vars[var];
        let ordered = !matches!(op, Op::Eq | Op::Ne);
        let value = match (&v.ty, o) {
            (Type::Num, Operand::Num(n)) => Value::Num(*n),
            (Type::Bool, Operand::Bool(b)) if !ordered => Value::Bool(*b),
            (Type::Enum { values, closed }, Operand::Name(s) | Operand::Str(s)) if !ordered => {
                if (*closed || !values.is_empty()) && !values.contains(s) {
                    bail!("`{s}` is not a value of `{}` ({})", v.name, values.join(", "));
                }
                if values.is_empty() && matches!(o, Operand::Name(_)) {
                    bail!("`{s}` is not declared: list the `values` of `{}`, or quote it", v.name);
                }
                check_text("a text value", s)?;
                Value::Str(s.clone())
            }
            _ => bail!("`{}` ({}) cannot be compared with {} {o:?}", v.name, v.path, op.symbol()),
        };
        Ok(Atom { var, op, value })
    }

    /// `.only-pchi` compares a path with a literal, never with another path. Over closed finite domains that can be
    /// spelled out value by value; over numbers it cannot, and saying so beats approximating a safety rule.
    fn pair(&self, x: usize, op: Op, y: usize) -> Result<Vec<Conj>> {
        let values = |v: &Var| match &v.ty {
            Type::Bool => Some(vec![Value::Bool(true), Value::Bool(false)]),
            Type::Enum { values, closed: true } => Some(values.iter().cloned().map(Value::Str).collect()),
            _ => None,
        };
        let (vx, vy) = (&self.vars[x], &self.vars[y]);
        match (values(vx), values(vy)) {
            (Some(a), Some(b)) if a == b && matches!(op, Op::Eq | Op::Ne) => {
                Ok(a.into_iter().map(|v| vec![Atom { var: x, op: Op::Eq, value: v.clone() }, Atom { var: y, op, value: v }]).collect())
            }
            _ => bail!("`{} {} {}` compares two live values. .only-pchi can only compare a path with a constant, so this cannot be compiled exactly: bound each against a number, or have the sender publish the difference as its own parameter", vx.name, op.symbol(), vy.name),
        }
    }

    fn possible(&self, c: &Conj) -> bool {
        let mut vars: Vec<usize> = c.iter().map(|a| a.var).collect();
        vars.sort();
        vars.dedup();
        vars.iter().all(|&v| {
            let mine: Vec<&Atom> = c.iter().filter(|a| a.var == v).collect();
            regions(&self.vars[v], mine.iter().map(|a| &a.value)).iter().any(|r| mine.iter().all(|a| holds(r, a.op, &a.value)))
        })
    }
}

/// Finitely many values that stand for all of them. The truth of `x < t` changes only at `t`, so one value at each
/// threshold and one between neighbours is exact, not a sample. Open text domains get one "anything else" value.
pub fn regions<'a>(v: &Var, used: impl Iterator<Item = &'a Value>) -> Vec<Value> {
    match &v.ty {
        Type::Bool => vec![Value::Bool(false), Value::Bool(true)],
        Type::Enum { values, closed } => {
            let mut all = values.clone();
            for u in used {
                if let Value::Str(s) = u {
                    if !all.contains(s) {
                        all.push(s.clone());
                    }
                }
            }
            if !closed {
                all.push("(any other)".into());
            }
            all.into_iter().map(Value::Str).collect()
        }
        Type::Num => {
            let mut t: Vec<f64> = used.filter_map(|u| if let Value::Num(n) = u { Some(*n) } else { None }).collect();
            t.sort_by(f64::total_cmp);
            t.dedup();
            let (Some(&lo), Some(&hi)) = (t.first(), t.last()) else { return vec![Value::Num(0.0)] };
            let mut out = vec![lo - lo.abs().max(1.0)];
            for w in t.windows(2) {
                out.extend([w[0], w[0] + (w[1] - w[0]) / 2.0]);
            }
            out.extend([hi, hi + hi.abs().max(1.0)]);
            out.into_iter().map(Value::Num).collect()
        }
    }
}

pub fn holds(a: &Value, op: Op, b: &Value) -> bool {
    let ord = match (a, b) {
        (Value::Num(x), Value::Num(y)) => match x.partial_cmp(y) {
            Some(o) => o,
            None => return false,
        },
        (Value::Bool(x), Value::Bool(y)) => x.cmp(y),
        (Value::Str(x), Value::Str(y)) => x.cmp(y),
        _ => return false,
    };
    match op {
        Op::Eq => ord.is_eq(),
        Op::Ne => ord.is_ne(),
        Op::Lt => ord.is_lt(),
        Op::Le => ord.is_le(),
        Op::Gt => ord.is_gt(),
        Op::Ge => ord.is_ge(),
    }
}
