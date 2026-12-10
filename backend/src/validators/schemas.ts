import { z } from 'zod';

export const registerSchema = z.object({
  email: z.string().email().max(254),
  password: z.string().min(8).max(128),
  displayName: z.string().min(1).max(120),
  role: z.enum(['planner', 'analyst']).optional().default('planner'),
});

export const loginSchema = z.object({
  email: z.string().email().max(254),
  password: z.string().min(1).max(128),
});

export const processDataSchema = z.object({
  gtfsPath: z.string().min(1).optional(),
  ridershipPath: z.string().min(1).nullable().optional(),
  datasetVersion: z.string().min(1).max(64).optional(),
  fetchDefaultMta: z.boolean().optional(),
});

export const forecastSchema = z.object({
  routeId: z.string().min(1).max(128),
  issueTime: z.string().optional(),
  horizonHours: z.number().int().min(1).max(72).optional().default(24),
});

export const scenarioCreateSchema = z.object({
  name: z.string().min(1).max(160),
  routeId: z.string().min(1).max(128),
  baselineDate: z.string().min(4).max(32),
  baselineDemand: z.number().min(0),
  scheduledTrips: z.number().positive(),
  avgTripDurationMinutes: z.number().positive().max(360),
  proposedTrips: z.number().positive(),
  hypotheticalDemandChangePct: z.number().min(-90).max(300).default(0),
  assumptions: z.string().min(1).max(1000),
});

export const routeComparisonSchema = z.object({
  routeIds: z.array(z.string().min(1).max(128)).min(2).max(6),
});

export const replayCreateSchema = z.object({
  routeId: z.string().min(1).max(128),
  speed: z.number().min(0.25).max(16).optional().default(1),
  startIndex: z.number().int().min(1).optional(),
  startTime: z.string().min(10).max(40).optional(),
  windowHours: z.number().int().min(30).max(168).optional().default(72),
  scenarioId: z.string().min(1).max(64).optional(),
});

export const replaySpeedSchema = z.object({
  speed: z.number().min(0.25).max(16),
});
