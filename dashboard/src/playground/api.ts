export type Mode = 'interactive' | 'guided' | 'imported';
export type Provider = 'simulated' | 'limited' | 'live';
export interface Scenario {id: string; title: string; description: string; steps: number}
export interface Investigation {
  id: string;
  mode: Mode;
  scenario?: string | null;
  status: string;
  created_at: string;
  turns: number;
  fraud_assessment: string;
  victim_report?: boolean;
}
export interface Session {
  provider: Provider;
  expires_at: string;
  limits: { cases: number; messages: number; attempts: number };
  remaining_attempts: number;
  scenarios: Scenario[];
  cases: Investigation[];
}
export interface ImportLine {
  role: 'sender' | 'assistant';
  text: string;
  timestamp?: string;
}
export interface Observation {
  id: number;
  role: ImportLine['role'];
  text: string;
  ts: string;
  source_timestamp?: string | null;
  provenance: string;
  delivery: string;
}
export interface Evidence {
  item_id?: number; revision?: number; decision?: string | null; confirmable?: boolean;
  reviews?: {decision: string; at: string}[];
  kind: string;
  value: string;
  category: string;
  method: string;
  role?: string;
  superseded_by?: number | string | null;
  message_id?: number | null;
  sources?: { message_id: number }[];
  suspect: boolean;
}
export interface Snapshot {
  related?: import('../lib/types').RelatedCase[];
  checklist?: import('../lib/types').ChecklistState;
  participant?: import('../lib/types').ParticipantState | null;
  case: Investigation & {
    step: number;
    completed_at?: string | null;
    completion_reason: string;
    interaction_type: string;
    conversation_mode: string;
    assistance_kind: string;
    victim_report: boolean;
    scam_type: string;
    duration_seconds?: number | null;
  };
  provider: Provider;
  decision: {confidence?: string | null; reason: string; uncertain: boolean; explanation: string};
  messages: Observation[];
  evidence: Evidence[];
  activity: {id: number; ts: string; type: string; label: string; message_id?: number | null}[];
  report_state: {
    status: 'not_generated' | 'generating' | 'available' | 'outdated' | 'failed';
    generated_at?: string | null;
    error?: string | null;
    report?: {
      version: number;
      summary: string;
      risk?: string;
      key_points?: string[];
      recommended_action?: string;
      modus_operandi?: string;
    } | null;
  };
}

export const BASE = '/api/v1/playground';

export class PlaygroundError extends Error {
  constructor(public status: number) {
    super(({
      401: 'Your session expired. Start a new session to continue.',
      403: 'This action is unavailable for the current session.',
      404: 'This investigation is no longer available in this session.',
      409: 'The investigation changed. Check the latest messages before continuing.',
      413: 'This content exceeds the size limit. Shorten it and try again.',
      422: 'Check the message length, speaker labels and timestamps.',
      429: 'A usage limit has been reached. Check the session limits before trying again.',
    } as Record<number, string>)[status] || 'The service did not confirm this request. Check your connection and retry.');
  }
}

export async function request<T>(path: string, data?: object, signal?: AbortSignal): Promise<T> {
  const timeout = AbortSignal.timeout(data ? 90000 : 20000);
  const response = await fetch(BASE + path, {
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout, cache: 'no-store', credentials: 'same-origin',
    ...(data ? { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Playground': '1' },
      body: JSON.stringify(data) } : {}),
  });
  if (!response.ok) throw new PlaygroundError(response.status);
  return response.json();
}

export function describe(error: unknown): string {
  return error instanceof PlaygroundError ? error.message : new PlaygroundError(0).message;
}

export const words = (value?: string) => value?.replace(/_/g, ' ') || 'Unknown';

export function time(iso: string, date = false) {
  const value = new Date(iso);
  return isNaN(value.getTime()) ? '' : value.toLocaleString(undefined, {
    ...(date ? { month: 'short', day: 'numeric' } : {}),
    hour: '2-digit', minute: '2-digit', second: '2-digit',
  });
}

export const modeLabels: Record<Mode, string> = {
  interactive: 'Interactive chat', guided: 'Guided simulation', imported: 'Analyse conversation',
};
export function assessment(value: string) {
  return ({
    unknown: 'Insufficient information', suspected: 'Suspicious activity',
    needs_review: 'Needs review', legitimate: 'Legitimate conversation', confirmed: 'Confirmed by reviewer',
  } as Record<string, string>)[value] || words(value);
}

export type Choose = (mode?: Mode, scenario?: string, play?: boolean) => void;
