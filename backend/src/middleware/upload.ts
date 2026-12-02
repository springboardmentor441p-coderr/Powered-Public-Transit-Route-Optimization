import crypto from 'crypto';
import path from 'path';
import multer from 'multer';
import { env } from '../config/env.ts';

const ALLOWED_EXTENSIONS = new Set(['.csv', '.zip']);

const storage = multer.diskStorage({
  destination: (_req, _file, cb) => {
    cb(null, env.uploadDir);
  },
  filename: (_req, file, cb) => {
    const ext = path.extname(file.originalname).toLowerCase();
    const safeId = crypto.randomUUID();
    cb(null, `${Date.now()}-${safeId}${ext}`);
  },
});

export const uploadMiddleware = multer({
  storage,
  limits: {
    fileSize: 60 * 1024 * 1024, // 60 MB limit for GTFS ZIP & ridership CSVs
    files: 2,
  },
  fileFilter: (_req, file, cb) => {
    const ext = path.extname(file.originalname).toLowerCase();
    if (!ALLOWED_EXTENSIONS.has(ext)) {
      cb(new Error('Only .zip (GTFS) and .csv (ridership) files are permitted.'));
      return;
    }
    cb(null, true);
  },
});

export function ensureConfinedPath(candidatePath: string, baseDir: string): string {
  const resolvedBase = path.resolve(baseDir);
  const resolvedTarget = path.resolve(candidatePath);
  if (!resolvedTarget.startsWith(resolvedBase + path.sep)) {
    throw new Error('Invalid file path outside authorized directory.');
  }
  return resolvedTarget;
}
