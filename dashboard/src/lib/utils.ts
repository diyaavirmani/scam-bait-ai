import { type ClassValue, clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';
import type { Assessment, CaseData, Ev, ReportState } from './types';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

const IST: Intl.DateTimeFormatOptions = { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false };

export function formatTime(iso?: string) {
  if (!iso) return '';
  const d = new Date(iso);
  return isNaN(d.getTime()) ? '' : d.toLocaleTimeString('en-IN', IST) + ' IST';
}

export function formatDateTime(iso?: string) {
  if (!iso) return '';
  const d = new Date(iso);
  return isNaN(d.getTime()) ? '' : d.toLocaleString('en-IN', { ...IST, day: '2-digit', month: 'short' }) + ' IST';
}

export function seconds(ms?: number | null) {
  return typeof ms === 'number' ? (ms / 1000).toFixed(1) + ' s' : '';
}

export function pct(p?: number | null) {
  return typeof p === 'number' ? Math.round(p * 100) + '%' : 'n/a';
}

export function mask(value: string) {
  return value.length <= 4 ? value : '*'.repeat(Math.min(value.length - 4, 8)) + value.slice(-4);
}

export const KIND_LABEL: Record<string, string> = {
  upi: 'UPI', phone: 'Phone', bank_account: 'Bank account', ifsc: 'IFSC', card: 'Card', url: 'Link', apk: 'APK',
  email: 'Email', crypto_wallet: 'Wallet', social_handle: 'Handle', name: 'Name', employee_id: 'Employee ID',
  organisation: 'Organisation', amount: 'Amount', reference_code: 'Reference',
};

export function deciderLabel(decidedBy?: string) {
  if (!decidedBy) return '';
  if (decidedBy.startsWith('cerebras')) return 'Cerebras';
  if (decidedBy === 'decisions') return 'OpenAI Decisions';
  if (decidedBy === 'regex') return 'Regex prefilter';
  return decidedBy;
}

/** Map each persona reply message id to the persona speed metric that preceded it (same case, event order). */
export function personaMeta(cd: CaseData): Record<number, { model?: string; ms?: number; provider?: string; degraded?: boolean }> {
  const out: Record<number, { model?: string; ms?: number; provider?: string; degraded?: boolean }> = {};
  let last: any = null;
  for (const e of cd.events) {
    if (e.type === 'metrics.speed' && e.data?.step === 'persona') last = e.data;
    if (e.type === 'persona.reply' && e.data?.message_id != null) {
      if (e.data.reply_source && e.data.reply_source !== 'model') last = null;
      out[e.data.message_id] = { model: last?.model, ms: last?.ms, provider: last?.provider, degraded: !!e.data.degraded };
      last = null;
    }
  }
  return out;
}

export function detections(cd: CaseData): Ev[] {
  return cd.events.filter((e) => e.type === 'scam.detected');
}

// Older snapshots have only events. Preserve the last success without ignoring a later failed attempt.
export function reportState(cd: CaseData): ReportState {
  if (cd.report_state) return cd.report_state;
  const attempts = cd.events.filter(e => e.type === 'case.summary'
    && (e.data?.report || e.data?.report_error || e.data?.report_status));
  const latest = attempts[attempts.length - 1]?.data;
  const success = attempts.reverse().find(e => e.data.report);
  const failed = latest?.report_error || latest?.report_status === 'failed';
  return {
    status: latest?.report_status === 'generating' ? 'generating' : failed ? (success ? 'outdated' : 'failed')
      : latest?.report_status === 'outdated' ? 'outdated' : success ? 'available' : 'not_generated',
    report: success?.data.report || null, generated_at: success?.ts, error: failed ? 'failed' : null,
  };
}

// Older report writes also populated case.summary. Never redisplay that text as a rolling summary.
export function rollingSummary(cd: CaseData) {
  const summary = cd.case.summary;
  if (!summary || reportState(cd).status !== 'not_generated') return '';
  return cd.events.some(e => e.type === 'case.summary' && e.data?.report?.summary === summary) ? '' : summary;
}

export function ncrpCategory(scamType: string) {
  if (!scamType || scamType === 'unknown' || scamType === 'not_a_scam') return 'Not classified yet';
  if (scamType === 'sextortion') return 'Online and Social Media Related Crime';
  return 'Online Financial Fraud';
}

/** What the sender used an identifier for (app/evidence.py ROLE_LABELS). */
export const ROLE_LABEL: Record<string, string> = {
  payment_destination: 'payment destination', contact: 'contact', app_download: 'app download',
  link_to_open: 'link to open', claimed_identity: 'name the sender gave', account_holder: 'account holder',
  other_person: 'another person', claimed_organisation: 'claimed organisation', requested_amount: 'amount asked for',
};

/** True when the sender wrote the value in a message; false for a model suggestion with no source (not evidence). */
export function isGrounded(i: { grounded?: number | boolean; category?: string }) {
  if (i.category === 'rejected' || i.category === 'unverified') return false;
  return i.grounded === undefined || i.grounded === true || i.grounded === 1;
}

/** Sort before limiting. SQLite ids break time ties. Missing timestamps follow dated items. */
export function newestIntel<T extends { id?: number; first_seen?: string }>(items: readonly T[]): T[] {
  const time = (stamp?: string) => {
    const parsed = Date.parse(stamp || '');
    return Number.isFinite(parsed) ? parsed : Number.NEGATIVE_INFINITY;
  };
  return [...items].sort((a, b) => time(b.first_seen) - time(a.first_seen) || (b.id ?? 0) - (a.id ?? 0));
}

// The legacy scam verdict covers both suspicion and confirmation. Never infer confirmation from it.
export function assessment(c: Partial<Assessment>) {
  if (c.fraud_assessment) return c.fraud_assessment;
  if (c.review_status === 'confirmed_scam') return 'confirmed';
  if (c.review_status === 'not_scam' || c.verdict === 'not_scam') return 'legitimate';
  return c.verdict === 'scam' ? 'suspected' : 'unknown';
}

export function isLead(c: Partial<Assessment>, scope?: 'confirmed' | 'suspected') {
  if (c.victim_report) return false;
  const fraud = assessment(c);
  return scope ? fraud === scope : fraud === 'confirmed' || fraud === 'suspected';
}

export function caseLabel(c: Partial<Assessment>): { text: string; tone: string } {
  const fraud = assessment(c);
  if (c.victim_report) return { text: 'assistance', tone: 'bg-amber-50 text-amber-800 border-amber-200' };
  if (fraud === 'suspected') return { text: 'suspected scam', tone: 'bg-orange-50 text-orange-800 border-orange-200' };
  if (fraud === 'confirmed') return { text: c.review_status === 'confirmed_scam' ? 'confirmed, reviewed' : 'confirmed scam', tone: 'bg-red-50 text-red-700 border-red-200' };
  if (fraud === 'legitimate') return { text: c.review_status === 'not_scam' ? 'legitimate, reviewed' : 'legitimate', tone: 'bg-green-50 text-green-700 border-green-200' };
  if (fraud === 'needs_review') return { text: 'needs review', tone: 'bg-yellow-50 text-yellow-800 border-yellow-200' };
  return { text: 'unknown', tone: 'bg-slate-50 text-slate-500 border-slate-200' };
}

export const REVIEW_LABEL: Record<string, string> = {
  confirmed_scam: 'confirmed scam', not_scam: 'not a scam', needs_more_info: 'needs more information',
};

const DELIVERY_LABELS: Record<string, string> = {
  pending: 'Generated', submitted: 'Submitted', accepted: 'Provider accepted', queued: 'Queued',
  sending: 'Sending', sent: 'Sent', delivered: 'Delivered', undelivered: 'Undelivered', failed: 'Send failed',
  canceled: 'Canceled', unknown: 'Delivery unknown', returned: 'Returned to API', spoken: 'Playback unconfirmed',
  played: 'Playback confirmed', interrupted: 'Playback interrupted',
};

/** Provider acceptance and confirmed playback do not establish a read receipt. */
export function deliveryNote(delivery?: string, channel?: string) {
  if (!delivery) return null;
  const failed = ['failed', 'undelivered', 'canceled'].includes(delivery);
  const uncertain = ['unknown', 'spoken', 'interrupted'].includes(delivery) || (channel === 'call' && delivery === 'returned');
  let text = DELIVERY_LABELS[delivery] || 'Delivery unknown';
  if (channel === 'call' && (delivery === 'unknown' || delivery === 'returned')) text = 'Playback unconfirmed';
  if (channel === 'telegram' && delivery === 'accepted') text = 'Telegram accepted';
  if (channel === 'telegram' && delivery === 'sent') text = 'Sent to Telegram';
  return { text, tone: failed ? 'bg-red-50 text-red-700 border-red-200'
    : uncertain ? 'bg-yellow-50 text-yellow-800 border-yellow-200'
    : delivery === 'delivered' || delivery === 'played' ? 'bg-green-50 text-green-700 border-green-200'
    : 'bg-slate-50 text-slate-600 border-slate-200' };
}
