import { hashPassword } from '../src/auth/passwords.js';
import { accountSchema } from '../src/auth/schemas.js';
import { config } from '../src/config/env.js';
import { openDatabase } from '../src/db/database.js';
import { createRepository } from '../src/db/repository.js';

const account = accountSchema.safeParse({
  email: process.env.ACCOUNT_EMAIL,
  displayName: process.env.ACCOUNT_DISPLAY_NAME,
  password: process.env.ACCOUNT_PASSWORD,
  role: process.env.ACCOUNT_ROLE,
  assignmentGroup: process.env.ACCOUNT_ASSIGNMENT_GROUP,
});

if (!account.success) {
  for (const { path, message } of account.error.issues) console.error(`${path.join('.')}: ${message}`);
  process.exitCode = 1;
} else {
  const { password, ...user } = account.data;
  const passwordHash = await hashPassword(password);
  const database = openDatabase(config.sqlitePath);
  try {
    createRepository(database).createUser({ ...user, passwordHash });
    console.log(`Created ${user.role} account for ${user.email}.`);
  } catch (error) {
    if (error.code !== 'SQLITE_CONSTRAINT_UNIQUE') throw error;
    console.error('An account with that email already exists.');
    process.exitCode = 1;
  } finally {
    database.close();
  }
}
