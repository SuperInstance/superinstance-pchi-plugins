use anyhow::{bail, Context, Result};
use clap::{Parser, Subcommand};
use pchi_constraint_compiler::{emit, preflight};
use std::path::{Path, PathBuf};

/// SuperInstance tools for PCHI's Only-Lang rules.
#[derive(Parser)]
#[command(version, about)]
struct Cli {
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Compile a constraint spec (TOML) into rules for `primeswarm-pchi --rules`.
    CompileRules {
        input: PathBuf,
        #[arg(long)]
        out: PathBuf,
        /// Fail on warnings too.
        #[arg(long)]
        strict: bool,
    },
    /// Parse a rule file with PCHI's own parser, as the conductor will at startup.
    CheckRules {
        #[arg(env = "PCHI_RULES_FILE")]
        rules: PathBuf,
    },
    /// Check UDP messages against the rules and forward only those the conductor would not deny.
    Preflight {
        #[arg(long, env = "PCHI_RULES_FILE")]
        rules: PathBuf,
        #[arg(long, default_value = "127.0.0.1:8890")]
        listen: std::net::SocketAddr,
        #[arg(long, default_value = "127.0.0.1:8888")]
        forward: std::net::SocketAddr,
    },
}

fn read(p: &Path) -> Result<String> {
    std::fs::read_to_string(p).with_context(|| format!("reading {}", p.display()))
}

/// Written beside the target and renamed, so a conductor starting now never reads half a rule file.
fn write(p: &Path, text: &str) -> Result<()> {
    let mut tmp = p.as_os_str().to_owned();
    tmp.push(".tmp");
    std::fs::write(&tmp, text).and_then(|_| std::fs::rename(&tmp, p)).with_context(|| format!("writing {}", p.display()))
}

fn main() -> Result<()> {
    match Cli::parse().cmd {
        Cmd::CompileRules { input, out, strict } => {
            let c = emit::compile(&read(&input)?).with_context(|| format!("compiling {}", input.display()))?;
            for w in &c.warnings {
                eprintln!("warning: {w}");
            }
            if strict && !c.warnings.is_empty() {
                bail!("{} warning(s), and --strict was given: nothing was written", c.warnings.len());
            }
            let mut map = out.as_os_str().to_owned();
            map.push(".map.json");
            write(Path::new(&map), &(serde_json::to_string_pretty(&c.map)? + "\n"))?;
            write(&out, &c.text)?;
            println!("{} rule(s) written to {}", c.map["rules"].as_object().map_or(0, |m| m.len()), out.display());
        }
        Cmd::CheckRules { rules } => {
            let f = primeswarm_pchi::only_lang::parse(&read(&rules)?).map_err(|e| anyhow::anyhow!("{}: {e}", rules.display()))?;
            println!("{}: {} rule(s), PCHI accepts it", rules.display(), f.rules.len());
        }
        Cmd::Preflight { rules, listen, forward } => preflight::serve(preflight::Gate::new(&read(&rules)?).with_context(|| format!("loading {}", rules.display()))?, listen, forward)?,
    }
    Ok(())
}
