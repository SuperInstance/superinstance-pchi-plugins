# Writing and compiling rules

You write what must always hold. `si-pchi` turns it into the `if ... then deny(...)` rules PCHI runs, and refuses to if it cannot do so
exactly.

> **Not running PCHI?** For solving constraints of your own, use
> [constraint-theory-core](https://github.com/SuperInstance/constraint-theory-core) [directly](original-tools.md#constraint-theory-core).

```bash
si-pchi compile-rules venue.toml --out venue-rules.only-pchi
primeswarm-pchi --rules ./venue-rules.only-pchi
```

The conductor reads its rules once, at startup. Compile before doors, not during.

## A spec, line by line

```toml
name = "Main stage"

[[variable]]
name = "entering"                  # what you call it below
path = "show.entering"             # what PCHI calls it
values = ["OPENING", "FINALE"]     # only for text; catches typos, and lets every scene be checked

[[variable]]
name = "lasers"
path = "readiness.lasers"

[[invariant]]
id = "finale-needs-lasers"         # shown in the companion and the post-show report
when = "entering == FINALE"        # optional: only judge it then
require = "lasers == ready"        # what must hold
on_violation = "deny"              # or "escalate": record it, do not refuse
message = "FINALE needs lasers ready"

[[trigger]]                        # not a limit: note something when it happens
id = "peak"
when = "bpm > 120 and kick"
evolve = ["main_screen", "peak_state"]
```

### Paths

| Path | Type | Notes |
|---|---|---|
| `target.parameter` | number | any control parameter a tool sends |
| `readiness.<department>` | `ready`, `degraded`, `not_ready`, `offline`, `unknown` | `unknown` if it never reported |
| `show.entering` | text | makes this a transition rule, judged before the scene changes |
| `show.current` | text | |
| `show.blockers` | number | departments that are not ready |
| `musical_context.bpm`, `.beat` | number | |
| `musical_context.kick`, `.snare` | true or false | write `kick` or `not kick` |
| `musical_context.section` | text | |
| `artist_tracking.position.x`, `.y`, `.z` | number | |
| `equilibrium` | number | |

### Conditions

`==` `!=` `<` `<=` `>` `>=`, `and`, `or`, `not`, parentheses, `x in [0, 60]` (both ends included) and `state in {OPENING, FINALE}`.
`and` binds tighter than `or`. Text needs quotes only if it is not a declared value or has spaces.

## What the compiler checks

| It finds | And |
|---|---|
| invariants that cannot all hold | fails, naming the smallest set in conflict |
| a scene no state would allow the show to enter | fails, naming the scene and the invariants |
| a typo in a path, a value or a name | fails |
| two live numbers compared (`x < y`) | fails: PCHI compares a path with a constant only |
| `show.entering` mixed with an unrelated condition | fails: PCHI judges the two at different moments |
| a rule that can never fire | warns |
| a rule PCHI will evaluate later than you might think | warns |

`--strict` makes warnings fail too. Use it in a build.

Try a failure: `si-pchi compile-rules examples/rules/contradiction.toml --out /tmp/x`

```text
Error: compiling examples/rules/contradiction.toml

Caused by:
    the show could never enter FINALE: no state satisfies `crew-in-place`, `stage-clear`
```

### How it can be sure

The truth of `rate <= 3` changes only at 3. So one value below, one at, and one above each threshold stand for every number there is. The compiler
builds that finite problem, searches it for contradictions, and replays every combination through PCHI's own
evaluator. If an invariant has more than 200,000 combinations it says which check it skipped.

## The files it writes

- `venue-rules.only-pchi`: the rules. The header holds the hash of the spec they came from.
- `venue-rules.only-pchi.map.json`: PCHI signs receipts for `rule_4`. This says which invariant that is. The companion finds it by itself;
  give it to `post-show` with `--rules-map`.

`si-pchi check-rules FILE` parses any rule file, compiled or handwritten, as the conductor will.

## The pre-flight gate

PCHI judges a control value after storing it. If a refused value must never reach the scene, send through the gate:

```bash
si-pchi preflight --rules ./venue-rules.only-pchi      # listens on 127.0.0.1:8890, forwards to 127.0.0.1:8888
```

It drops what an ordinary `deny` rule would refuse, and anything that is not a valid PCHI message, and prints a JSON line for each. Scene
changes pass through: the conductor already judges those first, and it knows every department's readiness.

It protects only the senders you point at it, and it sees only their values. It is a software gate and not a safety system: a laser or a
strobe needs its own interlock.

## Examples

[`strobe-safety.toml`](../examples/rules/strobe-safety.toml) has a limit that depends on brightness, and a warning before it.
[`laser-show.toml`](../examples/rules/laser-show.toml) guards several scenes with several departments.
[`contradiction.toml`](../examples/rules/contradiction.toml) is two sensible rules that together lock the show out of its finale.
