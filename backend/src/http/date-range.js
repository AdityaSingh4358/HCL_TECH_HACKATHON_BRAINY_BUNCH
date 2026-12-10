import { z } from 'zod';

export const utcDateBoundary = z.union([z.iso.date(), z.iso.datetime({ offset: true })])
  .transform((value) => new Date(value).toISOString()).pipe(z.iso.datetime({ precision: 3 }));

export const isDateRangeOrdered = ({ from, to }) => !from || !to || from < to;
