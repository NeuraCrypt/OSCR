// The text of one file, read from its digest lot (public/scripts/NN.json) at build time, without
// keeping the lots in memory.
//
// A digest lot is one JSON object keyed by sha256, each value an object whose first field is the
// file's text: {"<sha256>":{"text":"...","language":...},...} (website/scripts/data.mjs writes it
// with JSON.stringify). Until 2026-12-03 the build parsed every lot it touched and kept it for the
// whole build: on the whole stock (1,024 lots, 10 GB) that went over the 16 GiB heap and the build
// died ("Ineffective mark-compacts near heap limit") every night from 2026-12-01.
//
// Now a lot is read ONCE as bytes, and only where each text starts and ends is kept (a few numbers
// per file). A text is then read from the file by its byte range and decoded when it is asked for.
// UTF-8 never puts the bytes of `"` or `\` inside a multi-byte character, so the scan over bytes
// finds the same string ends as a JSON parser. A lot the scan cannot read is parsed whole instead,
// for that one call, and not kept.

import { closeSync, existsSync, mkdirSync, openSync, readFileSync, readSync, renameSync, statSync, writeFileSync } from "node:fs";

const QUOTE = 0x22;
const BACKSLASH = 0x5c;
const OPEN = Buffer.from('":{"text":"', "latin1");
const HEX = /^[0-9a-f]{64}$/;

/** sha256 -> [start, end): the bytes of the JSON string literal's content (between its quotes). */
export type LotIndex = Map<string, [number, number]>;

/** Where each text of a lot starts and ends, or null when the bytes are not in the expected shape. */
export function indexLot(buf: Buffer): LotIndex | null {
  const index: LotIndex = new Map();
  let at = 0;
  while (true) {
    const hit = buf.indexOf(OPEN, at);
    if (hit < 0) break;
    // The key: `"` + 64 hex digits right before `":{"text":"`, after `{` or `,`.
    const keyStart = hit - 64;
    if (keyStart < 2 || buf[keyStart - 1] !== QUOTE) return null;
    const before = buf[keyStart - 2];
    if (before !== 0x7b && before !== 0x2c) return null;
    const sha = buf.toString("latin1", keyStart, hit);
    if (!HEX.test(sha)) return null;
    const start = hit + OPEN.length;
    // The closing quote: the first `"` preceded by an even number of backslashes.
    let end = start;
    while (true) {
      end = buf.indexOf(QUOTE, end);
      if (end < 0) return null;
      let slashes = 0;
      while (buf[end - 1 - slashes] === BACKSLASH) slashes++;
      if (slashes % 2 === 0) break;
      end++;
    }
    index.set(sha, [start, end]);
    at = end + 1;
  }
  // Nothing found in a lot that is not empty: another shape.
  return index.size === 0 && buf.toString("latin1").trim() !== "{}" ? null : index;
}

/** One file in a kept index: its digest (32 bytes), then where its text starts and ends. */
const ENTRY = 40;
/** The size and the time (ms) of the lot the index was made from. */
const HEAD = 16;

/** An index kept from an earlier build, or undefined when there is none for this very lot (a lot
 *  written again has another size or time) or when the file is damaged. */
export function keptIndex(path: string, size: number, mtime: number): LotIndex | undefined {
  try {
    const buf = readFileSync(path);
    if (buf.length < HEAD || (buf.length - HEAD) % ENTRY) return undefined;
    if (buf.readDoubleLE(0) !== size || buf.readDoubleLE(8) !== mtime) return undefined;
    const index: LotIndex = new Map();
    for (let at = HEAD; at < buf.length; at += ENTRY)
      index.set(buf.toString("hex", at, at + 32), [buf.readUInt32LE(at + 32), buf.readUInt32LE(at + 36)]);
    return index;
  } catch {
    return undefined;
  }
}

/** Keeps an index for the next builds. A failure (a full disk) costs only the next reading. */
export function keepIndex(path: string, size: number, mtime: number, index: LotIndex): void {
  try {
    const buf = Buffer.alloc(HEAD + index.size * ENTRY);
    buf.writeDoubleLE(size, 0);
    buf.writeDoubleLE(mtime, 8);
    let at = HEAD;
    for (const [sha, [start, end]] of index) {
      buf.write(sha, at, "hex");
      buf.writeUInt32LE(start, at + 32);
      buf.writeUInt32LE(end, at + 36);
      at += ENTRY;
    }
    const tmp = `${path}.${process.pid}.tmp`;
    writeFileSync(tmp, buf);
    renameSync(tmp, path);
  } catch {
    // The index in memory is enough for this build.
  }
}

/** A reader of texts from digest lots in `folder`, with `has`, which says whether a lot holds a file
 *  without reading its text. Each lot is read ONCE, whole (one sequential read of the external disk),
 *  to find its byte ranges, which are kept for the whole build (a few numbers a file); the bytes are not
 *  kept. A text is then read by its own byte range (one seek), only for the file a page inlines: from
 *  2026-12-04, when the lots moved to the external disk, reading every file's text for the reader's
 *  facts (one seek of 21 ms each, hundreds of thousands of them) made the build pass its 3 hours.
 *  With `kept`, a folder of the internal disk, the ranges outlive the build: a full lot never changes
 *  (oscr/scriptlots.py), so only a new or rewritten lot is read whole. On 2026-12-28, reading all 472
 *  lots (11.6 GB) from an external disk busy with other work made the build pass its 3 hours again. */
export type TextReader = ((textLot: string, sha256: string) => string | undefined) & {
  has: (textLot: string, sha256: string) => boolean;
};

export function textReader(folder: string, kept = ""): TextReader {
  const indexes = new Map<string, LotIndex | null>();
  const pathOf = (lot: string) => `${folder}/${lot}.json`;
  if (kept) mkdirSync(kept, { recursive: true });
  const load = (lot: string): LotIndex | null => {
    const path = pathOf(lot);
    if (!existsSync(path)) return new Map();
    if (!kept) return indexLot(readFileSync(path));
    const { size, mtimeMs } = statSync(path);
    const file = `${kept}/${lot}.idx`;
    const known = keptIndex(file, size, mtimeMs);
    if (known) return known;
    const index = indexLot(readFileSync(path));
    if (index) keepIndex(file, size, mtimeMs, index);
    return index;
  };
  const indexOf = (lot: string): LotIndex | null => {
    if (!indexes.has(lot)) {
      indexes.set(lot, load(lot));
    }
    return indexes.get(lot)!;
  };
  // Not in the expected shape: parsed whole, for this call only.
  const slow = (lot: string) => JSON.parse(readFileSync(pathOf(lot), "utf8")) as Record<string, { text?: string }>;
  const read = ((textLot: string, sha256: string) => {
    const index = indexOf(textLot);
    if (index === null) return slow(textLot)[sha256]?.text;
    const range = index.get(sha256);
    if (!range) return undefined;
    const [start, end] = range;
    const buf = Buffer.alloc(end - start);
    const fd = openSync(pathOf(textLot), "r");
    try {
      readSync(fd, buf, 0, buf.length, start);
    } finally {
      closeSync(fd);
    }
    return JSON.parse(`"${buf.toString("utf8")}"`) as string;
  }) as TextReader;
  read.has = (textLot, sha256) => {
    const index = indexOf(textLot);
    return index === null ? typeof slow(textLot)[sha256]?.text === "string" : index.has(sha256);
  };
  return read;
}
