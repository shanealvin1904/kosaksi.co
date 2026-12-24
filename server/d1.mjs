// A stand-in for Cloudflare D1 on top of Node's built-in SQLite, so the Worker runs and is tested on any computer.
// Only for tests and the local dev server: on Cloudflare the Worker uses the real D1.
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";

class Statement {
  constructor(db, sql, args = []) { this.db = db; this.sql = sql; this.args = args; }
  bind(...args) { return new Statement(this.db, this.sql, args); }
  async first() { return this.db.prepare(this.sql).get(...this.args) ?? null; }
  async all() { return { results: this.db.prepare(this.sql).all(...this.args), success: true }; }
  async run() { const r = this.db.prepare(this.sql).run(...this.args); return { success: true, meta: { changes: r.changes } }; }
}

export function localD1(path = ":memory:", schema = new URL("./schema.sql", import.meta.url)) {
  const db = new DatabaseSync(path);
  db.exec(readFileSync(schema, "utf8"));
  return {
    raw: db,
    prepare: sql => new Statement(db, sql),
    async batch(stmts) {
      db.exec("BEGIN");
      try {
        const out = [];
        for (const s of stmts) out.push(await s.run());
        db.exec("COMMIT");
        return out;
      } catch (e) { db.exec("ROLLBACK"); throw e; }
    },
  };
}
