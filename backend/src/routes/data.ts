import fs from 'fs';
import path from 'path';
import { Router } from 'express';
import { env } from '../config/env.ts';
import { AuthRequest, requireAuth } from '../middleware/auth.ts';
import { HttpError } from '../middleware/errorHandler.ts';
import { ensureConfinedPath, uploadMiddleware } from '../middleware/upload.ts';
import { store } from '../repositories/store.ts';
import { runPythonPipeline } from '../services/pythonBridge.ts';
import { processDataSchema } from '../validators/schemas.ts';

export const dataRouter = Router();

dataRouter.get('/sources', (_req, res) => {
  const manifest = store.getSourceManifest();
  const quality = store.getQualityReport();
  res.json({
    manifest: manifest || null,
    capabilityLevel: quality?.capability_level || 'uninitialized',
    datasetVersion: quality?.dataset_version || null,
    processedArtifacts: store.getProcessedFilesStatus(),
  });
});

dataRouter.get('/versions', (_req, res) => {
  const versions = store.getDatasetVersions();
  const quality = store.getQualityReport();
  if (versions.length === 0 && quality) {
    return res.json({
      versions: [
        {
          version: quality.dataset_version,
          createdAt: quality.processed_at,
          capabilityLevel: quality.capability_level,
          routesCount: quality.gtfs_quality?.summary?.routes_processed || 0,
          stopsCount: quality.gtfs_quality?.summary?.stops_used || 0,
          observationsCount: quality.ridership_quality?.matched_route_hour_rows || 0,
          sourceUrl: quality.source_manifest?.gtfs_source?.url,
        },
      ],
    });
  }
  res.json({ versions });
});

dataRouter.get('/quality', (_req, res) => {
  const quality = store.getQualityReport();
  if (!quality) {
    return res.status(404).json({ error: 'No dataset quality report available yet.' });
  }
  res.json(quality);
});

dataRouter.post(
  '/upload',
  requireAuth,
  uploadMiddleware.fields([
    { name: 'gtfs', maxCount: 1 },
    { name: 'ridership', maxCount: 1 },
  ]),
  async (req: AuthRequest, res, next) => {
    const uploadedPaths: string[] = [];
    try {
      const files = req.files as Record<string, Express.Multer.File[]> | undefined;
      const gtfsFile = files?.gtfs?.[0];
      const ridershipFile = files?.ridership?.[0];
      if (gtfsFile?.path) uploadedPaths.push(gtfsFile.path);
      if (ridershipFile?.path) uploadedPaths.push(ridershipFile.path);

      if (!gtfsFile && !ridershipFile) {
        throw new HttpError(400, 'Please upload a GTFS .zip file and/or a ridership .csv file.');
      }

      const defaultGtfs = path.join(env.rawDir, 'mta_manhattan_gtfs.zip');
      const targetGtfs = gtfsFile
        ? ensureConfinedPath(gtfsFile.path, env.uploadDir)
        : defaultGtfs;

      const targetRidership = ridershipFile
        ? ensureConfinedPath(ridershipFile.path, env.uploadDir)
        : null;

      const version = `upload-${new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)}`;
      const args = ['process', '--gtfs', targetGtfs, '--base-dir', '.', '--version', version];
      if (targetRidership) {
        args.push('--ridership', targetRidership);
      }

      const result = await runPythonPipeline<any>(args);
      store.recordDatasetVersion({
        version,
        createdAt: new Date().toISOString(),
        capabilityLevel: result.data.capability_level,
        routesCount: result.data.routes_count,
        stopsCount: result.data.stops_count,
        observationsCount: result.data.observations_count,
        gtfsFile: gtfsFile?.originalname || 'existing mta_manhattan_gtfs.zip',
        ridershipFile: ridershipFile?.originalname,
      });

      store.appendAuditLog({
        actorId: req.user!.id,
        action: 'DATA_UPLOAD_AND_PROCESS',
        target: version,
        metadata: result.data,
      });

      res.status(201).json({
        message: 'Uploaded dataset validated and processed successfully.',
        result: result.data,
        quality: store.getQualityReport(),
      });
    } catch (err) {
      for (const p of uploadedPaths) {
        try {
          if (fs.existsSync(p)) fs.unlinkSync(p);
        } catch {
          // ignore cleanup failures
        }
      }
      next(err);
    }
  }
);

dataRouter.post('/process', requireAuth, async (req: AuthRequest, res, next) => {
  try {
    const body = processDataSchema.parse(req.body || {});
    let result: any;
    if (body.fetchDefaultMta) {
      result = await runPythonPipeline<any>(['fetch_mta', '--base-dir', '.']);
    } else {
      const gtfsPath = body.gtfsPath
        ? ensureConfinedPath(body.gtfsPath, env.rawDir)
        : path.join(env.rawDir, 'mta_manhattan_gtfs.zip');
      const args = ['process', '--gtfs', gtfsPath, '--base-dir', '.'];
      if (body.ridershipPath) {
        args.push('--ridership', ensureConfinedPath(body.ridershipPath, env.rawDir));
      }
      if (body.datasetVersion) {
        args.push('--version', body.datasetVersion);
      }
      result = await runPythonPipeline<any>(args);
    }

    const q = store.getQualityReport();
    store.recordDatasetVersion({
      version: result.data.dataset_version,
      createdAt: new Date().toISOString(),
      capabilityLevel: result.data.capability_level,
      routesCount: result.data.routes_count,
      stopsCount: result.data.stops_count,
      observationsCount: result.data.observations_count,
      sourceUrl: q?.source_manifest?.gtfs_source?.url,
    });

    store.appendAuditLog({
      actorId: req.user!.id,
      action: 'DATA_PROCESS',
      target: result.data.dataset_version,
    });

    res.json({
      message: 'Dataset processing completed.',
      result: result.data,
    });
  } catch (err) {
    next(err);
  }
});
