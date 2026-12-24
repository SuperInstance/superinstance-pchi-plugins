# Compatibility

Tested against `vdmo/pchi-studio` at commit `1299bed`. Everything here uses PCHI's public interfaces, and the demo checks that its
checkout is unchanged at the end.

## PCHI interfaces, as they are

Some of these differ from what you might expect, so they are written down.

| Interface | What to know | What the plugins do |
|---|---|---|
| Live events | They come from the WebSocket on **8889**. `/ws` on 3000 sends one snapshot of scene objects and then answers `get_state`. | Events from 8889, show state from `GET /state` |
| Authentication | `PCHI_DASHBOARD_PASSWORD` covers port 3000. The event feed on 8889 is open to the machine it runs on. | Read 8889 only on localhost |
| Agents and approval | These belong to the **Studio runtime** (`pchi-studio-api`, port 3100) and its MCP server `pchi-mcp`. The conductor, `primeswarm-pchi`, has neither. | The adapter talks to `pchi-mcp` |
| `pchi-memory` | A library and a command. Its MCP tools are part of `pchi-mcp`. | The same |
| Ports | The conductor always uses 8888, 8889 and 3000 on 127.0.0.1. | One conductor per machine, container or network namespace |
| Message format | Snake case (`source_id`, `pir_invariants`). `pchi-v2.0-schema.json` says camel case; the conductor does not accept it. | Snake case |

## How the conductor evaluates rules

- **`deny` on a control value is a verdict, not a block.** The value is stored first and judged afterwards. Transitions are judged first.
  `si-pchi preflight` holds a value back before it arrives.
- **A path nobody has sent makes its comparison false**, so a limit on it does not fire. `readiness.*` is the exception: silence reads
  as `"unknown"`.
- **`show_state` messages only trigger transition rules** (those that mention `show.entering`). Other rules that read readiness wait for the
  next other message. The compiler warns.
- `harmony(...)` is read and not used; the conductor always works at `1e-12`. The compiler warns if you set anything else.
- Strings have no escapes, and `#` starts a comment even inside quotes. The compiler refuses such text.

## Other SuperInstance projects

None is needed since 0.3.0. What the plugins used of them is built in, and [`interop/`](../interop/README.md) connects to them and checks in CI
that both still agree. These changes were made in the projects themselves on the way, and the versions that `interop/` pins have them:

| Project | What changed there | Where |
|---|---|---|
| constraint-theory-core | Solvers that never call a solvable problem unsolvable | [#4](https://github.com/SuperInstance/constraint-theory-core/pull/4) |
| SmartCRDT | `ORMap` and `LWWRegister` that always converge | [#96](https://github.com/SuperInstance/SmartCRDT/pull/96) |
| pincher | A way to ask for a reflex without running it (`match`) | [#14](https://github.com/SuperInstance/pincher/pull/14) |
| cudaclaw | A Python package that installs, and matches requests | [#8](https://github.com/SuperInstance/cudaclaw/pull/8) |
| quilt-canvas | A library behind the demo page (`QuiltView`) | [#1](https://github.com/SuperInstance/quilt-canvas/pull/1) |

The bridge keeps its name, `pchi-smartcrdt-bridge`, its log files and its messages, so 0.2.1 and 0.3.0 can share a show.
