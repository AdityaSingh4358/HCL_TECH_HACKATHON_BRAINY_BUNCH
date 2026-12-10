import { fileURLToPath } from 'node:url';
import { openDatabase } from '../src/db/database.js';
import { seedSyntheticData } from '../src/db/seed.js';

const path = fileURLToPath(new URL('../data/resolveiq.synthetic.sqlite', import.meta.url));
const database = openDatabase(path);
try {
  const inserted = seedSyntheticData(database);
  console.log(inserted ? `Created synthetic fixtures in ${path}` : `Synthetic fixtures already exist in ${path}`);
} finally {
  database.close();
}
