import type { Health } from './types';

export type SystemStatus = 'Checking' | 'Local demo' | 'Operational' | 'Degraded' | 'Offline' | 'Unknown';
export type ProviderState = 'not_checked' | 'not_configured' | 'healthy' | 'unavailable' | 'stale';
export interface Provider {
  state: ProviderState;
  last_success?: string;
  last_failure?: string;
  last_failure_category?: string;
  last_latency_ms?: number;
  fallback_used?: boolean;
  operation?: string;
  decisions_state?: ProviderState;
  catalog_state?: ProviderState;
  models_listed?: boolean;
  inference_state?: ProviderState | 'degraded';
  operations?: Record<string, { state: ProviderState; observed_at?: string; error?: string }>;
}
export interface Providers { openai: Provider; cerebras: Provider; }

export function aggregateHealth(health: Health, connected: boolean): SystemStatus {
  if (health.checks.database === false) return 'Offline';
  if (health.offline_demo) {
    return connected && health.status === 'ok' && health.checks.database ? 'Local demo' : 'Degraded';
  }
  const { cerebras, openai } = health.providers || {};
  if (!connected || Object.values(health.channel_status || {}).some(c => c?.state === 'degraded')
      || [cerebras, openai].some(p => p?.inference_state === 'degraded' || p?.state === 'unavailable' || p?.state === 'not_configured')
      || openai?.decisions_state === 'unavailable') return 'Degraded';
  if (!cerebras || !openai || [cerebras, openai].some(p => p.state !== 'healthy' || (p.inference_state && p.inference_state !== 'healthy'))) return 'Unknown';
  if (health.status === 'degraded' || health.checks.models?.ok === false) return 'Degraded';
  return health.status === 'ok' && health.checks.database ? 'Operational' : 'Unknown';
}
