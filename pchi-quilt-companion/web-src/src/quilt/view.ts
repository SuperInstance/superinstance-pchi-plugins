// view.ts — QuiltView: an interactive fabric on a <canvas>. Zero deps.
//
// It owns layout, links, pan, zoom, hover, selection and the keyboard. What a cell looks like
// inside is up to the caller, through `paint`.
import type { Cell } from "./fabric";

export interface ViewCell extends Cell {
  /** Grid position. */
  col: number;
  row: number;
  /** What keeps this cell selected when its address changes. Defaults to `addr`. */
  id?: string;
}

export interface Band { row: number; label: string; }
export interface Box { x: number; y: number; w: number; h: number; }

export interface QuiltViewOptions<C extends ViewCell> {
  /** Draw the inside of a cell. The box, its border and the links are already drawn. */
  paint: (ctx: CanvasRenderingContext2D, cell: C, box: Box, state: { hovered: boolean; selected: boolean }) => void;
  /** Fill of the cell's box. */
  fill?: (cell: C) => string;
  /** Border when the cell is neither hovered nor selected. */
  stroke?: (cell: C) => string;
  cellWidth?: number;
  cellHeight?: number;
  gap?: number;
  onSelect?: (cell: C | undefined) => void;
  /** Called as the pointer moves over cells, and with undefined when it leaves them. */
  onHover?: (cell: C | undefined, at: { x: number; y: number }) => void;
}

const BAND = 34, EDGE = 4, MIN_ZOOM = 0.35, MAX_ZOOM = 3;

export class QuiltView<C extends ViewCell> {
  private cells: C[] = [];
  private bands: Band[] = [];
  private readonly ctx: CanvasRenderingContext2D;
  private readonly w: number;
  private readonly h: number;
  private readonly gap: number;
  private pan = { x: 0, y: 0 };
  private zoom = 1;
  private moved = false;
  private queued = 0;
  private hoverId?: string;
  private selectedId?: string;
  private readonly abort = new AbortController();
  private readonly resize: ResizeObserver;

  constructor(private readonly canvas: HTMLCanvasElement, private readonly options: QuiltViewOptions<C>) {
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("this browser gives no 2D canvas");
    this.ctx = ctx;
    this.w = options.cellWidth ?? 168;
    this.h = options.cellHeight ?? 92;
    this.gap = options.gap ?? 20;
    canvas.style.touchAction = "none";
    canvas.style.cursor = "grab";
    if (canvas.tabIndex < 0) canvas.tabIndex = 0;
    this.listen();
    this.resize = new ResizeObserver(() => (this.moved ? this.redraw() : this.fit()));
    this.resize.observe(canvas);
  }

  /** Show these cells. Selection and hover follow each cell's id; the view stays where the user put it. */
  update(cells: C[], bands: Band[] = []): void {
    this.cells = cells;
    this.bands = bands;
    if (this.moved) this.redraw(); else this.fit();
  }

  get selected(): C | undefined { return this.find(this.selectedId); }

  select(cell: C | undefined): void {
    this.selectedId = cell && idOf(cell);
    this.redraw();
    this.options.onSelect?.(cell);
  }

  /** Bring everything into view, and keep doing so until the user next pans or zooms. */
  fit(): void {
    this.moved = false;
    const { clientWidth: w, clientHeight: h } = this.canvas;
    const boxes = this.cells.map((c) => this.box(c));
    const cw = EDGE + Math.max(1, ...boxes.map((b) => b.x + b.w)), ch = EDGE + Math.max(1, ...boxes.map((b) => b.y + b.h));
    this.zoom = clamp(Math.min((w - 48) / cw, (h - 32) / ch), MIN_ZOOM, 1.4);
    this.pan = { x: Math.max(24, (w - cw * this.zoom) / 2), y: Math.max(16, (h - ch * this.zoom) / 2) };
    this.redraw();
  }

  /** Where a cell is, in fabric coordinates. */
  box(c: ViewCell): Box {
    const band = this.bands.length ? BAND : 0;
    return { x: EDGE + c.col * (this.w + this.gap), y: EDGE + band + c.row * (this.h + this.gap + band), w: this.w, h: this.h };
  }

  /** The cell under a point given in CSS pixels from the canvas's top left. */
  cellAt(x: number, y: number): C | undefined {
    const fx = (x - this.pan.x) / this.zoom, fy = (y - this.pan.y) / this.zoom;
    return this.cells.find((c) => { const b = this.box(c); return fx >= b.x && fx <= b.x + b.w && fy >= b.y && fy <= b.y + b.h; });
  }

  redraw(): void {
    if (!this.queued) this.queued = requestAnimationFrame(() => { this.queued = 0; this.draw(); });
  }

  /** Remove every listener. The canvas can be given to a new view afterwards. */
  destroy(): void {
    cancelAnimationFrame(this.queued);
    this.abort.abort();
    this.resize.disconnect();
  }

  private find(id: string | undefined): C | undefined { return id === undefined ? undefined : this.cells.find((c) => idOf(c) === id); }

