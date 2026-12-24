# Troubleshooting

## Rules

**"the show could never enter ..."** Two or more invariants contradict each other in that scene. The message names the smallest set that does.
Change one of them.

**"mixes a condition on show.entering with one that is not about a transition"** PCHI judges the two at different moments. Move the scene into `when`,
or write two invariants.

**A limit does not fire.** Has anything sent that parameter yet? A comparison with a value nobody has sent is false. Check the path is exactly
`target_id.parameter` as the tool sends it.

**A denied value still changed the scene.** The conductor judges control values after storing them. Send through
[pre-flight](rules.md#the-pre-flight-gate).

## Bridge

**"no conductor at http://127.0.0.1:3000"** It keeps trying. If the conductor is running, is the bridge on the same machine?

**"the conductor wants a password"** Set `PCHI_DASHBOARD_PASSWORD`.

**`show-sync` is degraded: "no link to ..."** The peer cannot be reached, or refused this bridge. The other bridge's log says why: a different
`--session`, a different secret, or the same `--node` twice.

**`show-sync` is degraded: "this conductor's rules refuse ..."** The peers agree on a scene this conductor will not enter. Fix the readiness it asks
for, or change scene.

**It will not start: "set PCHI_BRIDGE_SECRET"** The address can be reached from other machines, and whoever connects can move the show.

**The wrong side won after a partition.** Compare the clocks (`date -u` on both).

## Agents

**"pchi-mcp not found"** Build it in pchi-studio with `cargo build -p pchi-studio-api` and set `PCHI_MCP_BIN` to its full path.

**"is too old: it needs the `match` command"** Build pincher from the commit in `run_integration_demo.sh`, or leave out `--agent pincher` to use the built-in matcher.

**"cannot reach the PCHI runtime"** `pchi-studio-api` is a different program from the conductor, on port 3100. Start it with a show file.

**"the runtime takes this client for ..., not an agent"** The adapter stops, because an edit would be applied at once. Check `PCHI_AGENT_KEY` belongs
to a roster entry with the role `agent`.

**"there is no cue ..."** List the ids: `curl -s 127.0.0.1:3100/state`, under `definition`.

## Companion

**"no answer from the conductor"** The page keeps the last state it had and says so. Is the conductor running on `--host`?

**Rules are called `rule_1`, `rule_2`.** The `.map.json` is not beside the rule file. Copy it there, or use `--rules-map`.

## Demo

**"could not make a network namespace"** Ubuntu 23.10 and later restrict them. To allow them until the next restart:
`sudo sysctl kernel.apparmor_restrict_unprivileged_userns=0`

**Something failed.** The demo keeps its logs and prints where they are.
