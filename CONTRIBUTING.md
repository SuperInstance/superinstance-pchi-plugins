# Contributing

**One rule comes first: `vdmo/pchi-studio` is never modified or forked here.** Use its public seams. If one is missing, write it down
in [docs/compatibility.md](docs/compatibility.md) and raise it there.

```bash
./run_integration_demo.sh                       # builds everything into .demo/ and proves it works together
CARGO_TARGET_DIR=.demo/target cargo test
export PCHI_STUDIO_DIR=$PWD/.demo/pchi-studio SI_PCHI_BIN=$PWD/.demo/target/debug/si-pchi
.demo/venv/bin/pytest
(cd pchi-quilt-companion/web-src && npm ci && npm test && npm run build)
```

- Tests that need PCHI or `si-pchi` are skipped when the variables above are not set. CI sets them.
- **The plugins depend on PCHI and on no other SuperInstance project.** Links to those go into [`interop/`](interop/README.md), which nothing else
  may import. CI checks that a normal build fetches none of them.
- The companion's built page is committed, so that `pip install` needs no Node. Rebuild it when you change `web-src/`.
- A change in what an agent may do, or in how the bridge decides who wins, needs a test that shows the unsafe case.
- Dependencies on other repositories are pinned by commit. After moving a pin, run the demo.
