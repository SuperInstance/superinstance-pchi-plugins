# Agents that propose

An agent can read the show, rehearse an idea and propose it. A person approves it in PCHI Studio, on the Live tab under **Waiting for you**.
Nothing changes until then.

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

`--agent pincher` (the default for `teach`) uses pincher's reflex store. `--agent cudaclaw` keeps the phrases in a JSON file you can read and
edit, and needs only `pip install 'superinstance-pchi-plugins[cudaclaw]'`.

| | pincher | cudaclaw |
|---|---|---|
| Needs | the `pincher` program | a Python package |
| Two taught phrases are equally close | takes the nearer | declines |
| Phrases kept in | a SQLite database | `pchi-goals.json` |

Without pincher's ONNX model, both compare words and not meaning. "Delay the lamps" will not find "bring the lights in later".

### 2. Use a local model

Any server with an OpenAI-compatible chat API and tool calling: Ollama, llama.cpp, vLLM, LM Studio.

```bash
export SI_LLM_URL=http://127.0.0.1:11434/v1 SI_LLM_MODEL=<a model that can call tools>
pchi-agent-mcp run "the drop feels early, can we give it another second?"
```

The loop ends at the first proposal, or when the model says there is nothing to propose, or after 12 steps. It is tested with a scripted model
that misbehaves; how good the proposals are depends on yours.

`run` without `--agent` tries what has been taught first and asks the model only if nothing matches.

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
