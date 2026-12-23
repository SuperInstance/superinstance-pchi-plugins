# Changelog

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
