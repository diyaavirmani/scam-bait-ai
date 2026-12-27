import { useCallback, useEffect, useRef, useState } from 'react';
import type { Case, CaseData, Ev, Health, Intel, Msg, Review, Snapshot } from './types';
import { useEventStream } from './useEventStream';
import { useHealth } from './useHealth';
import { useNetworks } from './useNetworks';
import { isLead } from './utils';

/**
 * Dashboard data. One request (GET /api/v1/dashboard) gives the totals over every case, a page of case rows with
 * their counts, the identifiers of those cases and the newest messages. The full record of a case (messages,
 * events, evidence) is loaded only when a page opens it, and a failed load is shown, never dropped. Live events
 * update what is loaded; the totals are refreshed from the server a few seconds after activity.
 */
export type DetailState = 'loading' | 'error';

type PostBody = Pick<Review, 'decision' | 'note' | 'reviewer'>;
interface CaseActions {
  review: PostBody;
  'evidence/review': PostBody & Pick<Intel, 'kind' | 'value'> & { expected_revision?: number; corrected_value?: string };
  'report/regenerate': { revision?: string };
  finish: undefined;
}
export interface Store extends ReturnType<typeof useNetworks> {
  snapshot: Snapshot | null;
  rows: Record<string, Case>;
  intelByCase: Record<string, Intel[]>;
  feed: Msg[];
  scammerTimes: string[];
  details: Record<string, CaseData>;
  detailState: Record<string, DetailState>;
  loadDetail: (id: string, force?: boolean) => void;
  loadMore: () => void;
  loadingMore: boolean;
  loadError: string;
  retry: () => void;
  busy: (id: string, action: keyof CaseActions) => boolean;
  submit: <K extends keyof CaseActions>(id: string, action: K, body: CaseActions[K]) => Promise<void>;
  systemStatus: import('./health').SystemStatus;
  health: Health | null;
  speed: Record<string, any>;
  ratelimit: Record<string, any>;
  connected: boolean;
  loaded: boolean;
  flashNetwork: string | null;
  refreshHealth: () => void;
}

const PAGE = 100;
const FEED_KEEP = 200;
const REFRESH_AFTER_MS = 4000;
const REFRESH_ON = new Set(['message.received', 'persona.reply', 'scam.detected', 'intel.extracted', 'case.summary',
  'message.delivery', 'call.status', 'case.reviewed', 'case.state', 'evidence.reviewed', 'transcript.committed']);
const DETAIL_ON = new Set(['message.received', 'persona.reply', 'intel.extracted', 'case.state', 'case.reviewed',
  'case.summary', 'evidence.reviewed', 'transcript.committed', 'call.status', 'message.delivery']);

/** A case.state event carries the committed snapshot and its revision. An event at or below the revision already
 * shown (a replay after reconnecting, or a late delivery) never brings back older state. Detector opinions
 * (scam.detected) are not decisions and change neither the verdict nor the scam type shown: a result the resolver
 * discarded would otherwise show. The scam type comes with the committed state or the next refresh. */
function applyState(c: Case, d: any): Case {
  const rev = typeof d.revision === 'number' ? d.revision : null;
  const s = d.state || {};
  if (rev === null || rev <= (c.decision_revision ?? -1)) return c;
  return {
    ...c, completion_reason: s.completion_reason ?? c.completion_reason,
    completed_at: s.completed_at ?? c.completed_at, decision_revision: rev, verdict: s.verdict ?? c.verdict, status: s.status ?? c.status,
    fraud_assessment: s.fraud ?? c.fraud_assessment, conversation_mode: s.mode ?? c.conversation_mode,
    interaction_type: s.interaction ?? c.interaction_type, scam_type: s.scam_type ?? c.scam_type,
    current_interaction: s.current_interaction ?? c.current_interaction,
    transport_status: s.transport ?? c.transport_status,
    assistance_kind: s.assistance_kind ?? c.assistance_kind,
    victim_report: typeof s.victim === 'boolean' ? (s.victim ? 1 : 0) : c.victim_report,
  };
}

async function getJSON(url: string, signal?: AbortSignal) {
  const r = await fetch(url, { signal, headers: { Accept: 'application/json' } });
  if (!r.ok) throw new Error(url + ' answered ' + r.status);
  return r.json();
}

