# Architecture

PCHI has two programs that these plugins talk to:

- the **conductor**, `primeswarm-pchi`: holds the show state, applies the rules, signs a receipt for every rule that fires;
- the **Studio runtime**, `pchi-studio-api`: runs a showchart's scenes and cues, and holds agents' proposals until a person decides.

They are separate, each with its own governance chain. The plugins sit beside them.

**Rules and show state**

```mermaid
flowchart LR
  spec[constraints.toml] -->|compile-rules| rules[.only-pchi]
  rules --> A
  tools[Show tools] -->|UDP 8890| pre[si-pchi preflight]
  pre -->|UDP 8888| A
  subgraph foh[Machine A]
    A[primeswarm-pchi] <--> BA[smartcrdt bridge]
    A -->|GET only| Q[quilt companion]
  end
  subgraph backup[Machine B]
    BB[smartcrdt bridge] <--> B[primeswarm-pchi]
  end
  BA <-->|replicated log| BB
```

**Agents and governance**

```mermaid
flowchart LR
  agent[taught phrases, a local model or any MCP agent] --> gate[pchi-agent-mcp]
  gate --> mcp[pchi-mcp]
  mcp -->|proposal| rt[pchi-studio-api]
  person((Person)) -->|approves| rt
  rt -->|governance export| v[post-show verify]
  c[primeswarm-pchi] -->|governance export| v
  c -->|during the show| w[witness, on another machine]
  w --> v
```

## What each plugin may do

| Plugin | Reads | Writes |
|---|---|---|
| Compiler | a spec file | a rule file |
| Pre-flight | UDP messages, the rule file | forwards messages it does not refuse, byte for byte |
| Bridge | `GET /state`, events | `show_state` and heartbeats, as sources named `smartcrdt:<node>...` |
| Agent adapter | the runtime, through `pchi-mcp` | proposals and draft notes |
| Witness, post-show | `GET /governance/export` | its own files |
| Companion | `GET /state`, `/governance/export`, `/ws`, events | nothing |

Every one of them can stop without stopping the show. If the bridge stops, each conductor carries on alone. Pre-flight is the one to think
about: it is in the message path, so senders that go through it need it running.

## Decisions worth knowing

**The state is polled and events are a doorbell.** The bridge could take changes from the event feed and from `GET /state` both. Then an old
snapshot arriving after a new event would look like a fresh change and undo it. So an event only means "look now", and `/state` is the one
source of truth.

**A bridge never vouches for what it has not heard.** Repeating "lasers: ready" for a department on the far side of a broken link would keep it
green while nobody knows. Each department is relayed under its own source, with a heartbeat only while its own conductor reports it alive.

**Compiled rules are checked by the thing that will run them.** The compiler links PCHI's parser and evaluator, reads its own output back, and
replays every distinguishable state. A difference in meaning is a build error, not a surprise on the night.

**The approval gate is PCHI's.** The adapter does not re-implement it. It adds what a client can: fewer tools, no operator keys, a limit on
proposals, and a check that what came back is pending.

## Layout

```text
pchi-constraint-compiler/   Rust: si-pchi
pchi-common/                Python: PCHI's message shape, HTTP and events
pchi-smartcrdt-bridge/      Python: log.py (the CRDT), mirror.py (the decisions, no I/O), peers.py (links), bridge.py
pchi-agent-mcp-adapter/     Python: gate.py, agents.py, post_show.py, witness.py, cli.py
pchi-quilt-companion/       Python server, and web-src/ in TypeScript
demo/                       the integration demo
interop/                    optional links to other projects; nothing else imports it
examples/                   run by the tests
```
