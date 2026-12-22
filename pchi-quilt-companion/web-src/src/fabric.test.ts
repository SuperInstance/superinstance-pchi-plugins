import assert from "node:assert/strict";
import test from "node:test";
import { fires, weave, type Rule, type Snapshot } from "./fabric";

const dept = (name: string, status: string) => ({ name, status, detail: null, source_id: "s", seconds_since_seen: 1 });
const snap = (o: Partial<Snapshot> = {}): Snapshot => ({
  show: "S", plan: ["PRE", "FINALE"], current: "PRE", next: "FINALE", seconds_in_state: 1, departments: [dept("lasers", "ready")],
  confidence: null, blockers: [], recent_denials: [], history: [], ...o,
});
const entering = { path: "show.entering", op: "==", value: "FINALE" };
const rule = (o: Partial<Rule> = {}): Rule => ({
  rule: "rule_1", label: "finale", terms: [entering, { path: "readiness.lasers", op: "!=", value: "ready" }], connectors: ["and"], action: "deny", message: "no", ...o,
});
const gate = (s: Snapshot, r = [rule()]) => weave(s, r, null).cells.find((c) => c.kind === "gate")!;

test("a gate follows readiness, and silence keeps it shut", () => {
  assert.equal(gate(snap()).status, "Open");
  assert.equal(gate(snap({ departments: [dept("lasers", "offline")] })).status, "Would refuse");
  const silent = weave(snap({ departments: [] }), [rule()], null);
  assert.equal(silent.cells.find((c) => c.kind === "gate")!.status, "Would refuse");
  assert.equal(silent.cells.find((c) => c.title === "lasers")!.status, "Never reported");
});

test("a gate that reads what /state does not carry does not claim to be open", () => {
  const r = rule({ terms: [entering, { path: "musical_context.bpm", op: ">", value: 1 }] });
  assert.equal(fires(r, "FINALE", snap()), null);
  assert.equal(gate(snap(), [r]).status, "Depends");
});

test("connectors run left to right, as in PCHI", () => {
  const t = (value: string) => ({ path: "show.current", op: "==", value });
  assert.equal(fires(rule({ terms: [t("PRE"), t("x"), t("x")], connectors: ["or", "and"] }), "FINALE", snap()), false);
});

test("receipts are counted per invariant, and unknown rules still show", () => {
  const gov = { count: 5, verifying_key: "", linked: true, recent: [], by_rule: [{ rule: "rule_1", gate: "DENY", count: 3 }, { rule: "rule_9", gate: "ALLOW", count: 2 }] };
  const rules = weave(snap(), [rule(), rule({ rule: "rule_2" })], gov).cells.filter((c) => c.kind === "rule");
  assert.deepEqual(rules.map((c) => [c.title, c.status]), [["finale", "3 × DENY"], ["rule_9", "2 × ALLOW"]]);
});

test("two conductors that agree have one digest, whoever reported", () => {
  const other = snap({ departments: [dept("show-sync", "degraded"), { ...dept("lasers", "ready"), source_id: "smartcrdt:b:lasers" }] });
  assert.equal(weave(snap(), [], null).digest, weave(other, [], null).digest);
  assert.notEqual(weave(snap(), [], null).digest, weave(snap({ current: "FINALE" }), [], null).digest);
});

test("an empty conductor and an unplanned state both draw", () => {
  assert.equal(weave(snap({ plan: [], current: null, next: null, departments: [] }), [], null).cells.length, 0);
  assert.equal(weave(snap({ current: "ENCORE", next: null }), [], null).cells.filter((c) => c.kind === "state").length, 3);
});
