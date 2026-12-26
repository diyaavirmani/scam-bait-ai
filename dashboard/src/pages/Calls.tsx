import { useEffect, useMemo, useState } from 'react';
import { PhoneCall } from 'lucide-react';
import { sortedRows, useCaseDetail, type Store } from '../lib/store';
import type { CaseData } from '../lib/types';
import { ReportPanel } from '../components/ReportPanel';
import { Reference } from '../components/Communication';
import { LiveFeed } from '../components/LiveFeed';
import { formatTime } from '../lib/utils';
import { Empty, PageHeader, Panel } from '../components/Layout';
import { IntelCard } from '../components/IntelCard';
import { DetailStatus, DetectionPanel, LoadMore, ModeNote, VerdictBadge } from './LiveChats';

function callInfo(cd: CaseData) {
  const events = cd.events.filter(e => e.type === 'call.status').sort((a, b) => (b.id ?? 0) - (a.id ?? 0));
  const c = cd.case;
  const failed = c.transport_status === 'failed' || events.some(e => e.data.transport === 'failed');
  const ended = c.status === 'closed' || c.transport_status === 'ended' || events.some(e => e.data.transport === 'ended');
  const transport = events.find(e => e.data.transport)?.data.transport || c.transport_status;
  const duration = c.communication_stats?.duration_seconds ??
    events.find(e => typeof e.data.duration_seconds === 'number')?.data.duration_seconds;
  const caller = events.find(e => /^\*{3}\d{4}$/.test(e.data.from_masked))?.data.from_masked;
  const status = failed ? 'Failed' : ended ? 'Ended' : transport === 'live' ? 'Live'
    : transport === 'disconnecting' ? 'Disconnecting' : transport === 'connecting' ? 'Connecting'
    : transport === 'created' ? 'Incoming' : 'Unknown';
  return { status, duration, caller };
}

export const Calls = ({ store }: { store: Store }) => {
  const calls = useMemo(() => sortedRows(store, (c) => c.channel === 'call'), [store.rows]);
  const [sel, setSel] = useState<string | null>(null);
  const row = calls.find(c => c.id === sel) || calls[0];
  useEffect(() => { setSel(row?.id ?? null); }, [row?.id]);
  const { cd, state } = useCaseDetail(store, row?.id);
  const info = cd && callInfo(cd);
  return (
    <div>
      <PageHeader title="Calls" subtitle="Twilio Voice investigations, final transcripts and playback outcomes." connected={store.connected} />
      {calls.length === 0 ? (
        <Panel><Empty text="No calls loaded" /><LoadMore store={store} /></Panel>
      ) : (
        <div className="flex flex-col lg:flex-row gap-6">
          <div className="flex-1 min-w-0 flex flex-col gap-6">
            {cd && info && (
              <div className="bg-gradient-to-br from-charcoal to-black rounded-[32px] p-6 text-white shadow-lg flex flex-col items-center justify-center min-h-[300px] text-center">
                <div className="w-16 h-16 bg-white/10 rounded-full mb-4 flex items-center justify-center border border-white/10 relative">
                  <PhoneCall size={28} />
                  {info.status === 'Live' && <div className="absolute inset-0 rounded-full border border-mint-500 motion-safe:animate-ping opacity-20" />}
                </div>
                <p className="text-sm text-gray-300">{cd.case.synthetic ? 'Simulated call' : 'Twilio Voice'}</p>
                <h2 className="text-2xl font-bold mb-2">{info.caller || 'Caller'}</h2>
                <div className="flex flex-wrap justify-center gap-3">
                  <span>{info.status}</span>
                  {info.duration != null && <span>{info.duration} s</span>}
                </div>
                <p className="mt-2 text-sm text-gray-300">Interaction {cd.case.interaction_type || 'unknown'}
                  {cd.case.interaction_type === 'mixed' && cd.case.current_interaction && ', currently ' + cd.case.current_interaction}
                </p>
                {cd.case.completion_reason && <p className="text-sm text-gray-300">Completion reason · {cd.case.completion_reason.replace(/_/g, ' ')}</p>}
              </div>
            )}
            <Panel title="Calls">
              <div className="space-y-2">
                {calls.map(c => (
                  <button key={c.id} onClick={() => setSel(c.id)} className={`w-full text-left p-3 rounded-lg border text-sm flex flex-wrap items-center gap-2 ${row.id === c.id ? 'bg-blue-50 border-blue-200' : 'bg-slate-50 border-slate-100'}`}>
                    <Reference item={c} />
                    <span className="text-xs text-slate-600">{c.synthetic ? 'Simulation' : 'Voice'} · {c.status} · {formatTime(c.updated_at)}</span>
                    <VerdictBadge c={c} />
                  </button>
                ))}
              </div>
              <LoadMore store={store} />
            </Panel>
          </div>
          <div className="w-full lg:w-[460px] min-w-0 flex flex-col gap-6">
            {!cd ? <DetailStatus state={state} retry={() => store.loadDetail(row.id, true)} /> : <>
              <ModeNote c={cd.case} />
              <Panel title={cd.case.status === 'closed' ? 'Transcript' : 'Live Transcript'}>
                <div className="max-h-[460px] overflow-y-auto">
                  <LiveFeed messages={cd.messages.map(m => ({ ...m, channel: 'call', fraud_assessment: cd.case.fraud_assessment,
                    victim_report: cd.case.victim_report, verdict: cd.case.verdict }))} limit={cd.messages.length}
                    empty={cd.case.status === 'closed' ? 'No final transcript available' : 'Waiting for a final transcript'} />
                </div>
                {cd.case.status !== 'closed' && ['caller', 'persona'].map(s => cd.partial[s] &&
                  <p key={s} className="text-sm italic text-slate-500 break-words">{s === 'caller' ? 'Caller' : 'Assistant'} (partial) · {cd.partial[s]}</p>)}
              </Panel>
              <DetectionPanel cd={cd} health={store.health} />
              <Panel title="Extracted Intel"><IntelCard items={cd.intel} /></Panel>
              <ReportPanel key={cd.case.id} cd={cd} title="End-of-Call Report" checking={state === 'loading'} store={store} />
            </>}
          </div>
        </div>
      )}
    </div>
  );
};