function toCaseData(d: any): CaseData {
  return {
    participant: d.participant, checklist: d.checklist, related: d.related,
    report_state: d.report_state, messages: d.messages || [],
    case: { ...d.case, turns: d.turns, current_interaction: d.state?.current_interaction ?? d.case.current_interaction },
    intel: d.intel || [], events: d.events || [], evidence: d.evidence || [], reviews: d.reviews || [],
    evidence_records: d.evidence_records, item_reviews: d.item_reviews, partial: {},
  };
}

function sameIntel(a: Intel, kind: string, value: string) {
  return a.kind === kind && a.value === value;
}

function eventIntel(id: string, d: any, ts: string): Intel {
  return { id: d.intel_id ?? d.id, case_id: id, kind: d.kind, value: d.value, message_id: d.message_id,
    first_seen: d.first_seen ?? ts, source: d.source, grounded: d.grounded ?? 1, role: d.role,
    category: d.category, review: d.review };
}

function addIntel(list: Intel[], item: Intel): Intel[] {
  const i = list.findIndex((x) => sameIntel(x, item.kind, item.value));
  if (i < 0) return [...list, item];
  if (!list[i].grounded && item.grounded) return list.map((x, j) => (j === i ? { ...x, ...item } : x));  // upgraded
  return list;
}

const submission = ['pending', 'submitted', 'accepted', 'queued', 'sending', 'sent'];
const terminal = new Set(['delivered', 'failed', 'undelivered', 'canceled']);

// The same commit can arrive via a snapshot and a replay. Ignore an earlier stage
// while the case refresh retrieves the authoritative status and channel totals.
function updateDelivery(messages: Msg[], id: string, { messageId, delivery }: { messageId: number; delivery: string }) {
  return messages.map(m => {
    if (m.case_id !== id || m.id !== messageId || terminal.has(m.delivery || '')) return m;
    if (submission.includes(delivery) && submission.indexOf(delivery) < submission.indexOf(m.delivery || '')) return m;
    return { ...m, delivery };
  });
}

