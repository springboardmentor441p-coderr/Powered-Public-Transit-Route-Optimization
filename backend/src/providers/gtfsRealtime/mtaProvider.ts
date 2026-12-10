import axios from 'axios';
import { env } from '../../config/env.ts';
import { parseGtfsRealtimeBuffer, redactUrlCredentials } from './parser.ts';
import type {
  FeedType,
  GtfsRealtimeProvider,
  ProviderFeedConfig,
  ProviderFeedResult,
} from './types.ts';

export class MtaGtfsRealtimeProvider implements GtfsRealtimeProvider {
  public readonly id = 'mta';
  public readonly name = 'MTA NYC Bus GTFS-Realtime';
  public readonly agencyId = 'MTA NYCT';

  public isEnabled(): boolean {
    return env.gtfsRt.enabled;
  }

  public getFeedConfig(feedType: FeedType): ProviderFeedConfig {
    const rawUrl = this.getRawUrl(feedType);
    if (!rawUrl) {
      return { url: null, redactedUrl: null, hasAuthKey: Boolean(env.gtfsRt.apiKey) };
    }
    return {
      url: rawUrl,
      redactedUrl: redactUrlCredentials(rawUrl),
      hasAuthKey: Boolean(env.gtfsRt.apiKey),
    };
  }

  private getRawUrl(feedType: FeedType): string | null {
    if (feedType === 'vehiclePositions') return env.gtfsRt.vehiclePositionsUrl || null;
    if (feedType === 'tripUpdates') return env.gtfsRt.tripUpdatesUrl || null;
    if (feedType === 'alerts') return env.gtfsRt.alertsUrl || null;
    return null;
  }

  private buildRequestTarget(rawUrl: string): { url: string; headers: Record<string, string> } {
    const headers: Record<string, string> = {
      Accept: 'application/x-protobuf, application/octet-stream, */*',
      'User-Agent': 'RouteRanker-LiveTransit/1.0',
    };
    const apiKey = env.gtfsRt.apiKey?.trim();
    if (!apiKey) {
      return { url: rawUrl, headers };
    }
    try {
      const parsed = new URL(rawUrl);
      if (parsed.hostname.includes('obanyc.com')) {
        if (!parsed.searchParams.has('key')) {
          parsed.searchParams.set('key', apiKey);
        }
        return { url: parsed.toString(), headers };
      }
      if (parsed.hostname.includes('mta.info')) {
        headers['x-api-key'] = apiKey;
        return { url: parsed.toString(), headers };
      }
      headers['x-api-key'] = apiKey;
      return { url: parsed.toString(), headers };
    } catch {
      return { url: rawUrl, headers };
    }
  }

