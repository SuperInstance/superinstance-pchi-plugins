# The original tools, without the plugins

The plugins are for PCHI Studio. If you want the idea and not the show, go to the project it came from. Each one below is a repository of its own
that needs neither PCHI nor these plugins, and issues and changes to it belong there.

| You want to | Use | Written in | In the plugins it became |
|---|---|---|---|
| match a request to something you already know how to do | [cudaclaw](#cudaclaw) | Python | phrases you [teach](agents.md#1-teach-a-phrase) |
| keep a lasting store of reflexes, run them, move them between machines | [pincher](#pincher) | Rust, a command | the same |
| keep copies of data in step without a server | [SmartCRDT](#smartcrdt) | Python, TypeScript | the [bridge](bridge.md) |
| solve constraints, or snap directions to exact points | [constraint-theory-core](#constraint-theory-core) | Rust | the [rule compiler's](rules.md#what-the-compiler-checks) search for contradictions |
| draw a map of cells and links in a web page | [quilt-canvas](#quilt-canvas) | TypeScript | the [companion](companion.md) |
| run a show | [PCHI Studio](https://github.com/vdmo/pchi-studio) | Rust, TypeScript | what the plugins plug into; its authors are not ours |

To use one of them *together with* the plugins, see [Working with other projects](../interop/README.md).

## cudaclaw

**<https://github.com/SuperInstance/cudaclaw>** · MIT · [guide](https://github.com/SuperInstance/cudaclaw#python-text-matching-for-agents)

```bash
pip install git+https://github.com/SuperInstance/cudaclaw
```

```python
from cudaclaw import CudaClaw

known = ["bring the intro lights in later", "hold the haze"]
match = CudaClaw().match("could you bring intro lights in later", known)
assert match.candidate == "bring the intro lights in later"
assert CudaClaw().match("make it more purple", known) is None    # nothing is close, so it does not guess
```

It compares spelling, and "earlier" is spelled much like "later". Before you act on a match, check that its words are the ones you asked for, as
[`same_request`](../pchi-agent-mcp-adapter/pchi_agent_mcp/agents.py) does here.

The Python package needs no GPU and has no dependencies. The repository also holds a Rust and CUDA library that dispatches agents' commands on
an NVIDIA GPU. The plugins never used that part, and it has not been tried here.

## pincher

**<https://github.com/SuperInstance/pincher>** · MIT · [guide](https://github.com/SuperInstance/pincher#quick-start)

```bash
cargo install --locked --git https://github.com/SuperInstance/pincher pincher-cli
pincher teach --pattern "bring the intro lights in later" --action '{"cue": "l1"}'
pincher match --input "bring the intro lights in later" --json     # looks it up, and does not run it
pincher pack --output crab.nail                                    # everything it knows, in one file
```

`pincher do` **runs** what it finds. Use `match` to look first. Its `onnx` feature compares meaning; without it, words.

## SmartCRDT

**<https://github.com/SuperInstance/SmartCRDT>** · MIT · [Python guide](https://github.com/SuperInstance/SmartCRDT/blob/main/docs/python-crdts.md)

```bash
pip install git+https://github.com/SuperInstance/SmartCRDT
```

```python
from smartcrdt import ORMap

a, b = ORMap(), ORMap()
a.put("LX 12", "slow fade", node="a")
b.put("LX 12", "hold for haze", node="b")    # neither has seen the other
a.merge(b)
b.merge(a)
assert a.get("LX 12") == b.get("LX 12")      # they agree, and get_all still has both
```

The Python package has no dependencies. The repository also holds many TypeScript packages, for model routing, caching, shared state and A/B
tests among others. They are not on npm: clone the repository and build them. Some are finished and some are experiments that return made-up results, so
read [which is which](https://github.com/SuperInstance/SmartCRDT#what-is-ready-and-what-is-not) first.

## constraint-theory-core

**<https://github.com/SuperInstance/constraint-theory-core>** · MIT · [guide](https://github.com/SuperInstance/constraint-theory-core#install)

```bash
cargo add --git https://github.com/SuperInstance/constraint-theory-core constraint-theory-core
```

```rust
use constraint_theory_core::backtracking::solve_bt_mac;
use constraint_theory_core::csp::{lt, ConstraintProblem, Variable};

let hour = |name| Variable::range(name, 1, 3);
let day = ConstraintProblem::new(
    vec![hour("rig"), hour("focus"), hour("rehearse")],
    vec![lt(0, 1), lt(1, 2)], // rig before focus, focus before rehearse
);
let plan = solve_bt_mac(&day).expect("there is one way");
assert_eq!((plan[&0], plan[&1], plan[&2]), (1, 2, 3));
```

Take it from the repository if you want the solvers. Version 0.1.0 on crates.io is older than
[a fix](https://github.com/SuperInstance/constraint-theory-core/pull/4) to problems that were called unsolvable and were not.

Its main subject is another one: mapping a direction to an exact point, so that two machines get the same answer. The plugins do not use that.

## quilt-canvas

**<https://github.com/SuperInstance/quilt-canvas>** · MIT · [guide](https://github.com/SuperInstance/quilt-canvas#use-it-in-your-own-page)

```bash
npm install github:SuperInstance/quilt-canvas
```

```ts
import { address, QuiltView } from "quilt-canvas";

const view = new QuiltView(document.querySelector("canvas")!, {
  paint: (ctx, cell, box) => ctx.fillText(cell.addr, box.x + 10, box.y + 26),
});
view.update([{ addr: address(0, 0), col: 0, row: 0, dials: [96], neighbors: [] }]);
```

It is TypeScript source, so your page needs a bundler that reads it, such as Vite. Give the canvas a size in CSS.

A version for the terminal is [quilt-canvas-tui](https://github.com/SuperInstance/quilt-canvas-tui).
