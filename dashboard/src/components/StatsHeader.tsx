import { channelLabels } from '../lib/channels';
import { Reply, Fingerprint, FileCheck2, FolderSearch, MessageSquare, MessagesSquare, PhoneCall } from 'lucide-react';
import type { Snapshot } from '../lib/types';
import { Panel } from './Layout';

const counts = [
  ['suspected_scams', 'Suspected scams', 'text-amber-800'], ['confirmed_scams', 'Confirmed scams', 'text-red-700'],
  ['not_scam', 'Legitimate', 'text-blue-800'], ['unknown', 'Unknown', ''],
  ['needs_review', 'Needs review', 'text-amber-800'], ['victim_reports', 'Victim assistance', ''],
  ['active_conversations', 'Active conversations', ''], ['closed_conversations', 'Closed conversations', ''],
] as const;

/** All-case metrics come from the server. A loaded page may contain only part of the caseload. */
export const StatsHeader = ({ snapshot }: { snapshot: Snapshot | null }) => {
  if (!snapshot) return <div className="surface p-5 text-sm text-slate-600" role="status">Totals not loaded.</div>;
  const t = snapshot.totals;
  const channelTotals = [
    ['Investigations', t.cases ?? snapshot.total_cases, FolderSearch],
    ['Current calls', t.active_calls, PhoneCall], ['Incoming Twilio SMS', t.incoming_sms, MessageSquare],
    [channelLabels.telegram, t.telegram_conversations, MessagesSquare], ['Available reports', t.available_reports, FileCheck2],
  ] as const;
  return (
    <section aria-label="Investigation totals" className="grid grid-cols-2 md:grid-cols-5 gap-3">
      {channelTotals.map(([label, value, Icon], i) =>
        <div key={label} className={'surface px-4 py-3.5 grid grid-cols-[1fr_auto] items-center gap-1 ' +
          (i === 0 ? 'col-span-2 md:col-span-1' : '')}>
          <span className="text-[13px] leading-snug font-medium text-slate-600 col-span-2">{label}</span>
          <strong className="text-[28px] leading-tight tracking-tight">{value ?? 'n/a'}</strong>
          <Icon size={19} className="text-blue-700" aria-hidden="true" />
        </div>)}
    </section>
  );
};

export const Assessments = ({ snapshot }: { snapshot: Snapshot }) => (
  <Panel title="Case assessments">
    <div className="grid grid-cols-2 gap-x-4 gap-y-3">
      {counts.map(([key, label, tone]) => (
        <div key={key} className="flex items-center gap-2" title={snapshot.definitions[key]}>
          <strong className={'text-lg min-w-5 ' + tone}>{snapshot.totals[key] ?? 'n/a'}</strong>
          <span className="text-[13px] leading-snug text-slate-700">{label}</span>
        </div>
      ))}
    </div>
    <p className="text-xs text-slate-600 leading-relaxed border-t mt-4 pt-3">
      Assistance is counted separately. Unknown cases with messages also need review. Active and closed totals include all categories.
    </p>
  </Panel>
);

export const Engagement = ({ snapshot }: { snapshot: Snapshot }) => {
  const t = snapshot.totals;
  const definitions = snapshot.definitions;
  const metrics = [
    ['sender_replies', 'Sender replies to the assistant', 'reply_minutes',
      `${t.reply_minutes} min of reply time, excluding waits over ${Math.round(snapshot.reply_gap_limit_s / 60)} min`],
    ['identifiers_from_sender', 'Sender identifiers', 'model_only_suggestions',
      `${t.model_only_suggestions} model-only suggestions excluded from evidence`],
    ['active_engagements', 'Active engagements', 'undelivered_replies',
      `${t.undelivered_replies} failed or unconfirmed replies`],
  ] as const;
  return (
    <section aria-label="Engagement" className="grid gap-4 md:grid-cols-3">
      {metrics.map(([key, label, subKey, detail], i) => {
        const Icon = [Reply, Fingerprint, MessagesSquare][i];
        const tone = ['bg-purple-50 text-purple-600', 'bg-mint-50 text-green-700', 'bg-red-50 text-red-600'][i];
        return (
        <div key={key} className="surface p-4 flex items-center gap-4" title={[definitions[key], definitions[subKey]].join(' ')}>
          <div className={'shrink-0 rounded-xl p-3 ' + tone}><Icon aria-hidden="true" /></div>
          <div>
            <strong className="text-2xl block">{t[key]}</strong>
            <span className="text-[13px] font-semibold">{label}</span>
          <p className="text-xs leading-relaxed text-slate-600 mt-1">{detail}</p></div>
        </div>
        );
      })}
    </section>
  );
};

export const Definitions = ({ snapshot }: { snapshot: Snapshot }) => {
  const rows = Object.entries(snapshot.definitions);
  if (!rows.length) return null;
  return (
    <details className="surface p-4 text-sm">
      <summary className="font-semibold text-blue-800">How metrics are counted</summary>
      <dl className="mt-3 divide-y divide-slate-200">
        {rows.map(([key, text]) => <div key={key} className="py-2 grid sm:grid-cols-[14rem_1fr] gap-2">
          <dt className="font-medium first-letter:uppercase">{key.replace(/_/g, ' ')}</dt>
          <dd className="text-slate-600">{text}</dd>
        </div>)}
      </dl>
    </details>
  );
};
