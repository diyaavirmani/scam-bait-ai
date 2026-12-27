import { useCallback, useEffect, useRef, useState } from 'react';
import { BASE, describe, PlaygroundError, request, type ImportLine, type Session, type Snapshot } from './api';

type Command = { type: 'cases'; mode: 'interactive' | 'guided'; scenario?: string }
  | { type: 'import'; messages: ImportLine[] }
  | { type: 'messages'; text: string }
  | { type: 'next'; step: number }
  | { type: 'review'; item_id: number; expected_revision: number; decision: string; replacement_id?: number }
  | { type: 'finish' | 'report' };
const resumeKey = 'scambait.playground.current';

// Only a non-secret case reference survives refresh. Ownership is checked by the server.
function remember(id?: string) {
  try {
    if (id) sessionStorage.setItem(resumeKey, id);
    else sessionStorage.removeItem(resumeKey);
  } catch { /* History remains available if storage is disabled. */ }
}

function remembered(session: Session) {
  try {
    const id = sessionStorage.getItem(resumeKey);
    return session.cases.find(c => c.id === id)?.id;
  } catch { return undefined; }
}

export function useInvestigation() {
  const [session, setSession] = useState<Session>();
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [selected, setSelected] = useState<string>();
  const [busy, setBusy] = useState<Command['type'] | 'session' | 'reset'>();
  const [failure, setFailure] = useState<{message: string; retry?: () => void}>();
  const [connected, setConnected] = useState<boolean>();
  const [sessionVersion, setSessionVersion] = useState(0);
  const [stale, setStale] = useState(false);
  const [running, setRunning] = useState(false);
  const [manual, setManual] = useState(false);
  const revision = useRef(0);
  const pending = useRef(false);
  const activeRequest = useRef<AbortController>();
  const canSend = Boolean(session && session.remaining_attempts > 0);
  const full = Boolean(session && session.cases.length >= session.limits.cases);
  const activeId = useRef<string>();
  const retry = useRef<{key: string; client_id: string}>();
  const interrupted = useRef(false);
  const scenario = session?.scenarios.find(s => s.id === snapshot?.case.scenario);
  const closed = snapshot?.case.status === 'closed';
  const activeSession = Boolean(session);

  function switchTo(id?: string) {
    activeId.current = id;
    setSelected(id);
    setManual(false);
    setRunning(false);
    setFailure(undefined);
    setStale(false);
    retry.current = undefined;
    if (id && location.search) {
      const url = new URL(location.href);
      if (url.searchParams.has('scenario')) {
        url.searchParams.delete('scenario');
        history.replaceState(history.state, '', url);
      }
    }
    remember(id);
  }

  const expire = useCallback(() => {
    revision.current++;
    pending.current = false;
    setBusy(undefined);
    switchTo();
    setSession(undefined);
    setConnected(undefined);
    setSnapshot(undefined);
    setFailure({ message: new PlaygroundError(401).message });
  }, []);

  // A read must never undo a send, case switch or reset that began while it was in flight.
  const refresh = useCallback(async () => {
    if (pending.current) {
      interrupted.current = true;
      return;
    }
    const id = activeId.current;
    const sequence = ++revision.current;
    try {
      const [current, data] = await Promise.all([
        request<Session>('/session'), id && request<Snapshot>('/cases/' + id),
      ]);
      if (sequence !== revision.current) return;
      setSession(current);
      if (data && data.case.id === id) setSnapshot(data);
      setStale(false);
    } catch (err) {
      if (sequence !== revision.current) return;
      if (err instanceof PlaygroundError && err.status === 401) return expire();
      if (err instanceof PlaygroundError && err.status === 404) {
        switchTo();
        setSnapshot(undefined);
        setFailure({ message: describe(err) });
        return;
      }
      setRunning(false);
      setStale(true);
    }
  }, [expire]);

  function begin(action: NonNullable<typeof busy>) {
    if (pending.current) return false;
    revision.current++;
    pending.current = true;
    setBusy(action);
    setFailure(undefined);
    return true;
  }

  function end() {
    pending.current = false;
    setBusy(undefined);
    if (interrupted.current) {
      interrupted.current = false;
      void refresh();
    }
  }

  async function start(reset = false) {
    // Reset can supersede a turn already in flight. The server invalidates the session.
    if (reset && activeRequest.current) {
      activeRequest.current.abort();
      activeRequest.current = undefined;
      pending.current = false;
    }
    if (!begin(reset ? 'reset' : 'session')) return;
    setRunning(false);
    try {
      const result = await request<Session>(reset ? '/reset' : '/session', {});
      const id = !reset && !new URLSearchParams(location.search).has("scenario") && remembered(result);
      setSession(result);
      if (reset) setSessionVersion(v => v + 1);
      switchTo(id || undefined);
      setSnapshot(undefined);
      if (id) interrupted.current = true;
    } catch (err) {
      setFailure({ message: describe(err), retry: () => start(reset) });
    } finally { end(); }
  }

  useEffect(() => {
    let cancelled = false;
    queueMicrotask(() => { if (!cancelled) void start(); });
    return () => { cancelled = true; activeRequest.current?.abort(); };
  }, []);

  function open(id?: string) {
    if (pending.current) return;
    revision.current++;
    switchTo(id);
    setSnapshot(undefined);
    if (id) void refresh();
  }

  async function send(command: Command, done?: () => void) {
    if (!begin(command.type)) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    const { type, ...fields } = command;
    const newCase = type === 'cases' || type === 'import';
    const path = newCase ? '/' + type : '/cases/' + activeId.current + '/' + type;
    const key = path + JSON.stringify(fields);
    // A retry reuses the outstanding request ID, even if the user presses Enter again.
    try {
      if (retry.current?.key !== key) retry.current = {key, client_id: crypto.randomUUID()};
      const data = await request<Snapshot>(path, { ...fields, client_id: retry.current.client_id }, controller.signal);
      if (controller.signal.aborted) return;
      if (!newCase && data.case.id !== activeId.current) throw new PlaygroundError(409);
      if (newCase) switchTo(data.case.id);
      setSnapshot(data);
      retry.current = undefined;
      setStale(false);
      setSession(current => current && { ...current, cases: [data.case, ...current.cases.filter(c => c.id !== data.case.id)] });
      done?.();
      if (data.case.status === 'closed' || (data.provider === 'limited' && snapshot?.provider !== 'limited')) {
        setRunning(false);
      }
      interrupted.current = true;
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err instanceof PlaygroundError && err.status === 401) return expire();
      setRunning(false);
      const conflict = err instanceof PlaygroundError && err.status === 409;
      if (conflict) interrupted.current = true;
      setFailure({ message: describe(err), retry: conflict ? undefined : () => send(command, done) });
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = undefined;
        end();
      }
    }
  }

  useEffect(() => {
    if (!activeSession) return;
    let source: EventSource;
    let retryTimer: number | undefined;
    let timer: number | undefined;
    const sync = () => {
      if (timer !== undefined) return;
      timer = window.setTimeout(() => { timer = undefined; void refresh(); }, 100);
    };
    const connect = () => {
      source = new EventSource(BASE + '/events');
      source.onopen = () => { setConnected(true); sync(); };
      source.onerror = () => {
        setConnected(false);
        sync();
        if (source.readyState === EventSource.CLOSED) retryTimer = window.setTimeout(connect, 5000);
      };
      source.onmessage = e => {
        try {
          const event = JSON.parse(e.data);
          if (event.case_id === activeId.current) sync();
        } catch { /* State comes from the committed snapshot. */ }
      };
    };
    connect();
    window.addEventListener('focus', sync);
    return () => {
      window.clearTimeout(timer);
      window.clearTimeout(retryTimer);
      source.close();
      window.removeEventListener('focus', sync);
    };
  }, [activeSession, sessionVersion, refresh]);

  useEffect(() => {
    if (!activeSession || (connected && snapshot?.report_state.status !== 'generating')) return;
    const timer = window.setInterval(refresh, connected ? 5000 : 10000);
    return () => window.clearInterval(timer);
  }, [activeSession, connected, snapshot?.report_state.status, refresh]);

  useEffect(() => {
    if (!running || busy || stale || !snapshot || !scenario || closed || manual) return;
    if (!canSend || snapshot.case.mode !== 'guided' || snapshot.case.step >= scenario.steps) setRunning(false);
    else void send({ type: 'next', step: snapshot.case.step });
  }, [running, busy, stale, snapshot, scenario, closed, manual, canSend]);

  return { session, canSend, full, selected, snapshot, scenario, busy, closed, failure, stale, connected, running, manual,
    start, open, refresh, send, setRunning, setManual, dismiss: () => setFailure(undefined) };
}

export type Controller = ReturnType<typeof useInvestigation>;
