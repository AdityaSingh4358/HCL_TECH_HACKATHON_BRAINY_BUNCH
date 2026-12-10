import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';
import { readAiConfig } from './ai.js';

const backendDirectory = fileURLToPath(new URL('../../', import.meta.url));
const port = Number(process.env.PORT ?? 5000);
const sqlitePath = process.env.SQLITE_PATH || './data/resolveiq.sqlite';

if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error('PORT must be an integer between 1 and 65535.');
}

export const config = {
  host: process.env.HOST || '127.0.0.1',
  port,
  sqlitePath: sqlitePath === ':memory:' ? sqlitePath : resolve(backendDirectory, sqlitePath),
  ...readAiConfig(),
};
