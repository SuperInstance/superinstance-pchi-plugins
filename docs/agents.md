# Agents that propose

An agent can read the show, rehearse an idea and propose it. A person approves it in PCHI Studio, on the Live tab under **Waiting for you**.
Nothing changes until then.

> **Not running PCHI?** For matching phrases in a program of your own, use [cudaclaw](https://github.com/SuperInstance/cudaclaw) (Python) or
> [pincher](https://github.com/SuperInstance/pincher) (a command) [directly](original-tools.md#cudaclaw).

You need a running Studio runtime, `pchi-mcp`, and this package:

```bash
export PCHI_EDIT_KEY=...            # for the people who approve, never for the agent
pchi-studio-api show.pchi --governance ./governance --memory ./memory.db
export PCHI_MCP_BIN=/path/to/pchi-mcp
```

## Four ways to bring an agent

### 1. Teach a phrase

For requests you hear every night. No model, no network, the same answer every time.

```bash
pchi-agent-mcp teach "bring the intro lights in later" \
  --scene INTRO --lane lighting --cue l1 --at-ms 2500 --said "the haze needs longer"
pchi-agent-mcp run "bring the intro lights in later"
```

The phrases are in `pchi-goals.json`, which you can read and edit. Politeness makes no difference: "could you bring the intro lights in later,
please?" finds it. Any other difference does. "Do **not** bring the lights in later", "... earlier" and "... the outro lights ..." are spelled almost the same,
so nothing is proposed for them, and "delay the lamps" is not understood at all. Teach a second phrase, or use a model for that.

If you already use pincher or cudaclaw, `--agent` puts one of them in place of the built-in matcher, for `teach` and for `run`:

| `--agent` | Needs | Two phrases are equally close | Phrases kept in |
|---|---|---|---|
| `phrases` (default) | nothing | declines | `pchi-goals.json` |
| `cudaclaw` | `pip install '.[cudaclaw]'` | declines | the same file |
| `pincher` | the `pincher` program, in `PINCHER_BIN` | takes the nearer | its SQLite database |

### 2. Use a local model

Any server with an OpenAI-compatible chat API and tool calling: Ollama, llama.cpp, vLLM, LM Studio.

```bash
export SI_LLM_URL=http://127.0.0.1:11434/v1 SI_LLM_MODEL=<a model that can call tools>
pchi-agent-mcp run "the drop feels early, can we give it another second?"
```

The loop ends at the first proposal, or when the model says there is nothing to propose, or after 12 steps. It is tested with a scripted model
that misbehaves; how good the proposals are depends on yours.

`run` without `--agent` tries what has been taught first (the phrases, then a pincher database if there is one) and asks the model only if
nothing matches.

### 3. Connect an MCP client

```bash
pchi-agent-mcp config
```

prints the settings to paste into any client that speaks MCP. It starts `pchi-agent-mcp serve`, which is `pchi-mcp` seen through the gate.

### 4. Write your own

[`examples/agents/late_cue_agent.py`](../examples/agents/late_cue_agent.py) finds cues that crowd each other and proposes to space them out. The
core of it:

```python
client = McpClient(server_command("127.0.0.1:3100", "spacing"))
gate = Gate(client, "spacing", max_proposals=1)
show = gate.call("pchi_show", {})
propose(gate, {"scene": "INTRO", "lane": "audio", "cue": "a1", "at_ms": 900, "said": "too close to l1"})
```

## What holds an agent back

**PCHI's runtime is the guarantee.** It knows the request comes from an agent and refuses to let one press GO, arm anything, edit, or approve,
even with the operator's key.

The gate adds:

- a **closed list of tools**, so one added to PCHI later is not offered until somebody has looked at it here;
- **no operator secrets**: `PCHI_EDIT_KEY` and the like are removed from the environment of every process it starts;
- **a check at the start** that the runtime does take it for an agent, and one after each proposal that it is listed as pending;
- **a limit** of five proposals a run, because a person has to read each one.

`pchi_stop_lasers` and `pchi_stop_motion` are not proposals: they act at once. PCHI allows them to agents because they only make things safer. Here
they are off unless you pass `--allow-safety-stops`. They are network requests, not an emergency stop.

## Exit codes of `run`

0: proposed. 3: nothing to propose. 1: something went wrong.