  private draw(): void {
    const { ctx, canvas } = this, dpr = window.devicePixelRatio || 1;
    const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.setTransform(dpr * this.zoom, 0, 0, dpr * this.zoom, dpr * this.pan.x, dpr * this.pan.y);

    const focus = this.find(this.hoverId) ?? this.selected;
    this.links(focus);
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";
    for (const b of this.bands) {
      const y = this.box({ row: b.row, col: 0 } as ViewCell).y - 10;
      ctx.font = "600 13px system-ui, sans-serif";
      ctx.fillStyle = "#0e0f12"; ctx.fillRect(0, y - 14, ctx.measureText(b.label).width + 10, 19);
      ctx.fillStyle = "#b9b9b4"; ctx.fillText(b.label, EDGE, y);
    }
    for (const c of this.cells) {
      const b = this.box(c), hovered = idOf(c) === this.hoverId, selected = idOf(c) === this.selectedId;
      ctx.beginPath(); ctx.roundRect(b.x, b.y, b.w, b.h, 4);
      ctx.fillStyle = this.options.fill?.(c) ?? "#191919"; ctx.fill();
      ctx.save(); ctx.clip();
      this.options.paint(ctx, c, b, { hovered, selected });
      ctx.restore();
      ctx.beginPath(); ctx.roundRect(b.x, b.y, b.w, b.h, 4);
      ctx.lineWidth = hovered || selected ? 2 : 1;
      ctx.strokeStyle = hovered || selected ? "#f4f4f2" : this.options.stroke?.(c) ?? "#474747"; ctx.stroke();
    }
  }

  private links(focus: C | undefined): void {
    const { ctx } = this, by = new Map(this.cells.map((c) => [c.addr, c]));
    for (const c of this.cells) for (const n of c.neighbors) {
      const o = by.get(n);
      if (!o || o === c || (o.neighbors.includes(c.addr) && o.addr < c.addr)) continue; // a mutual link is one line
      const a = this.box(c), b = this.box(o), lit = focus === c || focus === o;
      ctx.strokeStyle = lit ? "#f4f4f2" : "#5a5a58";
      ctx.lineWidth = lit ? 2 : 1.25;
      ctx.beginPath();
      if (a.y === b.y) {
        ctx.moveTo(Math.min(a.x, b.x) + a.w, a.y + a.h / 2); ctx.lineTo(Math.max(a.x, b.x), a.y + a.h / 2);
      } else {
        const [t, u] = a.y < b.y ? [a, b] : [b, a], y1 = t.y + t.h, mid = (y1 + u.y) / 2;
        ctx.moveTo(t.x + t.w / 2, y1); ctx.bezierCurveTo(t.x + t.w / 2, mid, u.x + u.w / 2, mid, u.x + u.w / 2, u.y);
      }
      ctx.stroke();
    }
  }

  private listen(): void {
    const el = this.canvas, signal = this.abort.signal;
    const at = (e: MouseEvent) => { const r = el.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
    const hover = (c: C | undefined, p: { x: number; y: number }) => {
      const id = c && idOf(c);
      if (id !== this.hoverId) { this.hoverId = id; this.redraw(); }
      this.options.onHover?.(c, p);
    };
    let drag: { x: number; y: number; far: boolean } | null = null;
    el.addEventListener("pointerdown", (e) => { if (e.button === 0) { drag = { ...at(e), far: false }; el.setPointerCapture(e.pointerId); } }, { signal });
    el.addEventListener("pointermove", (e) => {
      const p = at(e);
      if (!drag) { const c = this.cellAt(p.x, p.y); el.style.cursor = c ? "pointer" : "grab"; return hover(c, p); }
      const dx = p.x - drag.x, dy = p.y - drag.y;
      if (!drag.far && Math.hypot(dx, dy) < 4) return; // a click that shook
      if (!drag.far) hover(undefined, p);
      drag = { ...p, far: true };
      this.moved = true; this.pan.x += dx; this.pan.y += dy;
      el.style.cursor = "grabbing"; this.redraw();
    }, { signal });
    el.addEventListener("pointerup", (e) => { const p = at(e); if (drag && !drag.far) this.select(this.cellAt(p.x, p.y)); drag = null; el.style.cursor = "grab"; }, { signal });
    el.addEventListener("pointercancel", () => { drag = null; }, { signal });
    el.addEventListener("pointerleave", (e) => hover(undefined, at(e)), { signal });
    el.addEventListener("wheel", (e) => {
      e.preventDefault();
      const p = at(e), z = clamp(this.zoom * Math.exp(-e.deltaY / 500), MIN_ZOOM, MAX_ZOOM);
      this.pan = { x: p.x - ((p.x - this.pan.x) * z) / this.zoom, y: p.y - ((p.y - this.pan.y) * z) / this.zoom };
      this.zoom = z; this.moved = true; this.redraw();
    }, { signal, passive: false });
    el.addEventListener("keydown", (e) => {
      if (e.key === "Escape") return this.select(undefined);
      const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      if (!step) return;
      e.preventDefault();
      const next = neighborInDirection(this.cells, this.selected, step[0], step[1]);
      if (next) this.select(next);
    }, { signal });
  }
}

/** The nearest cell one arrow key away, or the first cell if there is nowhere to start from. */
export function neighborInDirection<C extends ViewCell>(cells: C[], from: C | undefined, dx: number, dy: number): C | undefined {
  if (!from) return cells[0];
  const ahead = cells.filter((c) => dx ? c.row === from.row && Math.sign(c.col - from.col) === dx : Math.sign(c.row - from.row) === dy);
  const far = (c: C) => Math.abs(c.row - from.row) * 1000 + Math.abs(c.col - from.col);
  return ahead.sort((a, b) => far(a) - far(b))[0];
}

/** Text cut with an ellipsis to fit `width` in the context's current font. */
export function fitText(ctx: CanvasRenderingContext2D, text: string, width: number): string {
  if (ctx.measureText(text).width <= width) return text;
  const chars = [...text];
  while (chars.length && ctx.measureText(chars.join("") + "…").width > width) chars.pop();
  return chars.join("") + "…";
}

const idOf = (c: ViewCell): string => c.id ?? c.addr;
const clamp = (v: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, v));
