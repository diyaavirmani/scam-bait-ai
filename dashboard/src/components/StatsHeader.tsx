import { Reply, Fingerprint, MessagesSquare } from 'lucide-react';
import type { Snapshot } from '../lib/types';

const Tile = ({ icon: Icon, value, label, sub, tone, title }: any) => (
  <div title={title} className="flex-1 bg-white rounded-xl p-6 flex items-center gap-6 shadow-sm border border-slate-200">
    <div className={`p-4 rounded-xl ${tone}`}><Icon size={28} /></div>
    <div className="min-w-0">
      <h2 className="text-3xl font-bold text-slate-900">{value}</h2>
      <p className="text-sm font-medium text-slate-500">{label}</p>
      {sub && <p className="text-xs text-slate-400 mt-1">{sub}</p>}
    </div>
  </div>
);

/** Totals over every case in the database (server side), each with its definition on hover. */
export const StatsHeader = ({ snapshot }: { snapshot: Snapshot | null }) => {
  if (!snapshot) {
    return (
      <div className="mb-6 p-6 bg-white rounded-xl border border-slate-200 text-sm text-slate-400">Totals not loaded.</div>
    );
  }
  const t = snapshot.totals;
  const def = snapshot.definitions;
  const gapMin = Math.round(snapshot.reply_gap_limit_s / 60);
  const channelTotals = [
    ['Investigations', t.cases ?? snapshot.total_cases], ['Current calls', t.active_calls],
    ['Incoming SMS', t.incoming_sms], ['Telegram chats', t.telegram_conversations],
    ['Available reports', t.available_reports],
  ] as const;
  const counts = [
    ['suspected_scams', 'Suspected scams'], ['confirmed_scams', 'Confirmed scams'],
    ['not_scam', 'Legitimate'], ['unknown', 'Unknown'], ['needs_review', 'Needs review'], ['victim_reports', 'Victim assistance'],
    ['active_conversations', 'Active conversations'], ['closed_conversations', 'Closed conversations'],
  ] as const;
  return (
    <div className="space-y-4 mb-6">
      <div className="bg-white rounded-xl p-5 border border-slate-200 shadow-sm">
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
          {channelTotals.map(([label, value]) => (
            <div key={label}>
              <p className="text-2xl font-bold text-slate-900">{value ?? 'n/a'}</p>
              <p className="text-sm font-medium text-slate-600">{label}</p>
            </div>
          ))}
        </div>
        {t.channel_counts && <p className="text-xs text-slate-600 mt-3">
          Investigations by channel · Twilio Voice {t.channel_counts.call ?? 0} · Twilio SMS {t.channel_counts.sms ?? 0}
          {' · '}Telegram {t.channel_counts.telegram ?? 0} · HTTP API {t.channel_counts.api ?? 0}
        </p>}
        <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3 mt-4 pt-4 border-t border-slate-100">
          {counts.map(([key, label]) => (
            <div key={key} title={def[key]}>
              <p className="text-2xl font-bold text-slate-900">{t[key] ?? 'n/a'}</p>
              <p className="text-sm font-medium text-slate-600">{label}</p>
            </div>
          ))}
        </div>
        <p className="text-xs text-slate-500 mt-3">
          Assistance is counted separately. Needs review includes unknown assessments with messages.
          Active and closed are lifecycle counts across categories.
        </p>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Tile icon={Reply} value={t.sender_replies} label="Sender replies to the assistant" tone="bg-purple-50 text-purple-500"
          sub={`${t.reply_minutes} min of reply time, excluding waits over ${gapMin} min`} title={def.sender_replies + ' ' + def.reply_minutes} />
        <Tile icon={Fingerprint} value={t.identifiers_from_sender} label="Sender identifiers" tone="bg-mint-50 text-mint-600"
          sub={`${t.model_only_suggestions} model-only suggestions, excluded from evidence`} title={def.identifiers_from_sender + ' ' + def.model_only_suggestions} />
        <Tile icon={MessagesSquare} value={t.active_engagements} label="Active engagements" tone="bg-pastelRed-50 text-pastelRed-500"
          sub={`${t.undelivered_replies} failed or unconfirmed replies`} title={def.active_engagements + ' ' + def.undelivered_replies} />
      </div>
    </div>
  );
};
