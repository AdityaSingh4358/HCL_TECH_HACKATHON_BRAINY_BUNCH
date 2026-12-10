import { z } from 'zod';

const email = z.string().trim().toLowerCase().pipe(z.email().max(254));
const password = z.string().max(128);

export const loginSchema = z.strictObject({ email, password: password.min(1) });

export const accountSchema = z.strictObject({
  email,
  password: password.min(12),
  displayName: z.string().trim().min(1).max(100),
  role: z.enum(['employee', 'analyst']),
  assignmentGroup: z.string().trim().min(1).max(100).optional(),
});
