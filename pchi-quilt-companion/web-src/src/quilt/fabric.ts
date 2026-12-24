// fabric.ts — the cell model and its digest, shared by every renderer. Zero deps.

/** An addressable cell: dials are its state, neighbors are its links. */
export interface Cell { addr: string; dials: number[]; neighbors: string[]; }

// FNV-1a 64 (BigInt), ported from quilt-canvas-tui bridge/fabric.mjs.
const FNV_OFFSET = 0xcbf29ce484222325n;
const FNV_PRIME = 0x100000001b3n;
const U64 = 0xffffffffffffffffn;

/** 64-bit FNV-1a of a string's UTF-16 code units, as 16 hex digits. */
export function fnv1a64(str: string): string {
  let h = FNV_OFFSET;
  for (let i = 0; i < str.length; i++) {
    h ^= BigInt(str.charCodeAt(i));
    h = (h * FNV_PRIME) & U64;
  }
  return h.toString(16).padStart(16, "0");
}

/** The genome of a fabric: the same cells give the same digest, in whatever order they come. */
export function digest(cells: Iterable<Cell>): string {
  const parts = [...cells].sort((x, y) => x.addr.localeCompare(y.addr))
    .map((c) => `${c.addr}:${c.dials.join(",")}:${c.neighbors.join("+")}`);
  return fnv1a64(parts.join("|"));
}

/** Spreadsheet-style address: (0, 0) is A1, (26, 0) is AA1. */
export function address(col: number, row: number): string {
  let letters = "";
  for (let n = col + 1; n > 0; n = Math.floor((n - 1) / 26)) letters = String.fromCharCode(65 + ((n - 1) % 26)) + letters;
  return letters + (row + 1);
}