  public async fetchFeed(feedType: FeedType, timeoutMs: number): Promise<ProviderFeedResult> {
    const fetchedAt = new Date().toISOString();
    const cfg = this.getFeedConfig(feedType);

    if (!this.isEnabled()) {
      return {
        ok: false,
        feedType,
        providerId: this.id,
        providerName: this.name,
        redactedUrl: cfg.redactedUrl,
        fetchedAt,
        httpStatus: null,
        latencyMs: 0,
        retryAfterSeconds: null,
        errorType: 'disabled',
        errorMessage: 'GTFS-Realtime integration is disabled via configuration (GTFS_RT_ENABLED=false).',
        parsed: null,
      };
    }

    if (!cfg.url) {
      return {
        ok: false,
        feedType,
        providerId: this.id,
        providerName: this.name,
        redactedUrl: null,
        fetchedAt,
        httpStatus: null,
        latencyMs: 0,
        retryAfterSeconds: null,
        errorType: 'unconfigured',
        errorMessage: `No endpoint URL configured for GTFS-Realtime ${feedType}.`,
        parsed: null,
      };
    }

    const { url, headers } = this.buildRequestTarget(cfg.url);
    const startMs = Date.now();

    try {
      const response = await axios.get<ArrayBuffer>(url, {
        headers,
        responseType: 'arraybuffer',
        timeout: timeoutMs,
        maxContentLength: 25 * 1024 * 1024,
        validateStatus: () => true,
      });

      const latencyMs = Date.now() - startMs;
      const status = response.status;

      if (status === 401 || status === 403) {
        return {
          ok: false,
          feedType,
          providerId: this.id,
          providerName: this.name,
          redactedUrl: cfg.redactedUrl,
          fetchedAt,
          httpStatus: status,
          latencyMs,
          retryAfterSeconds: null,
          errorType: 'auth',
          errorMessage: `MTA feed authentication failed (HTTP ${status}). Configure GTFS_RT_API_KEY if required by this endpoint.`,
          parsed: null,
        };
      }

      if (status === 429) {
        const retryHeader = response.headers?.['retry-after'];
        const retryNum = retryHeader ? Number(retryHeader) : NaN;
        return {
          ok: false,
          feedType,
          providerId: this.id,
          providerName: this.name,
          redactedUrl: cfg.redactedUrl,
          fetchedAt,
          httpStatus: status,
          latencyMs,
          retryAfterSeconds: Number.isFinite(retryNum) && retryNum > 0 ? retryNum : 60,
          errorType: 'rate_limit',
          errorMessage: 'MTA feed rate limit reached (HTTP 429). Backing off before retry.',
          parsed: null,
        };
      }

      if (status < 200 || status >= 300) {
        return {
          ok: false,
          feedType,
          providerId: this.id,
          providerName: this.name,
          redactedUrl: cfg.redactedUrl,
          fetchedAt,
          httpStatus: status,
          latencyMs,
          retryAfterSeconds: null,
          errorType: 'http_error',
          errorMessage: `MTA feed returned unexpected HTTP ${status}.`,
          parsed: null,
        };
      }

      const buf = Buffer.from(response.data);
      if (buf.byteLength === 0) {
        return {
          ok: false,
          feedType,
          providerId: this.id,
          providerName: this.name,
          redactedUrl: cfg.redactedUrl,
          fetchedAt,
          httpStatus: status,
          latencyMs,
          retryAfterSeconds: null,
          errorType: 'empty_response',
          errorMessage: 'MTA feed returned an empty payload (0 bytes).',
          parsed: null,
        };
      }

      try {
        const parsed = parseGtfsRealtimeBuffer(buf, feedType);
        return {
          ok: true,
          feedType,
          providerId: this.id,
          providerName: this.name,
          redactedUrl: cfg.redactedUrl,
          fetchedAt,
          httpStatus: status,
          latencyMs,
          retryAfterSeconds: null,
          errorType: null,
          errorMessage: null,
          parsed,
        };
      } catch (parseErr: any) {
        return {
          ok: false,
          feedType,
          providerId: this.id,
          providerName: this.name,
          redactedUrl: cfg.redactedUrl,
          fetchedAt,
          httpStatus: status,
          latencyMs,
          retryAfterSeconds: null,
          errorType: 'parse_error',
          errorMessage: `Protocol Buffer decode failed: ${parseErr?.message || 'Malformed payload'}`,
          parsed: null,
        };
      }
    } catch (err: any) {
      const latencyMs = Date.now() - startMs;
      const isTimeout =
        err?.code === 'ECONNABORTED' ||
        err?.code === 'ETIMEDOUT' ||
        String(err?.message || '').toLowerCase().includes('timeout');
      return {
        ok: false,
        feedType,
        providerId: this.id,
        providerName: this.name,
        redactedUrl: cfg.redactedUrl,
        fetchedAt,
        httpStatus: null,
        latencyMs,
        retryAfterSeconds: null,
        errorType: isTimeout ? 'timeout' : 'network',
        errorMessage: isTimeout
          ? `Feed request timed out after ${timeoutMs}ms.`
          : `Network error fetching feed: ${err?.message || 'Unknown error'}`,
        parsed: null,
      };
    }
  }
}
