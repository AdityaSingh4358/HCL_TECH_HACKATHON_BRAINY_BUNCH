import { mkdirSync, readFileSync } from 'node:fs';
import { dirname } from 'node:path';
import Database from 'better-sqlite3';

const migrations = [
  '001-initial.sql', '002-auth.sql', '003-analysis-workflow.sql', '004-feedback-audit.sql', '005-analysis-latency.sql',
].map((file) =>
  readFileSync(new URL(`./migrations/${file}`, import.meta.url), 'utf8'));

export function openDatabase(path) {
  if (path !== ':memory:') {
    mkdirSync(dirname(path), { recursive: true });
  }

  const database = new Database(path);
  try {
    database.pragma('foreign_keys = ON');
    database.pragma('journal_mode = WAL');
    database.transaction(() => {
      const version = database.pragma('user_version', { simple: true });
      if (version > migrations.length) throw new Error(`Unsupported database schema version ${version}.`);
      if (version < migrations.length) {
        for (const migration of migrations.slice(version)) database.exec(migration);
        database.pragma(`user_version = ${migrations.length}`);
      }
    }).immediate();
    return database;
  } catch (error) {
    database.close();
    throw error;
  }
}
