import { MtaGtfsRealtimeProvider } from './mtaProvider.ts';
import type { GtfsRealtimeProvider } from './types.ts';

const providers = new Map<string, GtfsRealtimeProvider>();

const mtaProvider = new MtaGtfsRealtimeProvider();
providers.set(mtaProvider.id, mtaProvider);

export function registerRealtimeProvider(provider: GtfsRealtimeProvider): void {
  providers.set(provider.id.toLowerCase(), provider);
}

export function getRealtimeProvider(providerId = 'mta'): GtfsRealtimeProvider {
  const key = providerId.toLowerCase();
  return providers.get(key) || mtaProvider;
}

export function listRealtimeProviders(): Array<{ id: string; name: string; agencyId: string; enabled: boolean }> {
  return Array.from(providers.values()).map((p) => ({
    id: p.id,
    name: p.name,
    agencyId: p.agencyId,
    enabled: p.isEnabled(),
  }));
}

export * from './types.ts';
export * from './parser.ts';
export * from './mtaProvider.ts';
