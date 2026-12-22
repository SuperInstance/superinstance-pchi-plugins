import { fitText, QuiltView, viridisCss } from "quilt-canvas";
import { weave, type Cell, type Fabric, type Governance, type Rule, type Snapshot, type Tone } from "./fabric";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const stage = $("stage"), tip = $("tip");
const TONES: Record<Exclude<Tone, "heat" | "plain">, string> = { good: "#0aac23", warning: "#fbb315", serious: "#f18a59", critical: "#dc3c3d", accent: "#6aa9ff" };
const ICONS: Partial<Record<Tone, string>> = { good: "✓", warning: "!", serious: "▲", critical: "✕", accent: "▶" };
const gateIcon: Record<string, string> = { DENY: "✕", ESCALATE: "!", ALLOW: "✓" };

let snap: Snapshot | null = null, gov: Governance | null = null, rules: Rule[] = [], scene: { musical_context: { bpm: number } | null; equilibrium: number } | null = null;
let fabric: Fabric = { cells: [], bands: [], digest: "" };
let error = "";

const el = (tag: string, text = "", cls = "") => { const e = document.createElement(tag); e.textContent = text; if (cls) e.className = cls; return e; };

const view = new QuiltView<Cell>($<HTMLCanvasElement>("c"), {
  fill: (c) => (c.tone === "accent" ? "#1c2f4a" : "#191919"),
  stroke: (c) => (c.tone === "accent" ? TONES.accent : "#474747"),
  paint(ctx, c, { x, y, w, h }) {
    if (c.tone === "heat") { const heat = c.heat ?? 0; ctx.fillStyle = viridisCss(0.25 + 0.75 * heat); ctx.fillRect(x, y + h - 10, w * Math.max(0.06, heat), 10); }
    ctx.fillStyle = "#8f8f8a"; ctx.font = "11px ui-monospace, Menlo, Consolas, monospace"; ctx.textAlign = "right"; ctx.fillText(c.addr, x + w - 10, y + 18); ctx.textAlign = "left";
    ctx.fillStyle = "#f4f4f2"; ctx.font = "600 14px system-ui, sans-serif"; ctx.fillText(fitText(ctx, c.kind === "gate" ? c.title.slice(6) : c.title, w - 46), x + 10, y + 20);
    const icon = ICONS[c.tone];
    let sx = x + 10;
    if (icon) {
      ctx.fillStyle = TONES[c.tone as keyof typeof TONES]; ctx.beginPath(); ctx.arc(x + 18, y + 42, 8, 0, 7); ctx.fill();
      ctx.fillStyle = c.tone === "critical" ? "#ffffff" : "#0b0b0b"; ctx.font = "700 10px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText(icon, x + 18, y + 45.5); ctx.textAlign = "left";
      sx += 22;
    }
    ctx.fillStyle = "#f4f4f2"; ctx.font = "13px system-ui, sans-serif"; ctx.fillText(fitText(ctx, c.status, x + w - 10 - sx), sx, y + 46);
    ctx.fillStyle = "#b9b9b4"; ctx.font = "12px system-ui, sans-serif"; ctx.fillText(fitText(ctx, c.lines[0] ?? "", w - 20), x + 10, y + 70);
  },
  onSelect: () => panel(),
  onHover(c, p) {
    tip.hidden = !c;
    if (!c) return;
    tip.replaceChildren(el("strong", c.title), el("div", c.status), ...c.lines.map((l) => el("div", l)));
    const y = p.y + 14;
    tip.style.left = `${Math.max(4, Math.min(p.x + 14, stage.clientWidth - tip.offsetWidth - 8))}px`;
    tip.style.top = `${y + tip.offsetHeight > stage.clientHeight ? y - tip.offsetHeight - 28 : y}px`;
  },
});
$("fit").addEventListener("click", () => view.fit());

const time = (ms: number) => new Date(ms).toLocaleTimeString([], { hour12: false });

