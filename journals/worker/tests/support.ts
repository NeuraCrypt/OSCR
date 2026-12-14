// Test support: the journals' database as in-memory SQLite (node:sqlite) from the real migrations
// (migrations/d1-journals/), behind the part of the D1 binding the Worker uses; ORCID mocked by the
// registry's own test provider (website/tests/account/mock.ts); a browser with a cookie jar in front
// of the Worker's `route`. Like D1: foreign keys on, a batch is one transaction, `undefined` refused.
import { readdirSync, readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { forgetKeys } from "../../../website/worker/account/jwt.ts";
import type { D1Database, D1PreparedStatement, D1Result } from "../../../website/worker/account/types.ts";
import { MockProviders } from "../../../website/tests/account/mock.ts";
import worker from "../index.ts";
import type { JournalsEnv } from "../env.ts";

const MIGRATIONS = new URL("../../../migrations/d1-journals/", import.meta.url);
const SCHEMA = readdirSync(MIGRATIONS).filter((n) => /^\d{4}_.*\.sql$/.test(n)).sort()
  .map((n) => readFileSync(new URL(n, MIGRATIONS), "utf8")).join("\n");

export type FakeD1 = D1Database & { sqlite: DatabaseSync };
const READER = /^\s*(SELECT|WITH|PRAGMA)\b/i;

export function fakeD1(): FakeD1 {
  const sqlite = new DatabaseSync(":memory:");
  sqlite.exec("PRAGMA foreign_keys = ON");
  sqlite.exec(SCHEMA);
  const execute = <T>(query: string, values: unknown[]): D1Result<T> => {
    if (values.some((v) => v === undefined)) throw new Error(`D1_TYPE_ERROR: undefined bound in: ${query}`);
    const stmt = sqlite.prepare(query);
    if (READER.test(query)) {
      const rows = stmt.all(...(values as never[])).map((r) => ({ ...r }) as T);
      return { results: rows, success: true, meta: { rows_read: rows.length } };
    }
    const r = stmt.run(...(values as never[]));
    return { results: [], success: true, meta: { changes: Number(r.changes), last_row_id: Number(r.lastInsertRowid) } };
  };
  const statement = (query: string, values: unknown[] = []): D1PreparedStatement & { query: string; values: unknown[] } => ({
    query,
    values,
    bind: (...v: unknown[]) => statement(query, v),
    async first<T>() { return (execute<T>(query, values).results[0] ?? null) as T | null; },
    async all<T>() { return execute<T>(query, values); },
    async run<T>() { return execute<T>(query, values); },
  });
  const fake: FakeD1 = {
    sqlite,
    prepare: (query: string) => statement(query),
    async batch<T>(statements: D1PreparedStatement[]): Promise<D1Result<T>[]> {
      sqlite.exec("BEGIN");
      try {
        const out = statements.map((s) => {
          const { query, values } = s as unknown as { query: string; values: unknown[] };
          return execute<T>(query, values);
        });
        sqlite.exec("COMMIT");
        return out;
      } catch (e) {
        sqlite.exec("ROLLBACK");
        throw e;
      }
    },
  };
  return fake;
}

export function rows(db: FakeD1, table: string): Record<string, unknown>[] {
  return db.sqlite.prepare(`SELECT * FROM ${table}`).all().map((r) => ({ ...r }));
}
export function everyText(db: FakeD1): string {
  const tables = db.sqlite.prepare("SELECT name FROM sqlite_master WHERE type = 'table'").all() as { name: string }[];
  return tables.flatMap((t) => rows(db, t.name).flatMap((r) => Object.values(r).filter((v) => typeof v === "string"))).join("\n");
}

export const ORIGIN = "https://journals.test";
export const SESSION_KEY = "journals-test-server-key-0123456789-abcdefghijklmnop";
/** Valid ORCID iDs (check digits right), for the editor, an author and three reviewers. */
export const IDS = { editor: "0000-0002-1825-0097", author: "0000-0001-5109-3700", r1: "0000-0002-1694-233X", r2: "0000-0001-5000-0007", r3: "0000-0003-1415-9269" };

/** Workers KV as a Map (the part the journals use). */
export function fakeKV() {
  const map = new Map<string, ArrayBuffer>();
  return {
    map,
    async put(key: string, value: ArrayBuffer) { map.set(key, value.slice(0)); },
    async get(key: string, _type: "arrayBuffer") { return map.get(key) ?? null; },
    async delete(key: string) { map.delete(key); },
  };
}

export const RESEND = "https://resend.test/emails";
export interface Mail { to: string[]; subject: string; text: string; from: string }

export interface World { db: FakeD1; mock: MockProviders; env: JournalsEnv; kv: ReturnType<typeof fakeKV>; mail: Mail[]; browser: (orcid?: string) => Browser; restore: () => void }

export function world(): World {
  const db = fakeD1();
  const mock = new MockProviders();
  const kv = fakeKV();
  const env: JournalsEnv = { JOURNALS: db, SESSION_KEY, EDITOR_ORCIDS: IDS.editor, FILES: kv, ...mock.env() };
  const mail: Mail[] = [];
  const real = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = new Request(input, init);
    if (req.url === RESEND) {
      mail.push(await req.json());
      return new Response(JSON.stringify({ id: "m" }), { status: 200 });
    }
    return mock.handle(req);
  }) as typeof fetch;
  forgetKeys();
  return { db, mock, env, kv, mail, browser: (orcid?: string) => new Browser(env, mock, orcid), restore: () => { globalThis.fetch = real; forgetKeys(); } };
}