export function useStore(): Store {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [rows, setRows] = useState<Record<string, Case>>({});
  const [intelByCase, setIntelByCase] = useState<Record<string, Intel[]>>({});
  const [feed, setFeed] = useState<Msg[]>([]);
  const [scammerTimes, setScammerTimes] = useState<string[]>([]);
  const [details, setDetails] = useState<Record<string, CaseData>>({});
  const [detailState, setDetailState] = useState<Record<string, DetailState>>({});
  const network = useNetworks();
  const { loadNetworks, invalidateNetworks } = network;
  const active = useRef(new Set<string>());
  const [actions, setActions] = useState(new Set<string>());
  const [speed, setSpeed] = useState<Record<string, any>>({});
  const [ratelimit, setRatelimit] = useState<Record<string, any>>({});
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [loadingMore, setLoadingMore] = useState(false);
  const [flashNetwork, setFlashNetwork] = useState<string | null>(null);
  const pending = useRef<Ev[]>([]);
  const recentEvents = useRef(new Set<number>());
  const ready = useRef(false);
  const detailsRef = useRef<Record<string, CaseData>>({});
  const inFlight = useRef(new Map<string, AbortController>());
  const refreshSeq = useRef(0);
  const refreshTimer = useRef<number | undefined>(undefined);
  const rowsRef = useRef<Record<string, Case>>({});
  const cursor = useRef<{ updated_at: string; id: string } | null>(null);  // oldest case row loaded so far
  detailsRef.current = details;
  rowsRef.current = rows;

  const applyPage = useCallback((cases: Case[], intel: Intel[]) => {
    const last = cases[cases.length - 1];
    const cur = cursor.current;
    if (last && (!cur || last.updated_at < cur.updated_at || (last.updated_at === cur.updated_at && last.id < cur.id))) {
      cursor.current = { updated_at: last.updated_at, id: last.id };
    }
    setRows((prev) => {
      const next = { ...prev };
      for (const c of cases) {
        if ((prev[c.id]?.decision_revision ?? -1) <= (c.decision_revision ?? -1)) next[c.id] = c;
      }
      return next;
    });
    setIntelByCase((prev) => {
      const next = { ...prev };
      for (const c of cases) next[c.id] = [];
      for (const i of intel) if (i.case_id) next[i.case_id] = [...(next[i.case_id] || []), i];
      return next;
    });
  }, []);

  const refresh = useCallback(async () => {
    const seq = ++refreshSeq.current;
    try {
      const d: Snapshot = await getJSON('/api/v1/dashboard?limit=' + PAGE);
      if (seq !== refreshSeq.current) return;  // a newer refresh is on its way
      setSnapshot(d);
      applyPage(d.cases, d.intel);
      setFeed(d.feed);
      setScammerTimes(d.scammer_times);
      setLoadError('');
    } catch (e: any) {
      if (seq === refreshSeq.current) setLoadError(String(e?.message || e));
    }
  }, [applyPage]);

  const scheduleRefresh = useCallback(() => {
    if (refreshTimer.current !== undefined) return;
    refreshTimer.current = window.setTimeout(() => {
      refreshTimer.current = undefined;
      refresh();
    }, REFRESH_AFTER_MS);
  }, [refresh]);

  const loadMore = useCallback(async () => {
    setLoadingMore(true);
    try {
      const c = cursor.current;
      const after = c ? '&before=' + encodeURIComponent(c.updated_at) + '&before_id=' + encodeURIComponent(c.id) : '';
      const d = await getJSON('/api/v1/dashboard?limit=' + PAGE + after);
      applyPage(d.cases, d.intel);
    } catch (e: any) {
      setLoadError(String(e?.message || e));
    } finally {
      setLoadingMore(false);
    }
  }, [applyPage]);

  const loadDetail = useCallback(async (id: string, force = false) => {
    const earlier = inFlight.current.get(id);
    if (!force && earlier) return;
    earlier?.abort();
    const controller = new AbortController();
    inFlight.current.set(id, controller);
    setDetailState(s => ({ ...s, [id]: 'loading' }));
    try {
      const d = await getJSON('/api/v1/cases/' + encodeURIComponent(id), controller.signal);
      if (controller.signal.aborted) return;
      if (d.case?.id !== id) throw new Error('Unexpected case');
      const cd = toCaseData(d);
      setDetails(prev => {
        const existing = prev[id];
        if ((existing?.case.decision_revision ?? -1) > (cd.case.decision_revision ?? -1)) return prev;
        return { ...prev, [id]: { ...cd, partial: existing?.partial || {} } };
      });
      setIntelByCase(prev => ({ ...prev, [id]: cd.intel }));
      setRows(prev => {
        const row = prev[id];
        if (!row || (row.decision_revision ?? -1) > (cd.case.decision_revision ?? -1)) return prev;
        return { ...prev, [id]: { ...row, ...cd.case } };
      });
      setDetailState(s => {
        const next = { ...s };
        delete next[id];
        return next;
      });
    } catch {
      if (!controller.signal.aborted) setDetailState(s => ({ ...s, [id]: 'error' }));
    } finally {
      if (inFlight.current.get(id) === controller) inFlight.current.delete(id);
    }
  }, []);

  const detailTimers = useRef(new Map<string, number>());
  const invalidateDetail = useCallback((id: string) => {
    const timers = detailTimers.current;
    if (timers.has(id)) return;
    inFlight.current.get(id)?.abort();
    setDetailState(s => ({ ...s, [id]: 'loading' }));
    timers.set(id, window.setTimeout(() => {
      timers.delete(id);
      loadDetail(id, true);
    }, 100));
  }, [loadDetail]);

  // Keep pending requests tied to a case even when the reviewer switches pages. Drafts
  // stay inside keyed forms. The server snapshot, not response arrival order, wins.
  const busy: Store['busy'] = (id, action) => actions.has(id + '/' + action);
  const submit: Store['submit'] = async (id, action, body) => {
    const key = id + '/' + action;
    if (active.current.has(key)) return;
    active.current.add(key);
    setActions(new Set(active.current));
    try {
      const r = await fetch('/api/v1/cases/' + key, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      if (!r.ok) throw new Error(r.status === 409 ? 'Conflict' : 'Action failed');
      if (action !== 'report/regenerate') invalidateNetworks();
    } finally {
      // A lost HTTP response may still have committed the action.
      invalidateDetail(id);
      refresh();
      active.current.delete(key);
      setActions(new Set(active.current));
    }
  };

  const apply = useCallback((ev: Ev) => {
    if (ev.id != null) {
      const ids = recentEvents.current;
      if (ids.has(ev.id)) return;
      ids.add(ev.id);
      if (ids.size > 2000) ids.delete(ids.values().next().value!);
    }
    if (ev.type === 'metrics.speed') setSpeed((s) => ({ ...s, [ev.data.step]: { ...ev.data, ts: ev.ts } }));
    if (ev.type === 'ratelimit.status') setRatelimit((s) => ({ ...s, [ev.data.model]: ev.data }));
    if (ev.type === 'network.invalidated') {
      invalidateNetworks();
      return;
    }
    if (ev.type === 'network.updated') {
      invalidateNetworks();
      setFlashNetwork(ev.data.network_id);
      window.setTimeout(() => setFlashNetwork(null), 3000);
      return;
    }
    const id = ev.case_id;
    if (!id) return;
    const d = ev.data || {};
    if (REFRESH_ON.has(ev.type) || !rowsRef.current[id]) scheduleRefresh();
    if (DETAIL_ON.has(ev.type) && (detailsRef.current[id] || inFlight.current.has(id))) {
      // The server knows which report revision is current, including late completions and failed retries.
      invalidateDetail(id);
    }
    if (ev.type === 'case.reviewed' || ev.type === 'evidence.reviewed' || ev.type === 'intel.extracted'
        || (ev.type === 'case.state' && (d.dimension === 'fraud' || d.state?.victim))) invalidateNetworks();

    const assistant = ev.type === 'persona.reply' || d.role === 'persona';
    // rows: verdict and status changes show at once; new cases arrive with the next refresh
    setRows((prev) => {
      const row = prev[id];
      if (!row) return prev;
      let next: Case = { ...row, updated_at: ev.ts };
      if (ev.type === 'case.state') next = applyState(next, d);
      if (ev.type === 'case.summary') {
        next = { ...next, summary: d.summary || next.summary, status: next.decision_revision ? next.status : d.status || next.status };
      }
      if ((ev.type === 'message.received' || ev.type === 'persona.reply') && d.text
          && (!row.last_message_at || row.last_message_at <= ev.ts)) {
        next = { ...next, last_message: d.text, last_message_at: ev.ts };
      }
      if (ev.type === 'persona.reply' && d.mode === 'guidance' && !d.loss_claim_disputed) next = { ...next, victim_report: 1 };
      if (ev.type === 'case.reviewed') next = { ...next, review_status: d.decision };
      return { ...prev, [id]: next };
    });

    if ((ev.type === 'message.received' || ev.type === 'persona.reply') && d.message_id != null) {
      const msg: Msg = {
        id: d.message_id, case_id: id, channel: ev.channel, role: assistant ? 'persona' : 'scammer', text: d.text, ts: ev.ts,
        delivery: ev.type === 'persona.reply' ? 'pending' : '',
      };
      setFeed((f) => (f.some((m) => m.id === msg.id) ? f : [...f, msg].slice(-FEED_KEEP)));
      if (msg.role === 'scammer' && !d.practice) setScammerTimes((t) => [...t, ev.ts]);
    }
    if (ev.type === 'message.delivery' && d.message_id != null) {
      setFeed((f) => updateDelivery(f, id, { messageId: d.message_id, delivery: d.delivery }));
    }
    if (ev.type === 'intel.extracted') {
      const item = eventIntel(id, d, ev.ts);
      setIntelByCase((prev) => (prev[id] ? { ...prev, [id]: addIntel(prev[id], item) } : prev));
    }

    setDetails((prev) => {
      const cd = prev[id];
      if (!cd) return prev;
      if (ev.id != null && cd.events.some((e) => e.id === ev.id)) return prev;
      const next: CaseData = { ...cd, partial: { ...cd.partial } };
      if (ev.type !== 'transcript.partial' && ev.type !== 'ratelimit.status') next.events = [...cd.events, ev].slice(-1500);
      if ((ev.type === 'message.received' || ev.type === 'persona.reply') && d.message_id != null
          && !cd.messages.some((m) => m.id === d.message_id)) {
        next.messages = [...cd.messages, {
          id: d.message_id, case_id: id, channel: ev.channel, role: assistant ? 'persona' : 'scammer', text: d.text, ts: ev.ts,
          delivery: ev.type === 'persona.reply' ? 'pending' : '',
        }];
      }
      if (ev.type === 'message.delivery' && d.message_id != null) {
        next.messages = updateDelivery(cd.messages, id, { messageId: d.message_id, delivery: d.delivery });
      }
      if (ev.type === 'intel.extracted') {
        next.intel = addIntel(cd.intel, eventIntel(id, d, ev.ts));
      }
      if (ev.type === 'case.state') next.case = applyState(next.case, d);
      if (ev.type === 'case.summary') {
        next.case = { ...next.case, summary: d.summary || next.case.summary,
          status: next.case.decision_revision ? next.case.status : d.status || next.case.status };
      }
      if (ev.type === 'message.received') next.case = { ...next.case, turns: next.messages.filter((m) => m.role === 'scammer').length };
      if (ev.type === 'persona.reply' && d.mode === 'guidance' && !d.loss_claim_disputed) next.case = { ...next.case, victim_report: 1 };
      if (ev.type === 'case.reviewed') {
        next.case = { ...next.case, review_status: d.decision };
        if (!cd.reviews.some((r) => r.id === d.review_id)) {
          next.reviews = [...cd.reviews, { id: d.review_id, case_id: id, decision: d.decision, note: d.note || '', reviewer: d.reviewer || '', created_at: ev.ts }];
        }
      }
      // captions arrive redacted; text is the whole caption so far (older servers sent only the delta)
      if (ev.type === 'transcript.partial') next.partial[d.speaker] = d.text ?? ((next.partial[d.speaker] || '') + (d.delta || ''));
      if (ev.type === 'transcript.final') next.partial[d.speaker] = '';
      next.case = { ...next.case, updated_at: ev.ts };
      return { ...prev, [id]: next };
    });
  }, [invalidateDetail, invalidateNetworks, scheduleRefresh]);

  const onEvent = useCallback((ev: Ev) => {
    if (!ready.current) pending.current.push(ev);
    else apply(ev);
  }, [apply]);

  const connected = useEventStream(onEvent);
  const { health, refreshHealth, systemStatus } = useHealth(connected);
  const wasConnected = useRef(false);
  useEffect(() => {
    if (!connected) return;
    // A replacement EventSource may not have the previous Last-Event-ID.
    if (wasConnected.current) {
      refresh();
      invalidateNetworks();
    }
    wasConnected.current = true;
  }, [connected, refresh, invalidateNetworks]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      await refresh();
      if (cancelled) return;
      // Slow optional endpoints must not delay case updates or network invalidations.
      loadNetworks();
      ready.current = true;
      setLoaded(true);
      const buffered = pending.current;
      pending.current = [];
      buffered.forEach(apply);
    })();
    return () => {
      cancelled = true;
      detailTimers.current.forEach(t => window.clearTimeout(t));
      detailTimers.current.clear();
      if (refreshTimer.current !== undefined) window.clearTimeout(refreshTimer.current);
    };
  }, [apply, refresh, loadNetworks]);

  // A just-reviewed case may have left an older network. Hide those leads until refreshed.
  const eligible = network.networks.filter(n => n.case_ids.every(id => !rows[id] || isLead(rows[id])));
  const superseded = eligible.length !== network.networks.length && network.networkStatus === 'ready';
  return {
    snapshot, rows, intelByCase, feed, scammerTimes, details, detailState, loadDetail, loadMore, loadingMore, loadError,
    ...network, networks: eligible, networkStatus: superseded ? 'error' : network.networkStatus,
    retry: refresh, busy, submit, health, systemStatus, speed, ratelimit, connected, loaded, flashNetwork, refreshHealth,
  };
}

