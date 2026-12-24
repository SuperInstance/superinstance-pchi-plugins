# Changelog

## Unreleased

- **Fixed: a taught phrase could answer a request that meant something else.** With only "bring the intro lights in later" taught, "do *not* bring the
  intro lights in later" and "... earlier" were close enough to be proposed. The approval gate still stood in between. Now nothing is proposed unless
  the words are the same, apart from politeness and a plural. This holds for all three matchers. Phrases that relied on looser matching need teaching again.
- Documentation: [the original tools](docs/original-tools.md), for using cudaclaw, pincher, SmartCRDT, constraint-theory-core and quilt-canvas
  without PCHI. Every guide points to the one it grew out of.
- **Changed:** the constraint-theory-core guide now installs the published `0.1.1` from crates.io
  (`cargo add constraint-theory-core@0.1.1`) instead of a git checkout. That release carries the solver
  fix that `0.1.0` was missing.

## 0.3.0

- **The plugins stand on their own.** They need PCHI Studio and no other SuperInstance project. The rule compiler has its own solver, the
  bridge its own replicated log, the agent adapter its own phrase matcher, and the companion its own copy of the canvas code.
- [`interop/`](interop/README.md) connects to cudaclaw, pincher, SmartCRDT, constraint-theory-core and quilt-canvas for what they do best, and
  checks that they agree with what is built in.
- **Changed:** `teach` keeps phrases in `pchi-goals.json` by default. To go on with a pincher database, add `--agent pincher`. `run` without
  `--agent` still finds goals in both, and asks `pchi-goals.json` first.
- `run` without `--agent` goes on when there is a pincher database and no pincher program. It used to stop.
- **Changed:** the demo no longer builds pincher. `INTEROP=1` does, and replaces `SKIP_PINCHER`.
- The bridge's log files and messages are the same as in 0.2.1.

## 0.2.1

- Newer pinned commits of cudaclaw and pincher. Both now pass their own CI. Nothing changes for a show.

## 0.2.0

- **Governance witness**: `pchi-agent-mcp witness` keeps a second record of a chain during the show, and `post-show --witness`
  finds anything that has gone missing since.
- **cudaclaw is an agent backend**, beside pincher and a local model. It declines when a request is unclear.
- **pincher is only ever asked, never run**, through its new `match` command. Databases made with 0.1 have to be taught again.
- The rule compiler, the bridge and the companion use fixed or extended SuperInstance libraries: see
  [docs/compatibility.md](docs/compatibility.md).
- Runnable examples, systemd units, and a documentation set.

## 0.1.0

- Rule compiler and pre-flight gate, CRDT bridge, propose-only agent adapter, post-show verification, quilt companion.
