import { ShieldCheck, Reply, Fingerprint, MessagesSquare } from 'lucide-react';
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
  return (
    <div className="flex flex-col md:flex-row gap-4 mb-6">
      <Tile icon={ShieldCheck} value={t.confirmed_scams} label="Confirmed scams" tone="bg-blue-50 text-blue-600"
        sub={`${t.needs_review} need review, ${t.not_scam} not scams`} title={def.confirmed_scams + ' ' + def.needs_review} />
      <Tile icon={Reply} value={t.sender_replies} label="Scammer replies to the persona" tone="bg-purple-50 text-purple-500"
        sub={`${t.reply_minutes} min of reply time; waits over ${gapMin} min not counted`} title={def.sender_replies + ' ' + def.reply_minutes} />
      <Tile icon={Fingerprint} value={t.identifiers_from_sender} label="Identifiers the scammers wrote" tone="bg-mint-50 text-mint-600"
        sub={`${t.model_only_suggestions} model-only suggestions, not evidence`} title={def.identifiers_from_sender + ' ' + def.model_only_suggestions} />
      <Tile icon={MessagesSquare} value={t.active_engagements} label="Active engagements" tone="bg-pastelRed-50 text-pastelRed-500"
        sub={`${t.victim_reports} victim reports, ${t.undelivered_replies} replies not delivered`} title={def.active_engagements + ' ' + def.undelivered_replies} />
    </div>
  );
};
