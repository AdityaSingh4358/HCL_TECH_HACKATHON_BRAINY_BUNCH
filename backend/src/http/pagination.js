import { z } from 'zod';
import { HttpError } from './errors.js';

export const pageSize = z.string().regex(/^\d{1,3}$/).transform(Number).pipe(z.number().min(1).max(100)).optional();
export const pageCursor = z.string().max(4096).regex(/^[A-Za-z0-9_-]+$/).optional();

export function decodeCursor(cursor, schema) {
  if (!cursor) return null;
  try {
    return schema.parse(JSON.parse(Buffer.from(cursor, 'base64url').toString('utf8')));
  } catch {
    throw new HttpError(400, 'INVALID_INPUT', 'Invalid page cursor.');
  }
}

export function encodeCursor(...fields) {
  return Buffer.from(JSON.stringify(fields)).toString('base64url');
}
