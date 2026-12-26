import { useCallback, useEffect, useRef, useState } from 'react';
import { aggregateHealth, type SystemStatus } from './health';
import type { Health } from './types';

const POLL_MS = 15000;
const TIMEOUT_MS = 8000;

/** Refresh cached observations only. The server never contacts a provider for a dashboard poll. */
export function useHealth(connected: boolean) {
  const [health, setHealth] = useState<Health | null>(null);
  const [unavailable, setUnavailable] = useState<SystemStatus>('Checking');
  const active = useRef<AbortController>();
  const observed = useRef(0);

  const refreshHealth = useCallback(async () => {
    if (active.current) return;
    if (Date.now() - observed.current > 2 * POLL_MS && observed.current) {
      setHealth(null);
      setUnavailable('Unknown');
    }
    const controller = new AbortController();
    active.current = controller;
    const timeout = window.setTimeout(() => controller.abort(), TIMEOUT_MS);
    try {
      const response = await fetch('/health', { signal: controller.signal, cache: 'no-store' });
      const next = await response.json().catch(() => null);
      if (active.current !== controller) return;
      if (typeof next?.checks?.database === 'boolean' && (response.ok || response.status === 503)) {
        observed.current = Date.now();
        setHealth(response.ok ? next : { ...next, status: 'degraded' });
      } else {
        setHealth(null);
        setUnavailable(response.ok ? 'Unknown' : 'Offline');
      }
    } catch {
      if (active.current === controller) {
        setHealth(null);
        setUnavailable('Offline');
      }
    } finally {
      window.clearTimeout(timeout);
      if (active.current === controller) active.current = undefined;
    }
  }, []);

  useEffect(() => {
    refreshHealth();
    const visible = () => { if (!document.hidden) refreshHealth(); };
    const timer = window.setInterval(visible, POLL_MS);
    document.addEventListener('visibilitychange', visible);
    window.addEventListener('focus', visible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', visible);
      window.removeEventListener('focus', visible);
      active.current?.abort();
      active.current = undefined;
    };
  }, [refreshHealth]);

  return { health, refreshHealth, systemStatus: health ? aggregateHealth(health, connected) : unavailable };
}
