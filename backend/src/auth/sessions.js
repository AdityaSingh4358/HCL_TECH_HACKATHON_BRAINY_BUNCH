import { createHash, randomBytes } from 'node:crypto';

const sessionDurationMs = 8 * 60 * 60 * 1000;
const hashToken = (token) => createHash('sha256').update(token).digest('hex');

export function createSessionStore(database) {
  const insert = database.prepare('INSERT INTO auth_sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)');
  const deleteExpired = database.prepare('DELETE FROM auth_sessions WHERE expires_at <= ?');
  const remove = database.prepare('DELETE FROM auth_sessions WHERE token_hash = ?');
  const find = database.prepare(`
    SELECT u.id, u.email, u.display_name, u.role, u.assignment_group
    FROM auth_sessions s JOIN users u ON u.id = s.user_id
    WHERE s.token_hash = ? AND s.expires_at > ? AND u.is_active = 1
  `);
  const findAccount = database.prepare(`
    SELECT id, email, display_name, role, assignment_group, password_hash, is_active
    FROM users WHERE email = ?
  `);
  const save = database.transaction((hash, userId, now, expiresAt) => {
    deleteExpired.run(now);
    insert.run(hash, userId, expiresAt);
  });

  return {
    findAccount: (email) => findAccount.get(email),
    create(userId) {
      const token = randomBytes(32).toString('base64url');
      const now = Date.now();
      const expiresAt = new Date(now + sessionDurationMs).toISOString();
      save.immediate(hashToken(token), userId, new Date(now).toISOString(), expiresAt);
      return { token, expiresAt };
    },
    find: (token) => find.get(hashToken(token), new Date().toISOString()),
    revoke: (token) => remove.run(hashToken(token)),
  };
}
