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
  synthetic?: boolean | number;
  transport_status?: string;
  current_interaction?: string;
  last_message?: string | null;
  communication_stats?: {
    voice_transport?: 'gather' | 'stream';
    practice?: boolean;
    duration_seconds?: number | null;
    incoming: number;
    outgoing: number;
    delivery?: Record<string, number>;
    estimated_segments?: number | null;
    reported_segments?: number | null;
  };
  status: string;
  completion_reason?: string;
  completed_at?: string;
  imported?: number | boolean;
  scam_type: string;
  verdict: string;
  summary: string;
  created_at: string;
  updated_at: string;
  victim_report?: number;
  assistance_kind?: 'help' | 'possible_loss' | 'reported_loss' | '';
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
export type Assessment = Pick<Case, 'verdict' | 'victim_report' | 'fraud_assessment' | 'assistance_kind' | 'review_status'>;
export interface Msg extends Partial<Assessment> {
  id: number;
  case_id: string;
  role: 'scammer' | 'persona';
  provenance?: string;
  source_timestamp?: string | null;
  text: string;
  ts: string;
  channel?: string;
  /** Provider submission, delivery callback or call playback observation. */
  delivery?: string;
  /** characters that arrived; more than text.length means the stored text was cut */
  received_chars?: number;
}
export interface Intel extends Partial<Assessment> {
  id?: number;
  category?: string;
  review?: EvidenceDecision | null;
  case_id?: string;
  kind: string;
  value: string;
  message_id?: number | null;
  first_seen?: string;
  source?: string | null;
  /** 1: the sender wrote it (message_id is the source). 0: a model suggestion only, not evidence. */
  grounded?: number | boolean;
  role?: string;
}
export interface Evidence { kind: string; path: string; sha256: string; created_at: string; }
export interface Review { id: number; case_id: string; decision: string; note: string; reviewer: string; created_at: string; }
export type EvidenceDecision = Pick<Review, 'decision' | 'note' | 'reviewer' | 'created_at'>;
export interface ItemReview extends Review { corrected_value?: string | null; kind: string; norm: string; }
export interface EvidenceRecord {
  revision?: number; confirmable?: boolean; transcription_only?: boolean; message_id?: number | null;
  kind: string;
  value: string;
  norm: string;
  category: string;
  basis: string;
  grounded: boolean;
  method?: string;
  role?: string;
  reported_by: string[];
  sources: { case_id: string; message_id: number }[];
  review?: EvidenceDecision | null;
  intel_ids: number[];
  reason?: string;
  first_seen?: string;
}
export interface Report {
  analytics?: {
    financial: {role: string; value: string | null; message_id: number; corrected: boolean; correction_message_ids: number[]}[];
    evidence: {active: number; human_reviewed: number; rejected: number; corrected: number; unverified: number};
    related: RelatedCase[];
    unresolved: string[];
  };
  version?: number; generated_by?: string; summary: string; modus_operandi?: string; key_points?: string[];
  identifiers_removed?: number; risk?: string; recommended_action?: string;
}
export interface ReportState {
  status: 'not_generated' | 'generating' | 'available' | 'outdated' | 'failed';
  report: Report | null;
  revision?: string;
  versions?: { report: Report; generated_at?: string }[];
  generated_at?: string | null;
  error?: string | null;
}
interface Observation { intent: string; reason: string; message_id: number }
export interface ParticipantState extends Observation {
  mode: string; warning_signs: boolean; clarify: boolean; transaction: string | null; history: Observation[];
}
export interface ChecklistState {
  category: string | null; review: boolean; next_action: string; established: number; applicable: number;
  objectives: { id: string; observation: string; status: string; message_ids: number[]; evidence_ids: number[] }[];
}
export interface RelatedCase {
  via?: string | null;
  case_id: string; channel: string | null; relationship: 'shared' | 'similar' | 'both' | 'indirect';
  shared: {kind: string; here: number; there: number}[];
  script: {similarity: number; sources: number[][]} | null;
}
export interface CaseData {
  related?: RelatedCase[];
  checklist?: ChecklistState;
  participant?: ParticipantState | null;
  report_state?: ReportState;
  evidence_records?: EvidenceRecord[];
  item_reviews?: ItemReview[];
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
  provisional?: boolean;
  case_ids: string[];
  shared: SharedId[];
  first_seen?: string;
  last_seen?: string;
  scam_types?: string[];
  status?: string;
}
export interface Totals {
  cases: number;
  active_calls?: number;
  incoming_sms?: number;
  telegram_conversations?: number;
  available_reports?: number;
  channel_counts?: Record<string, number>;
  confirmed_scams: number;
  suspected_scams: number;
  active_conversations: number;
  closed_conversations: number;
  unknown: number;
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
  live_only?: boolean;
  reply_gap_limit_s: number;
  max_turns: number;
  cases: Case[];
  intel: Intel[];
  feed: Msg[];
  scammer_times: string[];
}
export interface Health {
  offline_demo?: boolean;
  providers?: import('./health').Providers;
  channels?: { telegram: boolean; voice: boolean; sms?: boolean };
  channel_status?: Partial<Record<'telegram' | 'voice' | 'sms', {
    state: 'disabled' | 'configured' | 'not_configured' | 'degraded' | 'awaiting_first_event' | 'verified' | 'stale';
    pending: number;
  }>>;
  health_freshness_seconds?: number;
  status: string;
  checks: {
    database: boolean;
    models: { ok: boolean; detail: string; models?: string[] };
    decisions: { available: boolean; reason: string };
  };
  /** false: the dashboard is open to anyone with the link (demo mode, synthetic data only) */
  dashboard_auth?: boolean;
}
