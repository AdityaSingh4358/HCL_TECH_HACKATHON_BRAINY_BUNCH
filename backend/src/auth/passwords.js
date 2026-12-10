import { randomBytes, scrypt, timingSafeEqual } from 'node:crypto';
import { promisify } from 'node:util';

const deriveKey = promisify(scrypt);
const scryptOptions = { N: 2 ** 15, r: 8, p: 3, maxmem: 64 * 1024 * 1024 };
const hashPattern = /^scrypt-v1\$([a-f0-9]{32})\$([a-f0-9]{64})$/;

export async function hashPassword(password) {
  const salt = randomBytes(16);
  const key = await deriveKey(password, salt, 32, scryptOptions);
  return `scrypt-v1$${salt.toString('hex')}$${key.toString('hex')}`;
}

export async function verifyPassword(password, hash) {
  const [, salt, expected] = hashPattern.exec(hash ?? '') ?? [];
  const key = await deriveKey(password, salt ? Buffer.from(salt, 'hex') : Buffer.alloc(16), 32, scryptOptions);
  const matches = timingSafeEqual(key, expected ? Buffer.from(expected, 'hex') : Buffer.alloc(32));
  return Boolean(expected && matches);
}
