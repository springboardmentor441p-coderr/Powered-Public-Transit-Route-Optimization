import fs from 'fs';
import path from 'path';
import { env } from '../config/env.ts';

const actualPath = path.join(env.processedDir, 'live_ridership_observations.csv');
const predictionPath = path.join(env.processedDir, 'live_forecast_predictions.csv');
const columns = ['route_id', 'timestamp', 'actual_ridership', 'source'];

function csv(value: unknown): string { return `"${String(value ?? '').replace(/"/g, '""')}"`; }
function readRows(file: string): Record<string, string>[] {
  if (!fs.existsSync(file)) return [];
  const lines = fs.readFileSync(file, 'utf8').trim().split(/\r?\n/);
  if (lines.length < 2) return [];
  const headers = lines[0].split(',').map(v => v.replace(/^"|"$/g, ''));
  return lines.slice(1).map(line => {
    const values = line.match(/("(?:[^"]|"")*"|[^,]*)(,|$)/g)?.map(v => v.replace(/,$/, '').replace(/^"|"$/g, '').replace(/""/g, '"')) || [];
    return Object.fromEntries(headers.map((h, i) => [h, values[i] ?? '']));
  });
}
function append(file: string, header: string[], values: unknown[]) {
  if (!fs.existsSync(file)) fs.writeFileSync(file, `${header.join(',')}\n`);
  fs.appendFileSync(file, `${values.map(csv).join(',')}\n`);
}
function upsert(file: string, headers: string[], row: Record<string, unknown>, key: string) {
  const rows = readRows(file);
  const keyOf = (item: Record<string, unknown>) => key.split('|').map(k => String(item[k] ?? '')).join('|');
  const wanted = keyOf(row);
  const index = rows.findIndex(existing => keyOf(existing) === wanted);
  if (index >= 0) rows[index] = { ...rows[index], ...Object.fromEntries(headers.map(h => [h, String(row[h] ?? '')])) };
  else rows.push(Object.fromEntries(headers.map(h => [h, String(row[h] ?? '')])));
  const body = rows.map(existing => headers.map(h => csv(existing[h] ?? '')).join(','));
  fs.writeFileSync(file, `${headers.join(',')}\n${body.join('\n')}${body.length ? '\n' : ''}`);
}
function hourKey(value: string): string {
  const date = new Date(value);
  date.setUTCMinutes(0, 0, 0);
  return date.toISOString();
}
export function recordLiveForecast(routeId: string, forecasts: any[]) {
  for (const row of forecasts || []) {
    if (!row.timestamp || !Number.isFinite(Number(row.predicted_ridership))) continue;
    upsert(predictionPath, ['route_id', 'timestamp', 'predicted_ridership'], { route_id: routeId, timestamp: hourKey(row.timestamp), predicted_ridership: Number(row.predicted_ridership) }, 'route_id|timestamp');
  }
}
export function recordLiveRidership(routeId: string, timestamp: string, actualRidership: number, source = 'connected-passenger-count-feed') {
  upsert(actualPath, columns, { route_id: routeId, timestamp: hourKey(timestamp), actual_ridership: actualRidership, source }, 'route_id|timestamp');
  const cutoff = Date.now() - 90 * 86400000;
  for (const file of [actualPath, predictionPath]) {
    if (!fs.existsSync(file)) continue;
    const lines = fs.readFileSync(file, 'utf8').trim().split(/\r?\n/);
    const retained = lines.slice(1).filter(line => {
      const match = line.match(/^[^,]*,"?([^,"]+)/);
      const time = match?.[1] || '';
      return !Number.isFinite(Date.parse(time)) || Date.parse(time) >= cutoff;
    });
    fs.writeFileSync(file, `${lines[0]}\n${retained.join('\n')}${retained.length ? '\n' : ''}`);
  }
}
export function getLiveModelMetrics() {
  const actuals = readRows(actualPath);
  const predictions = readRows(predictionPath);
  const predMap = new Map<string, number>();
  for (const p of predictions) predMap.set(`${p.route_id}|${hourKey(p.timestamp)}`, Number(p.predicted_ridership));
  const matched = actuals.map(a => ({ actual: Number(a.actual_ridership), predicted: predMap.get(`${a.route_id}|${hourKey(a.timestamp)}`) }))
    .filter(r => Number.isFinite(r.actual) && Number.isFinite(r.predicted));
  if (!matched.length) return { available: false, source: 'live passenger-count observations + recorded forecasts', n: 0, reason: 'No timestamp-aligned passenger-count labels and forecasts yet. GTFS-Realtime vehicle positions and delays are not passenger counts.' };
  const y = matched.map(r => r.actual), p = matched.map(r => r.predicted as number);
  const mean = y.reduce((a, b) => a + b, 0) / y.length;
  const mae = y.reduce((s, v, i) => s + Math.abs(v - p[i]), 0) / y.length;
  const rmse = Math.sqrt(y.reduce((s, v, i) => s + (v - p[i]) ** 2, 0) / y.length);
  const ssTot = y.reduce((s, v) => s + (v - mean) ** 2, 0);
  const ssRes = y.reduce((s, v, i) => s + (v - p[i]) ** 2, 0);
  const denom = y.reduce((s, v) => s + Math.abs(v), 0);
  return { available: true, source: 'timestamp-aligned live passenger-count labels', n: matched.length, mae: Number(mae.toFixed(3)), rmse: Number(rmse.toFixed(3)), r2: ssTot > 0 ? Number((1 - ssRes / ssTot).toFixed(4)) : null, wape: denom > 0 ? Number((matched.reduce((s, r) => s + Math.abs(r.actual - (r.predicted as number)), 0) / denom * 100).toFixed(2)) : null, evaluatedAt: new Date().toISOString() };
}
