// The digest lots' texts read by byte range (src/lib/textlot.ts) are the texts JSON.parse gives.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { indexLot, keptIndex, textReader } from "../src/lib/textlot.ts";

const sha = (n: number) => n.toString(16).padStart(64, "0");
const TEXTS = [
  "plain text\nsecond line",
  'quotes " inside, and a key-like "' + sha(9) + '":{"text":"x" inside',
  "backslashes \\ and \\\\ and a final backslash \\",
  "unicode: é, 漢字, emoji \u{1F600}, a lone escape \u0001 and tab\t",
  "",
];

function lot(): Record<string, { text: string; language: string; lines: number; truncated: boolean }> {
  const out: Record<string, { text: string; language: string; lines: number; truncated: boolean }> = {};
  TEXTS.forEach((text, i) => (out[sha(i + 1)] = { text, language: "Python", lines: 1, truncated: false }));
  return out;
}

test("every text read by its byte range equals the parsed one", () => {
  const dir = mkdtempSync(join(tmpdir(), "textlot-"));
  writeFileSync(join(dir, "07.json"), JSON.stringify(lot()));
  const read = textReader(dir);
  TEXTS.forEach((text, i) => assert.equal(read("07", sha(i + 1)), text));
  assert.equal(read("07", sha(99)), undefined);
  assert.equal(read("08", sha(1)), undefined);
});

test("the index finds one range per file", () => {
  const index = indexLot(Buffer.from(JSON.stringify(lot())));
  assert.ok(index);
  assert.equal(index!.size, TEXTS.length);
});

test("a lot in another shape is parsed whole instead", () => {
  const dir = mkdtempSync(join(tmpdir(), "textlot-"));
  writeFileSync(join(dir, "01.json"), JSON.stringify({ [sha(1)]: { language: "R", text: "x <- 1" } }));
  assert.equal(textReader(dir)("01", sha(1)), "x <- 1");
});

test("has says which files a lot holds, the expected shape or another", () => {
  const dir = mkdtempSync(join(tmpdir(), "textlot-"));
  writeFileSync(join(dir, "1.json"), JSON.stringify(lot()));
  writeFileSync(join(dir, "2.json"), JSON.stringify({ [sha(50)]: { language: "R", text: "other shape" } }));
  const read = textReader(dir);
  assert.ok(read.has("1", sha(1)));
  assert.ok(!read.has("1", sha(99)));
  assert.ok(read.has("2", sha(50)));
  assert.ok(!read.has("3", sha(1)));
  for (let round = 0; round < 2; round++) TEXTS.forEach((text, i) => assert.equal(read("1", sha(i + 1)), text));
});

test("a kept index gives the same texts, and a changed lot or a damaged index is read again", () => {
  const dir = mkdtempSync(join(tmpdir(), "textlot-"));
  const kept = join(mkdtempSync(join(tmpdir(), "textlot-kept-")), "lots");
  const path = join(dir, "07.json");
  const file = join(kept, "07.idx");
  const at = new Date("2026-12-01T00:00:00Z");
  const body = JSON.stringify(lot());
  writeFileSync(path, body);
  utimesSync(path, at, at);
  const all = () => {
    const read = textReader(dir, kept);
    TEXTS.forEach((text, i) => assert.equal(read("07", sha(i + 1)), text));
    assert.equal(read.has("07", sha(99)), false);
  };
  all();
  const index = keptIndex(file, Buffer.byteLength(body), at.getTime());
  assert.deepEqual(index, indexLot(Buffer.from(body)));
  // The second build does not read the lot whole: same size and time, other keys, still the kept ranges.
  writeFileSync(path, body.replace(`"${sha(1)}"`, `"${sha(50)}"`));
  utimesSync(path, at, at);
  assert.equal(textReader(dir, kept)("07", sha(1)), TEXTS[0]);
  // A lot written again (another time) is read again.
  const later = new Date("2026-12-02T00:00:00Z");
  utimesSync(path, later, later);
  assert.equal(textReader(dir, kept).has("07", sha(1)), false);
  assert.equal(textReader(dir, kept)("07", sha(50)), TEXTS[0]);
  // A damaged index is made again.
  writeFileSync(path, body);
  writeFileSync(file, readFileSync(file).subarray(0, 30));
  all();
});
