// The digest lots' texts read by byte range (src/lib/textlot.ts) are the texts JSON.parse gives.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { indexLot, textReader } from "../src/lib/textlot.ts";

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