export class Browser {
  jar = new Map<string, string>();
  env: JournalsEnv;
  mock: MockProviders;
  orcid?: string;
  constructor(env: JournalsEnv, mock: MockProviders, orcid?: string) {
    this.env = env;
    this.mock = mock;
    this.orcid = orcid;
  }

  async fetch(path: string, init: { method?: string; headers?: Record<string, string>; body?: string | Uint8Array } = {}): Promise<Response> {
    const headers = new Headers(init.headers);
    if (this.jar.size) headers.set("Cookie", [...this.jar].map(([k, v]) => `${k}=${v}`).join("; "));
    const res = await worker.fetch(new Request(new URL(path, ORIGIN), { method: init.method ?? "GET", headers, body: init.body }), this.env);
    for (const c of res.headers.getSetCookie()) {
      const [pair, ...attrs] = c.split(";");
      const i = pair.indexOf("=");
      const maxAge = attrs.map((a) => a.trim()).find((a) => /^Max-Age=/i.test(a));
      if (maxAge && Number(maxAge.split("=")[1]) <= 0) this.jar.delete(pair.slice(0, i).trim());
      else this.jar.set(pair.slice(0, i).trim(), pair.slice(i + 1).trim());
    }
    return res;
  }

  async get(path: string): Promise<any> {
    return (await this.fetch(path)).json();
  }

  async post(path: string, body: unknown, opts: { csrf?: string | null; origin?: string | null } = {}): Promise<Response> {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    const origin = opts.origin === undefined ? ORIGIN : opts.origin;
    if (origin !== null) headers.Origin = origin;
    const csrf = opts.csrf === undefined ? (await this.get("/api/me")).csrf : opts.csrf;
    if (csrf) headers["X-CSRF-Token"] = csrf;
    return this.fetch(path, { method: "POST", headers, body: JSON.stringify(body) });
  }

  /** A file sent as the request's whole body, as the submission page does. */
  async upload(path: string, bytes: Uint8Array, type: string): Promise<Response> {
    const csrf = (await this.get("/api/me")).csrf;
    return this.fetch(path, { method: "POST", headers: { "Content-Type": type, Origin: ORIGIN, "X-CSRF-Token": csrf, "Content-Length": String(bytes.byteLength) }, body: bytes });
  }

  /** A whole ORCID sign-in, as this browser's person. */
  async signIn(): Promise<URL> {
    if (this.orcid) this.mock.who.orcid = { sub: this.orcid, name: `Person ${this.orcid.slice(-4)}` };
    const start = await this.fetch("/api/auth/orcid/start?return=/account.html");
    const back = new URL(this.mock.authorize(start.headers.get("Location") ?? ""));
    const res = await this.fetch(back.pathname + back.search);
    return new URL(res.headers.get("Location") ?? "/", ORIGIN);
  }
}
