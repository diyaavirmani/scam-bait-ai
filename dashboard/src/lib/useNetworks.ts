import { useCallback, useEffect, useRef, useState } from 'react';
import type { Network, SharedId } from './types';

type NetworkStatus = 'loading' | 'ready' | 'error' | 'retrying';
interface Result { items: Network[]; status: NetworkStatus; refreshed?: string; }

function validShared(s: SharedId, ids: string[]) {
  return s && typeof s.field === 'string' && typeof s.value === 'string'
    && Number.isInteger(s.case_count) && s.case_count >= 2 && s.case_count <= ids.length
    && (s.evidence == null || (Array.isArray(s.evidence) && s.evidence.every(e =>
      e && ids.includes(e.case_id) && (e.message_id == null || Number.isInteger(e.message_id)))));
}

function validLead(n: Network) {
  return n && typeof n.network_id === 'string' && n.network_id.length > 0
    && Array.isArray(n.case_ids) && n.case_ids.length >= 2 && new Set(n.case_ids).size === n.case_ids.length
    && n.case_ids.every(id => typeof id === 'string' && /^c_[0-9a-f]{12}$/.test(id))
    && (n.scam_types == null || (Array.isArray(n.scam_types) && n.scam_types.every(t => typeof t === 'string')))
    && (n.provisional == null || typeof n.provisional === 'boolean')
    && Array.isArray(n.shared) && n.shared.length > 0 && n.shared.every(s => validShared(s, n.case_ids));
}

export function useNetworks() {
  const [result, setResult] = useState<Result>({ items: [], status: 'loading' });
  const current = useRef<AbortController>();
  const timer = useRef<number>();
  useEffect(() => () => {
    window.clearTimeout(timer.current);
    current.current?.abort();
  }, []);

  // Coalesce repeated clicks. A newer server event invalidates even an in-flight refresh.
  const loadNetworks = useCallback(async () => {
    if (current.current) return;
    const controller = new AbortController();
    current.current = controller;
    const timeout = window.setTimeout(() => controller.abort(), 15000);
    setResult(prev => ({ ...prev, status: prev.status === 'error' ? 'retrying' : 'loading' }));
    try {
      const r = await fetch('/api/networks', { signal: controller.signal, headers: { Accept: 'application/json' } });
      if (!r.ok) throw new Error('Network leads unavailable');
      const items = await r.json();
      if (!Array.isArray(items) || !items.every(validLead)) throw new Error('Invalid network data');
      if (current.current === controller) setResult({ items, status: 'ready', refreshed: new Date().toISOString() });
    } catch {
      if (current.current === controller) setResult(prev => ({ ...prev, status: 'error' }));
    } finally {
      window.clearTimeout(timeout);
      if (current.current === controller) current.current = undefined;
    }
  }, []);

  // A single commit can publish several state changes and a review. Refresh only once per burst.
  const invalidateNetworks = useCallback(() => {
    current.current?.abort();
    current.current = undefined;
    if (timer.current !== undefined) return;
    setResult(prev => ({ ...prev, status: 'loading' }));
    timer.current = window.setTimeout(() => {
      timer.current = undefined;
      loadNetworks();
    }, 100);
  }, [loadNetworks]);
  return { networks: result.items, networkStatus: result.status, networkRefreshed: result.refreshed,
    loadNetworks, invalidateNetworks };
}
