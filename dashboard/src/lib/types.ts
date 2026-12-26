export interface Ev {
  id: number | null;
  ts: string;
  case_id: string | null;
  channel: string;
  type: string;
  data: any;
}
export interface Case {
  id: string;
  channel: string;
  external_id: string;
  status: string;
  scam_type: string;
  verdict: string;
  summary: string;
  created_at: string;
  updated_at: string;
  victim_report?: number;
  /** latest human review: confirmed_scam, not_scam, needs_more_info or empty */
  review_status?: string;
  /** v3 committed session state; decision_revision orders case.state events (older ones are ignored) */
  decision_revision?: number;
  fraud_assessment?: string;
  conversation_mode?: string;
  interaction_type?: string;
  turns?: number;
  message_count?: number;
  intel_count?: number;
  last_message_at?: string | null;
}
export interface Msg {
  id: number;
  case_id: string;
  role: 'scammer' | 'persona';
  text: string;
  ts: string;
  /** persona replies: pending, sent, failed, unknown, returned (API) or spoken (call) */
  delivery?: string;
  /** characters that arrived; more than text.length means the stored text was cut */
  received_chars?: number;
  verdict?: string;
}
export interface Intel {
  case_id?: string;
  kind: string;
  value: string;
  message_id?: number | null;
  first_seen?: string;
  source?: string | null;
  /** 1: the sender wrote it (message_id is the source). 0: a model suggestion only, not evidence. */
  grounded?: number | boolean;
  role?: string;
  verdict?: string;
}
export interface Evidence { kind: string; path: string; sha256: string; created_at: string; }
export interface Review { id: number; case_id: string; decision: string; note: string; reviewer: string; created_at: string; }
export interface CaseData {
  case: Case;
  messages: Msg[];
  intel: Intel[];
  events: Ev[];
  evidence: Evidence[];
  reviews: Review[];
  partial: Record<string, string>;
}
export interface SharedId {
  field: string;
  value: string;
  case_count: number;
  evidence?: { case_id: string; message_id: number | null }[];
}
export interface Network {
  network_id: string;
  case_ids: string[];
  shared: SharedId[];
  first_seen?: string;
  last_seen?: string;
  scam_types?: string[];
  status?: string;
}
export interface Totals {
  cases: number;
  confirmed_scams: number;
  not_scam: number;
  needs_review: number;
  victim_reports: number;
  active_engagements: number;
  identifiers_from_sender: number;
  model_only_suggestions: number;
  sender_replies: number;
  reply_minutes: number;
  long_gaps: number;
  undelivered_replies: number;
}
export interface Snapshot {
  generated_at: string;
  totals: Totals;
  definitions: Record<string, string>;
  total_cases: number;
  reply_gap_limit_s: number;
  max_turns: number;
  cases: Case[];
  intel: Intel[];
  feed: Msg[];
  scammer_times: string[];
}
export interface Health {
  status: string;
  checks: {
    database: boolean;
    models: { ok: boolean; detail: string; models?: string[] };
    decisions: { available: boolean; reason: string };
  };
  /** false: the dashboard is open to anyone with the link (demo mode, synthetic data only) */
  dashboard_auth?: boolean;
}
