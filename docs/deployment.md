# Putting it on a show

Try each piece in rehearsal. None of this replaces a hardware interlock, an emergency stop, or a person with the authority to stop the show.

## A two-machine setup

| Machine | Runs |
|---|---|
| **foh** | `primeswarm-pchi`, `pchi-studio-api`, `si-pchi preflight`, a bridge, the companion |
| **backup** | `primeswarm-pchi` with the same rule file, a bridge, a companion |
| **an office laptop** | the witness |

## Install

```bash
git clone https://github.com/SuperInstance/superinstance-pchi-plugins && cd superinstance-pchi-plugins
cargo install --locked --path pchi-constraint-compiler
sudo python3 -m venv /opt/pchi-plugins && sudo /opt/pchi-plugins/bin/pip install '.[cudaclaw]'
```

PCHI itself is built from its own repository: `cargo build --release -p primeswarm-pchi -p pchi-studio-api`.

## Before doors

1. **Compile the rules** with `--strict`, copy the `.only-pchi` file and its `.map.json` to both machines, and compare checksums.
2. **Start the conductors.** Write down each `verifying_key`.
3. **Start the bridges** with tonight's `--session`. `show-sync` should be ready on both.
4. **Start the witness.**
5. **Compare digests** on the two companions.
6. **Pull the cable** between the machines. Check that both say so, and that both recover.

Units to start from: [bridge](../examples/deploy/pchi-smartcrdt-bridge.service), [witness](../examples/deploy/pchi-witness.service).

## After

```bash
pchi-agent-mcp post-show --expect-key <foh's key> --witness witness.jsonl --rules-map venue-rules.only-pchi.map.json
pchi-agent-mcp post-show --from-runtime http://127.0.0.1:3100
```

## Ports

| Port | Program | Reachable from |
|---|---|---|
| 8888/udp, 8889, 3000 | conductor | its own machine only, always |
| 3100 | Studio runtime | its own machine, unless `--bind` |
| 8890/udp | pre-flight | its own machine, unless `--listen` |
| 8899 | bridge (your choice) | peers; needs the secret |
| 3200 | companion | its own machine, unless `--bind`; then needs the password |

## Secrets

| Variable | Who needs it |
|---|---|
| `PCHI_DASHBOARD_PASSWORD` | the conductor, the bridge, the companion, post-show, the witness |
| `PCHI_BRIDGE_SECRET` | every bridge, the same value |
| `PCHI_EDIT_KEY` | the runtime, and the people who approve. Never an agent |
| `PCHI_TOKEN`, `PCHI_AGENT_KEY` | the adapter, if your runtime uses them |

All of them come from the environment. None is ever written to a log or a file here.