function panel(): void {
  const c = view.selected, d = $("detail");
  d.replaceChildren(...(c ? [el("h2", c.title), el("p", c.status, "status"), ...c.lines.map((l) => el("p", l))] : [el("h2", "Nothing selected"), el("p", "Choose a cell to see what it reads and the receipts behind it.")]));
  if (!gov) return;
  $("log-title").textContent = c?.rules.length ? `Receipts for ${c.title}` : "Governance log";
  $("chain").textContent = `${gov.count ? `${gov.count} receipt${gov.count === 1 ? "" : "s"} in the chain, ${gov.linked ? "links in order" : "with a broken link"}` : "The chain is empty"}. Signatures are not checked here: run pchi-agent-mcp post-show.`;
  const label = (r: string) => rules.find((x) => x.rule === r)?.label ?? r;
  const list = gov.recent.filter((r) => !c?.rules.length || c.rules.includes(r.rule_name)).slice(0, 60);
  $("log").replaceChildren(...(list.length ? list.map((r) => {
    const li = el("li"); li.append(el("span", `${gateIcon[r.gate_state] ?? ""} ${r.gate_state}`), el("span", r.message), el("small", `${time(r.created_unix_ms)}, ${label(r.rule_name)}`)); return li;
  }) : [el("li", "No receipts yet", "none")]));
}

function update(): void {
  if (snap) {
    fabric = weave(snap, rules, gov);
    $("show").textContent = snap.show ?? "Untitled show";
    const c = snap.confidence, mm = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    const facts: [string, string][] = [
      ["Now", snap.current ? `${snap.current}${snap.seconds_in_state === null ? "" : ` for ${mm(snap.seconds_in_state)}`}` : "Not started"], ["Next", snap.next ?? "None"],
      ["Confidence", c ? `${c.score}%${c.denial_penalty_pct ? ` (${c.denial_penalty_pct} off for denials)` : ""}` : "Unknown"],
      ...(scene?.musical_context ? [["Tempo", `${scene.musical_context.bpm.toFixed(0)} BPM`] as [string, string]] : []),
      ["Show digest", fabric.digest.slice(0, 8)],
    ];
    $("facts").replaceChildren(...facts.map(([k, v]) => { const d = el("div"); d.append(el("dt", k), el("dd", v)); return d; }));
  }
  $("link").textContent = error || "Live";
  $("link").className = error ? "bad" : "";
  $("empty").hidden = fabric.cells.length > 0;
  $("empty").textContent = snap ? "The conductor has no plan, no departments and no rules fired yet. They appear here as tools report in." : error || "Connecting to the conductor";
  const head = el("tr"); head.append(...["Cell", "Name", "Status", "Detail"].map((t) => el("th", t)));
  $("table").replaceChildren(head, ...fabric.cells.map((c) => { const r = el("tr"); r.append(...[c.addr, c.title, c.status, c.lines.join(". ")].map((t) => el("td", t))); return r; }));
  view.update(fabric.cells, fabric.bands);
  panel();
}

async function get<T>(path: string): Promise<T> {
  const r = await fetch(`/api/${path}`), body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error ?? `The companion answered ${r.status}`);
  return body;
}

let busy = false, again = false;
async function refresh(): Promise<void> {
  if (busy) { again = true; return; }
  busy = true;
  try {
    [snap, gov] = await Promise.all([get<Snapshot>("state"), get<Governance>("governance")]);
    scene = await get<typeof scene>("scene").catch(() => null);
    error = "";
  } catch (e) {
    // Keep the last picture, but never let it pass for the present.
    error = `${e instanceof TypeError ? "The companion is not answering" : (e as Error).message}${snap ? ". Showing the last known state." : ""}`;
  }
  update();
  setTimeout(() => { busy = false; if (again) { again = false; void refresh(); } }, 200);
}

rules = await get<Rule[]>("rules").catch(() => []);
new EventSource("/api/events").onmessage = () => void refresh();
setInterval(() => void refresh(), 2000);
void refresh();
