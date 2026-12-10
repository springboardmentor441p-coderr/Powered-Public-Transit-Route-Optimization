import { env } from '../config/env.ts';
import { realtimeTransitService } from './realtimeTransitService.ts';
import { runPythonPipeline } from './pythonBridge.ts';

class RealtimeScheduler {
  private timer: NodeJS.Timeout | null = null;
  private running = false;
  private refreshInFlight: Promise<{ triggered: boolean; anySuccess: boolean }> | null = null;
  private consecutiveGlobalFailures = 0;
  private lastMlRefreshAt = 0;
  private mlRefreshInFlight = false;

  public start(): void {
    if (this.running) return;
    if (!env.gtfsRt.enabled || !env.gtfsRt.schedulerEnabled) {
      return;
    }
    this.running = true;
    // Trigger initial non-blocking feed fetch promptly after server startup
    this.scheduleNext(150);
  }

  public stop(): void {
    this.running = false;
    if (this.timer) {
      clearTimeout(this.timer);
      this.timer = null;
    }
  }

  public isRunning(): boolean {
    return this.running;
  }

  public reconfigure(): void {
    if (!this.running) return;
    this.scheduleNext(0);
  }

  public isRefreshInProgress(): boolean {
    return this.refreshInFlight !== null;
  }

  public computeNextDelayMs(maxRetryAfterSeconds: number | null = null): number {
    const baseMs = env.gtfsRt.refreshIntervalSeconds * 1000;
    let delayMs = baseMs;
    if (this.consecutiveGlobalFailures > 0) {
      const expFactor = Math.min(4, this.consecutiveGlobalFailures);
      delayMs = Math.min(300_000, baseMs * Math.pow(2, expFactor));
    }
    if (maxRetryAfterSeconds !== null && maxRetryAfterSeconds > 0) {
      delayMs = Math.max(delayMs, Math.min(300_000, maxRetryAfterSeconds * 1000));
    }
    return delayMs;
  }

  private scheduleNext(delayMs: number): void {
    if (!this.running) return;
    if (this.timer) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    this.timer = setTimeout(() => {
      void this.runCycle();
    }, delayMs);
    // Allow process exit cleanly in test/CLI contexts if needed
    if (typeof this.timer.unref === 'function') {
      this.timer.unref();
    }
  }

  public async runCycle(): Promise<{ triggered: boolean; anySuccess: boolean }> {
    if (this.refreshInFlight) {
      return this.refreshInFlight;
    }

    this.refreshInFlight = (async () => {
      try {
        const nextFailureCount = this.consecutiveGlobalFailures + 1;
        const estimatedNextDelay = Math.min(
          300_000,
          env.gtfsRt.refreshIntervalSeconds * 1000 * Math.pow(2, Math.min(4, nextFailureCount))
        );
        const estimatedRetryIso = new Date(Date.now() + estimatedNextDelay).toISOString();

        const outcome = await realtimeTransitService.refreshAllFeeds(estimatedRetryIso);
        if (outcome.anySuccess) {
          this.consecutiveGlobalFailures = 0;
          const mlIntervalMs = env.gtfsRt.mlRefreshIntervalMinutes * 60_000;
          if (!this.mlRefreshInFlight && Date.now() - this.lastMlRefreshAt >= mlIntervalMs) {
            this.mlRefreshInFlight = true;
            void runPythonPipeline<any>(['live_refresh', '--base-dir', '.'])
              .then(() => { this.lastMlRefreshAt = Date.now(); })
              .catch((err) => console.error('Live ML feature refresh failed:', err))
              .finally(() => { this.mlRefreshInFlight = false; });
          }
        } else {
          this.consecutiveGlobalFailures += 1;
        }

        const nextDelayMs = this.computeNextDelayMs(outcome.maxRetryAfterSeconds);
        this.scheduleNext(nextDelayMs);

        return { triggered: true, anySuccess: outcome.anySuccess };
      } catch {
        this.consecutiveGlobalFailures += 1;
        this.scheduleNext(this.computeNextDelayMs());
        return { triggered: true, anySuccess: false };
      } finally {
        this.refreshInFlight = null;
      }
    })();

    return this.refreshInFlight;
  }

  public async triggerManualRefresh(): Promise<{ triggered: boolean; anySuccess: boolean }> {
    if (this.refreshInFlight) {
      return this.refreshInFlight;
    }
    if (this.timer) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    return this.runCycle();
  }
}

export const realtimeScheduler = new RealtimeScheduler();
