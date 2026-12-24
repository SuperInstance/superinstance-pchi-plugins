# Working with other projects

The plugins need [PCHI Studio](https://github.com/vdmo/pchi-studio), which they plug into, and nothing else from another repository. Each
carries the small part that it needs. This folder is for everything beyond that: using a specialised project for what it does best, and
moving data to it. **Nothing outside this folder depends on it.**

To use one of these projects *instead of* the plugins, without PCHI, see [the original tools](../docs/original-tools.md).

| Built in | Stands in for | When you would want the other | How |
|---|---|---|---|
| Matching taught phrases (`--agent phrases`) | [cudaclaw](https://github.com/SuperInstance/cudaclaw) | you already use it; it reads the same `pchi-goals.json` | `pip install '.[cudaclaw]'`, then `--agent cudaclaw` |
| | [pincher](https://github.com/SuperInstance/pincher) | your reflexes live there, or you have its model for meaning | set `PINCHER_BIN`, then `--agent pincher` |
| The bridge's replicated log | [SmartCRDT](https://github.com/SuperInstance/SmartCRDT) | another tool of yours merges SmartCRDT objects | `pip install '.[smartcrdt]'`, then [`smartcrdt_port.py`](smartcrdt_port.py) turns a log into them |
| The search for contradictions in rules | [constraint-theory-core](https://github.com/SuperInstance/constraint-theory-core) | you want its other solvers or its analysis | [`constraint-theory/`](constraint-theory) turns a rule problem into one of its own |
| The companion's canvas | [quilt-canvas](https://github.com/SuperInstance/quilt-canvas) | you build your own page | the files in [`web-src/src/quilt`](../pchi-quilt-companion/web-src/src/quilt) are unchanged copies |

```bash
INTEROP=1 ./run_integration_demo.sh    # the demo with pincher and cudaclaw taking a turn
interop/check.sh                       # what is built in agrees with each of them
```

CI runs both apart from the main tests. The main tests run without any of these projects, and check that none was fetched.

## Adding a project

1. The plugin has to do its work without it, and that is what the ordinary tests run.
2. Its link goes here, or behind an option that says what is missing when it is chosen and not installed.
3. Add a test here that both give the same answer, or that says where they differ.
