# Bridging conductors

Run one bridge beside each conductor. They keep the plan, the current scene and every department's readiness the same on all of them, over links
that come and go.

> **Not running PCHI?** For keeping your own data in step, use [SmartCRDT](https://github.com/SuperInstance/SmartCRDT) [directly](original-tools.md#smartcrdt).

```bash
export PCHI_BRIDGE_SECRET="$(openssl rand -hex 32)"    # the same value on every machine
pchi-smartcrdt-bridge --node foh    --session friday --listen 0.0.0.0:8899 --peer backup.local:8899
pchi-smartcrdt-bridge --node backup --session friday --listen 0.0.0.0:8899 --peer foh.local:8899
```

One of the two needs to reach the other. If both can, list both: either link is enough. For more than two, let every bridge dial every other; a
chain works too, because changes and liveness are passed on.

## What happens when

| | |
|---|---|
| **Somebody changes the scene on one conductor** | The others follow, normally within a fraction of a second. |
| **The link breaks** | Each conductor carries on alone. Departments on the far side go `not_ready`, then `offline`. `show-sync` goes degraded and says who is missing. |
| **Both sides change scene while apart** | When the link returns, **the later change wins on both, and one conductor moves.** |
| **A conductor's rules refuse the agreed scene** | It stays where it is. `show-sync` says why. The bridge asks again when readiness changes, or after 30 seconds. |
| **A conductor restarts** | It comes back empty, and the bridge gives it the plan, scene and readiness again. |
| **A bridge restarts** | It reads its log and carries on. A change made meanwhile is dated when it happened. |
| **A department stops** | It goes offline everywhere. The bridge does not keep it alive. |

### Before you rely on it

- **Decide whether you want a conductor to move by itself when a link heals.** If not, do not bridge it: watch it with the companion instead.
- **Run NTP.** Changes made in contact are always ordered correctly. Changes made apart are ordered by the machines' clocks.
- **Use a new `--session` for each show.** Bridges in different sessions refuse each other, so a machine left over from yesterday cannot join.

## What is not carried

Control parameters, scene objects, tempo, tracking and governance receipts. Each conductor keeps its own chain, for what its own rules decided.

## Security

A peer can move the show, so any address beyond the machine itself needs `PCHI_BRIDGE_SECRET`. Every frame is authenticated and cannot be
replayed. **Nothing is encrypted**: cross a network you do not trust inside WireGuard or an SSH tunnel.

## Options

| Option | Default | |
|---|---|---|
| `--node` | the host name | unique among the peers |
| `--session` | `show` | must match |
| `--listen`, `--peer` | none | `HOST:PORT` or `unix:PATH`; repeat `--peer` |
| `--log-dir` | `./smartcrdt-log` | one file per session and node |
| `--stale-hours` | 12 | an older log is set aside, not replayed |
| `--department` | `show-sync` | what the bridge reports itself as; `''` for nothing |
| `--host`, `--http-port`, `--feed-port`, `--udp-port` | PCHI's | |

`show-sync` counts towards the conductor's confidence like any department. Use `--department ''` if you would rather it did not.

## How it works

Every change is an entry `[origin, sequence, stamp, key, value]` in a grow-only set (`GSet`). For each key a last-writer-wins register
(`LWWRegister`) picks the entry with the highest stamp. Stamps are a hybrid logical clock: wall-clock time, pushed past everything already
seen. A `VectorClock` says what each peer has, so a returning link sends only what is missing.

Two bridges holding the same entries therefore read the same show, in whatever order the entries came. The tests check that with random
histories, and [the demo](../README.md#see-it-work) with real conductors.
