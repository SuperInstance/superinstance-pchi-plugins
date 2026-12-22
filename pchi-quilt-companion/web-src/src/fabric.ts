// The show as a quilt-canvas fabric: cells with an address, dials and neighbours.
import { address, fnv1a64, type Band, type ViewCell } from "quilt-canvas";

export interface Department { name: string; status: string; detail: string | null; source_id: string; seconds_since_seen: number | null }
export interface Snapshot {
  show: string | null; plan: string[]; current: string | null; next: string | null; seconds_in_state: number | null;
  departments: Department[]; confidence: { score: number; readiness_pct: number; denial_penalty_pct: number } | null;
  blockers: string[]; recent_denials: { at: string; message: string }[]; history: { state: string; entered_at: string; source_id: string }[];
}
export interface Term { path: string; op: string; value: string | number | boolean }
export interface Rule { rule: string; label: string; terms: Term[]; connectors: string[]; action: string; message: string }
export interface Receipt { receipt_id: string; rule_name: string; gate_state: string; message: string; created_unix_ms: number; state_snapshot_hash: string }
export interface Governance { count: number; verifying_key: string; linked: boolean; by_rule: { rule: string; gate: string; count: number }[]; recent: Receipt[] }

export type Tone = "good" | "warning" | "serious" | "critical" | "plain" | "accent" | "heat";
export interface Cell extends ViewCell {
  kind: "state" | "gate" | "department" | "rule";
  title: string; status: string; tone: Tone; heat?: number; lines: string[]; rules: string[];
}
export interface Fabric { cells: Cell[]; bands: Band[]; digest: string }

const ENTERING = "show.entering";

