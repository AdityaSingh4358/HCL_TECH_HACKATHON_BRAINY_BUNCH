import { config } from '../src/config/env.js';
import { openDatabase } from '../src/db/database.js';

const database = openDatabase(config.sqlitePath);
try {
  console.log(`SQLite schema v${database.pragma('user_version', { simple: true })} at ${config.sqlitePath}`);
} finally {
  database.close();
}
