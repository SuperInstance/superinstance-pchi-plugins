# Checking governance after the show

PCHI signs a receipt each time a rule fires or a decision is made, and chains them together. These tools save that chain and check it with
PCHI's own offline verifier.

```bash
export PCHI_STUDIO_DIR=/path/to/pchi-studio        # for scripts/verify_governance_chain.py
pchi-agent-mcp post-show \
  --expect-key 3f9c...                             \
  --witness witness.jsonl                          \
  --rules-map venue-rules.only-pchi.map.json
```

It exits with 0 only if everything holds, so it can end a script. The export is kept in `governance-exports/`.

There are two chains. The conductor's (the default) holds rule decisions. The runtime's holds proposals, approvals and refusals:
`post-show --from-runtime http://127.0.0.1:3100`.

## Three questions, three checks

| Question | Answered by |
|---|---|
| Is each receipt in this export intact and signed? | PCHI's verifier |
| Signed by *our* conductor? | `--expect-key` |
| Is anything missing that was there during the show? | `--witness` |

**Write down the key.** The conductor prints `Governance log verifying_key: ...` when it starts. The export carries a key too, but whoever made the
export chose it.

**Run a witness.** A verifier can only judge what is in front of it. During the show, on another machine:

```bash
ssh -N -L 3000:127.0.0.1:3000 foh &                # the conductor listens on its own machine only
pchi-agent-mcp witness --out witness.jsonl
```

Every few seconds it notes how long the chain is and a hash of all of it. Afterwards, `--witness` compares. If the chain changes under the witness
while it is watching, it says so and stops. It resumes after a restart, and waits for a conductor that is restarting.

A witness knows nothing about receipts written after it last looked, and is only as independent as the machine it is on. Keep it where the
people who run the show cannot write. There is a [systemd unit](../examples/deploy/pchi-witness.service).

## Reading the result

```json
{
  "ok": true,
  "receipts": 2,
  "key_pinned": true,
  "witnessed": true,
  "problems": [],
  "decisions": [
    {"gate": "DENY", "rule": "strobe-limit", "message": "Strobe faster than 3 Hz", "times": 1},
    {"gate": "DENY", "rule": "finale-needs-lasers", "message": "FINALE needs lasers ready and visuals at least degraded", "times": 1}
  ]
}
```

- An **empty chain** is reported as a problem: there is nothing to verify. If no rule fired, that is expected.
- A receipt says what the conductor decided. It does not say what a laser did.