/** The full record of one case, loaded when a page shows it. */
export function useCaseDetail(store: Store, id: string | null | undefined) {
  const { loadDetail } = store;
  // A membership change in a different case can invalidate this case's report.
  const related = store.networks.find(n => id && n.case_ids.includes(id));
  const membership = JSON.stringify(related || null);
  const previous = useRef<{ id: string; membership: string }>();
  const disconnected = useRef(false);
  useEffect(() => {
    if (!store.connected) {
      if (previous.current?.id === id) disconnected.current = true;
    } else if (disconnected.current) {
      disconnected.current = false;
      if (id) loadDetail(id, true);
    }
  }, [id, store.connected, loadDetail]);
  useEffect(() => {
    if (!id || store.networkStatus !== 'ready') return;
    if (previous.current?.id === id && previous.current.membership !== membership) loadDetail(id, true);
    previous.current = { id, membership };
  }, [id, membership, store.networkStatus, loadDetail]);
  useEffect(() => {
    if (id) loadDetail(id);
  }, [id, loadDetail]);
  const state = id ? store.detailState[id] : undefined;
  return { cd: id && state !== 'error' ? store.details[id] : undefined, state };
}

export function sortedRows(store: Store, keep: (c: Case) => boolean = () => true): Case[] {
  return Object.values(store.rows).filter(keep).sort((a, b) => b.updated_at.localeCompare(a.updated_at));
}
