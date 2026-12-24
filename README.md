# SuperInstance plugins for PCHI Studio

[![CI](https://github.com/SuperInstance/superinstance-pchi-plugins/actions/workflows/ci.yml/badge.svg)](https://github.com/SuperInstance/superinstance-pchi-plugins/actions/workflows/ci.yml)

[PCHI Studio](https://github.com/vdmo/pchi-studio) runs live shows: scenes, cues, departments, and rules that can refuse an unsafe change. These
plugins add to it **without modifying it**.

- **Write safety rules you can trust.** Say what must always hold. The compiler finds contradictions before doors, and proves its output against
  PCHI's own evaluator.
- **Keep a backup conductor in step**, through broken links and restarts.
- **Let agents help without letting them touch.** Phrases you have taught, a local model or any MCP client can propose a cue. A person approves it.
- **See the show as a map**, and **prove afterwards** what the rules decided.

![The companion: a plan of four scenes, a gate before FINALE that would refuse, and the departments it depends on](docs/images/companion.png)

## See it work

```bash
git clone https://github.com/SuperInstance/superinstance-pchi-plugins && cd superinstance-pchi-plugins
./run_integration_demo.sh --hold
```

It builds PCHI and the plugins into `.demo/`, then runs two real conductors through a show that goes wrong: an unsafe strobe, a finale nobody is ready
for, a cut network cable while both sides carry on, a killed bridge, a killed conductor, and an agent with an idea. Each step is checked. With
`--hold` it then leaves two companions open on [port 3200](http://127.0.0.1:3200) and [3201](http://127.0.0.1:3201), and prints the password.

```text
== Partition: cut the link, and let both sides move
   ok: A is in BUILD
   ok: B is in DROP
   ok: B stops vouching for A's lasers
   ok: both bridges report the lost link
   ok: the two sides disagree, as they must
   ok: bridge A killed and restarted: it picked up its log

== Heal: restore the link
   ok: both converge on the later change, DROP, with every department back
```

It needs Linux, Rust, Python 3.10 or later, and git. The first run takes a few minutes, most of it compiling.

## The plugins

| | What it does | Guide |
|---|---|---|
| `si-pchi` | compiles invariants into PCHI rules; can hold unsafe messages back before the conductor | [Rules](docs/rules.md) |
| `pchi-smartcrdt-bridge` | keeps plan, scene and readiness the same on several conductors | [Bridge](docs/bridge.md) |
| `pchi-agent-mcp` | lets agents propose; witnesses and verifies governance | [Agents](docs/agents.md), [Governance](docs/governance.md) |
| `pchi-quilt-companion` | the map | [Companion](docs/companion.md) |

They are independent. Use one, or all.

## Want the tool, not the plugin?

You do not need PCHI Studio or this repository to use the projects these ideas came from. Go to the originals:

| Original | By itself, it |
|---|---|
| [cudaclaw](https://github.com/SuperInstance/cudaclaw) | matches a request to something you already know how to do |
| [pincher](https://github.com/SuperInstance/pincher) | stores, finds and runs reflexes, from the command line |
| [SmartCRDT](https://github.com/SuperInstance/SmartCRDT) | keeps copies of data in step without a server |
| [constraint-theory-core](https://github.com/SuperInstance/constraint-theory-core) | solves constraints, and snaps directions to exact points |
| [quilt-canvas](https://github.com/SuperInstance/quilt-canvas) | draws a map of cells and links in a web page |

[The original tools](docs/original-tools.md) shows how to install each one, with a first example.

## Install

```bash
cargo install --locked --path pchi-constraint-compiler     # si-pchi
pip install .                                              # the other three
```

They need PCHI Studio, which they plug into, and no other SuperInstance project. cudaclaw, pincher, SmartCRDT and constraint-theory-core can
be added where you want what they are best at: see [Working with other projects](interop/README.md).

## Five minutes with each

**A rule.** [`examples/rules/laser-show.toml`](examples/rules/laser-show.toml) says that laser scenes need lasers and security ready:

```toml
[[invariant]]
id = "lasers-cleared"
when = "entering in {LASER_ACT, FINALE}"
require = "lasers == ready and security == ready"
message = "Laser scenes need lasers and security ready"
```

```bash
si-pchi compile-rules examples/rules/laser-show.toml --out ./venue-rules.only-pchi
primeswarm-pchi --rules ./venue-rules.only-pchi
```

Two rules that lock each other out do not get that far:

```text
$ si-pchi compile-rules examples/rules/contradiction.toml --out ./never.only-pchi
Error: compiling examples/rules/contradiction.toml

Caused by:
    the show could never enter FINALE: no state satisfies `crew-in-place`, `stage-clear`
```

**A backup.** On each machine, beside its conductor:

```bash
export PCHI_BRIDGE_SECRET=<the same on both>
pchi-smartcrdt-bridge --node foh --session friday --listen 0.0.0.0:8899 --peer backup.local:8899
```

When a link heals, the later change wins and **a conductor may move by itself**. [Read this first](docs/bridge.md#before-you-rely-on-it).

**An agent.** With a Studio runtime on port 3100:

```bash
pchi-agent-mcp teach "bring the intro lights in later" \
  --scene INTRO --lane lighting --cue l1 --at-ms 2500 --said "the haze needs longer"
pchi-agent-mcp run "could you bring intro lights in later"
```

The proposal waits in PCHI Studio, with the reason and a rehearsal. The agent cannot approve it.

**The map.**

```bash
pchi-quilt-companion --rules ./venue-rules.only-pchi       # http://127.0.0.1:3200
```

**Your own tool as a department.** [`examples/department.py`](examples/department.py) is a complete one:

```bash
python examples/department.py --once      # prints what it would send
```

## Examples

| | |
|---|---|
| [`examples/rules/`](examples/rules) | strobe limits, a laser show, and a contradiction |
| [`examples/department.py`](examples/department.py) | report your own tool's readiness |
| [`examples/agents/late_cue_agent.py`](examples/agents/late_cue_agent.py) | an agent of your own on the proposal gate |
| [`examples/deploy/`](examples/deploy) | systemd units |

The tests run them, so they stay true.

## Documentation

[Architecture](docs/architecture.md) · [Rules](docs/rules.md) · [Bridge](docs/bridge.md) · [Agents](docs/agents.md) ·
[Governance](docs/governance.md) · [Companion](docs/companion.md) · [Putting it on a show](docs/deployment.md) ·
[Troubleshooting](docs/troubleshooting.md) · [Compatibility](docs/compatibility.md) ·
[The original tools](docs/original-tools.md) · [Working with other projects](interop/README.md) · [Contributing](CONTRIBUTING.md)

## What this is not

It is software on a network. It is not an emergency stop, a laser interlock, or a certified safety system. It has been tested with PCHI's real programs
in the demo, and not yet on a real show or with real show hardware.

## License

MIT. PCHI Studio is a separate project by its own authors. The ideas here grew out of other
SuperInstance projects, which [work without PCHI](docs/original-tools.md) too.