function compare(a: string | number | boolean | undefined, op: string, b: string | number | boolean): boolean {
  if (typeof a !== typeof b || a === undefined) return false; // as PCHI: a path with no value satisfies nothing
  switch (op) {
    case "==": return a === b;
    case "!=": return a !== b;
    default: return typeof a === "number" && typeof b === "number" && { ">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b }[op as ">"];
  }
}

/** Would this rule fire if the show tried to enter `state` now? null: it reads something /state does not say. */
export function fires(rule: Rule, state: string, snap: Snapshot): boolean | null {
  let result = false, unknown = false;
  rule.terms.forEach((t, i) => {
    let v: string | number | undefined;
    if (t.path === ENTERING) v = state;
    else if (t.path === "show.current") v = snap.current ?? undefined;
    else if (t.path === "show.blockers") v = snap.departments.filter((d) => d.status !== "ready").length;
    else if (t.path.startsWith("readiness.")) v = snap.departments.find((d) => d.name === t.path.slice(10))?.status ?? "unknown";
    else unknown = true;
    const hit = compare(v, t.op, t.value);
    result = i === 0 ? hit : rule.connectors[i - 1] === "or" ? result || hit : result && hit; // left to right, as PCHI
  });
  return unknown ? null : result;
}

const addr = address;
const STATUS: Record<string, [string, Tone]> = {
  ready: ["Ready", "good"], degraded: ["Degraded", "warning"], not_ready: ["Not ready", "serious"], offline: ["Offline", "critical"],
};
const text = (r: Rule) => r.terms.map((t, i) => (i ? ` ${r.connectors[i - 1]} ` : "") + `${t.path} ${t.op} ${t.value}`).join("");

export function weave(snap: Snapshot, rules: Rule[], gov: Governance | null): Fabric {
  const cells: Cell[] = [];
  const bands: Fabric["bands"] = [];
  const guards = (s: string) => rules.filter((r) => r.action === "deny" && r.terms.some((t) => t.path === ENTERING && t.op === "==" && t.value === s));

  // States the plan does not name still happen: an operator can enter anything.
  const states = [...snap.plan];
  for (const s of [snap.current, snap.next]) if (s && !states.includes(s)) states.push(s);
  const at = snap.current ? states.indexOf(snap.current) : -1;
  const row = { state: 0, gate: 1, dept: states.some((s) => guards(s).length) ? 2 : 1 };

  const depts = snap.departments.map((d) => d.name);
  for (const r of rules) for (const t of r.terms) {
    const name = t.path.startsWith("readiness.") ? t.path.slice(10) : null;
    if (name && !depts.includes(name)) depts.push(name);
  }
  const deptAddr = (n: string) => addr(depts.indexOf(n), row.dept);

  if (states.length) bands.push({ row: row.state, label: "Plan" });
  states.forEach((s, i) => {
    const here = i === at, link = [i > 0 ? addr(i - 1, 0) : "", i < states.length - 1 ? addr(i + 1, 0) : ""].filter(Boolean);
    const g = guards(s);
    cells.push({
      addr: addr(i, 0), kind: "state", col: i, row: 0, title: s, tone: here ? "accent" : "plain",
      status: here ? "On now" : s === snap.next ? "Next" : at >= 0 && i < at ? "Done" : "Ahead",
      lines: snap.plan.includes(s) ? [] : ["Not in the plan"], dials: [i, here ? 1 : 0], neighbors: g.length ? [...link, addr(i, 1)] : link, rules: [],
    });
    if (!g.length) return;
    const verdicts = g.map((r) => fires(r, s, snap));
    const shut = g.filter((_, k) => verdicts[k]);
    const unsure = verdicts.includes(null);
    const reads = [...new Set(g.flatMap((r) => r.terms.filter((t) => t.path.startsWith("readiness.")).map((t) => t.path.slice(10))))];
    cells.push({
      addr: addr(i, 1), kind: "gate", col: i, row: 1, title: `Gate: ${s}`,
      status: shut.length ? "Would refuse" : unsure ? "Depends" : "Open", tone: shut.length ? "critical" : unsure ? "warning" : "good",
      lines: [...new Set((shut.length ? shut : g).map((r) => r.message)), ...(unsure ? ["Reads values that GET /state does not carry"] : [])],
      dials: [shut.length], neighbors: [addr(i, 0), ...reads.map(deptAddr)], rules: g.map((r) => r.rule),
    });
  });
  if (row.dept === 2) bands.push({ row: 1, label: "Gates" });

  if (depts.length) bands.push({ row: row.dept, label: "Departments" });
  depts.forEach((n, i) => {
    const d = snap.departments.find((x) => x.name === n);
    const [status, tone] = d ? STATUS[d.status] ?? [d.status, "plain"] : ["Never reported", "critical"] as [string, Tone];
    cells.push({
      addr: addr(i, row.dept), kind: "department", col: i, row: row.dept, title: n, status, tone,
      lines: d ? [d.detail ?? "", d.seconds_since_seen === null ? "" : `Heard ${d.seconds_since_seen.toFixed(0)} s ago`, `Source ${d.source_id}`].filter(Boolean) : ["A rule needs this department, and it has not spoken"],
      dials: [["ready", "degraded", "not_ready", "offline"].indexOf(d?.status ?? "") + 1], neighbors: [], rules: [],
    });
  });

  // One cell per invariant; the conductor's receipts count its compiled rules separately.
  const names = new Map<string, { label: string; rules: string[]; lines: string[]; n: number; gates: Set<string> }>();
  for (const r of rules) {
    const e = names.get(r.label) ?? { label: r.label, rules: [], lines: [r.message], n: 0, gates: new Set<string>() };
    e.rules.push(r.rule); e.lines.push(`If ${text(r)}`); names.set(r.label, e);
  }
  for (const c of gov?.by_rule ?? []) {
    let e = [...names.values()].find((x) => x.rules.includes(c.rule));
    if (!e) names.set(c.rule, e = { label: c.rule, rules: [c.rule], lines: [], n: 0, gates: new Set() });
    e.n += c.count; e.gates.add(c.gate);
  }
  const most = Math.max(1, ...[...names.values()].map((e) => e.n));
  const ruleRow = depts.length || states.length ? row.dept + 1 : 0;
  if (names.size) bands.push({ row: ruleRow, label: "Rules fired" });
  [...names.values()].forEach((e, i) => cells.push({
    addr: addr(i, ruleRow), kind: "rule", col: i, row: ruleRow, title: e.label, tone: e.n ? "heat" : "plain", heat: Math.log1p(e.n) / Math.log1p(most),
    status: e.n ? `${e.n} × ${[...e.gates].join(", ")}` : "Never fired", lines: e.lines.filter(Boolean), dials: [e.n], neighbors: [], rules: e.rules,
  }));

  // Of the show only, not of this conductor's receipts or of who reported what: two conductors that agree on the show
  // have the same digest.
  const agreed = [snap.show ?? "", snap.plan.join("+"), snap.current ?? "", ...snap.departments.filter((d) => d.name !== "show-sync").map((d) => `${d.name}:${d.status}`).sort()];
  for (const c of cells) c.id = `${c.kind}/${c.title}`; // selection follows a department even when others join before it
  return { cells, bands, digest: fnv1a64(agreed.join("|")) };
}
