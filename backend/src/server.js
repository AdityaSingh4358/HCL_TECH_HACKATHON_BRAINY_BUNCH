import { createApp } from './app.js';
import { config } from './config/env.js';
import { openDatabase } from './db/database.js';

const database = openDatabase(config.sqlitePath);
const app = createApp(database);
const server = app.listen(config.port, config.host, (error) => {
  if (error) {
    console.error('Express failed to start:', error.message);
    process.exitCode = 1;
    database.close();
    return;
  }

  console.log(`ResolveIQ API listening at http://${config.host}:${config.port}`);
});

function shutdown() {
  server.close(() => database.close());
}

process.once('SIGINT', shutdown);
process.once('SIGTERM', shutdown);
