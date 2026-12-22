//! The small boolean expression language used in `when` and `require`.
//!
//! ```text
//! expr := and ("or" and)*          and := not ("and" not)*
//! not  := "not" not | "(" expr ")" | cmp
//! cmp  := x OP y | x in [lo, hi] | x in {a, b, c} | x        (a bare name means `x == true`)
//! ```
//! Unlike `.only-pchi` itself this has real precedence and parentheses; the compiler lowers it.

use anyhow::{anyhow, bail, Result};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Op {
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
}

impl Op {
    pub fn negate(self) -> Op {
        match self {
            Op::Eq => Op::Ne,
            Op::Ne => Op::Eq,
            Op::Lt => Op::Ge,
            Op::Ge => Op::Lt,
            Op::Gt => Op::Le,
            Op::Le => Op::Gt,
        }
    }
    /// `a op b` is `b op.flip() a`.
    pub fn flip(self) -> Op {
        match self {
            Op::Lt => Op::Gt,
            Op::Gt => Op::Lt,
            Op::Le => Op::Ge,
            Op::Ge => Op::Le,
            o => o,
        }
    }
    pub fn symbol(self) -> &'static str {
        match self {
            Op::Eq => "==",
            Op::Ne => "!=",
            Op::Lt => "<",
            Op::Le => "<=",
            Op::Gt => ">",
            Op::Ge => ">=",
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Operand {
    Name(String),
    Num(f64),
    Str(String),
    Bool(bool),
}

#[derive(Debug, Clone, PartialEq)]
pub enum Expr {
    Cmp(Operand, Op, Operand),
    And(Vec<Expr>),
    Or(Vec<Expr>),
    Not(Box<Expr>),
}

#[derive(Debug, Clone, PartialEq)]
enum Tok {
    Name(String),
    Num(f64),
    Str(String),
    Op(Op),
    Punct(char),
}

fn lex(src: &str) -> Result<Vec<Tok>> {
    let c: Vec<char> = src.chars().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < c.len() {
        let ch = c[i];
        let next = c.get(i + 1).copied();
        if ch.is_whitespace() {
            i += 1;
        } else if ch == '"' {
            let end = c[i + 1..].iter().position(|x| *x == '"').ok_or_else(|| anyhow!("unclosed string in `{src}`"))?;
            out.push(Tok::Str(c[i + 1..i + 1 + end].iter().collect()));
            i += end + 2;
        } else if ch.is_ascii_digit() || (matches!(ch, '-' | '.') && next.is_some_and(|n| n.is_ascii_digit() || n == '.')) {
            let start = i;
            i += 1;
            while i < c.len() && (c[i].is_ascii_alphanumeric() || c[i] == '.' || (matches!(c[i], '+' | '-') && matches!(c[i - 1], 'e' | 'E'))) {
                i += 1;
            }
            let t: String = c[start..i].iter().collect();
            let n: f64 = t.parse().map_err(|_| anyhow!("`{t}` is not a number, in `{src}`"))?;
            if !n.is_finite() {
                bail!("`{t}` is not a finite number, in `{src}`");
            }
            out.push(Tok::Num(n));
        } else if ch.is_alphabetic() || ch == '_' {
            let start = i;
            while i < c.len() && (c[i].is_alphanumeric() || matches!(c[i], '_' | '.')) {
                i += 1;
            }
            out.push(Tok::Name(c[start..i].iter().collect()));
        } else {
            let (op, len) = match (ch, next) {
                ('=', Some('=')) => (Op::Eq, 2),
                ('!', Some('=')) => (Op::Ne, 2),
                ('<', Some('=')) => (Op::Le, 2),
                ('>', Some('=')) => (Op::Ge, 2),
                ('<', _) => (Op::Lt, 1),
                ('>', _) => (Op::Gt, 1),
                ('(' | ')' | '[' | ']' | '{' | '}' | ',', _) => {
                    out.push(Tok::Punct(ch));
                    i += 1;
                    continue;
                }
                _ => bail!("unexpected `{ch}` in `{src}`"),
            };
            out.push(Tok::Op(op));
            i += len;
        }
    }
    Ok(out)
}

struct P<'a> {
    t: Vec<Tok>,
    i: usize,
    src: &'a str,
}

pub fn parse(src: &str) -> Result<Expr> {
    let mut p = P { t: lex(src)?, i: 0, src };
    let e = p.or()?;
    if p.i != p.t.len() {
        bail!("`{src}` has something left over after a complete condition (missing `and`/`or`?)");
    }
    Ok(e)
}

impl P<'_> {
    fn word(&mut self, w: &str) -> bool {
        let hit = matches!(self.t.get(self.i), Some(Tok::Name(n)) if n == w);
        self.i += hit as usize;
        hit
    }
    fn punct(&mut self, c: char) -> bool {
        let hit = self.t.get(self.i) == Some(&Tok::Punct(c));
        self.i += hit as usize;
        hit
    }
    fn need(&mut self, c: char) -> Result<()> {
        if self.punct(c) {
            Ok(())
        } else {
            bail!("expected `{c}` in `{}`", self.src)
        }
    }
    fn or(&mut self) -> Result<Expr> {
        let mut v = vec![self.and()?];
        while self.word("or") {
            v.push(self.and()?);
        }
        Ok(if v.len() == 1 { v.remove(0) } else { Expr::Or(v) })
    }
    fn and(&mut self) -> Result<Expr> {
        let mut v = vec![self.not()?];
        while self.word("and") {
            v.push(self.not()?);
        }
        Ok(if v.len() == 1 { v.remove(0) } else { Expr::And(v) })
    }
    fn not(&mut self) -> Result<Expr> {
        if self.word("not") {
            return Ok(Expr::Not(Box::new(self.not()?)));
        }
        if self.punct('(') {
            let e = self.or()?;
            self.need(')')?;
            return Ok(e);
        }
        self.cmp()
    }
    fn operand(&mut self) -> Result<Operand> {
        let t = self.t.get(self.i).cloned().ok_or_else(|| anyhow!("`{}` ends too early", self.src))?;
        self.i += 1;
        Ok(match t {
            Tok::Name(n) if n == "true" => Operand::Bool(true),
            Tok::Name(n) if n == "false" => Operand::Bool(false),
            Tok::Name(n) if matches!(n.as_str(), "and" | "or" | "not" | "in") => bail!("`{n}` is out of place in `{}`", self.src),
            Tok::Name(n) => Operand::Name(n),
            Tok::Num(n) => Operand::Num(n),
            Tok::Str(s) => Operand::Str(s),
            _ => bail!("expected a name or a value in `{}`", self.src),
        })
    }
    fn cmp(&mut self) -> Result<Expr> {
        let a = self.operand()?;
        if self.word("in") {
            if self.punct('[') {
                let lo = self.operand()?;
                self.need(',')?;
                let hi = self.operand()?;
                self.need(']')?;
                return Ok(Expr::And(vec![Expr::Cmp(a.clone(), Op::Ge, lo), Expr::Cmp(a, Op::Le, hi)]));
            }
            self.need('{')?;
            let mut any = vec![Expr::Cmp(a.clone(), Op::Eq, self.operand()?)];
            while self.punct(',') {
                any.push(Expr::Cmp(a.clone(), Op::Eq, self.operand()?));
            }
            self.need('}')?;
            return Ok(Expr::Or(any));
        }
        if let Some(Tok::Op(op)) = self.t.get(self.i).cloned() {
            self.i += 1;
            return Ok(Expr::Cmp(a, op, self.operand()?));
        }
        Ok(Expr::Cmp(a, Op::Eq, Operand::Bool(true)))
    }
}
