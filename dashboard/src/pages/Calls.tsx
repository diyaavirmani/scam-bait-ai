import { useEffect, useMemo, useState } from 'react';
import { PhoneCall } from 'lucide-react';
import { sortedRows, useCaseDetail, type Store } from '../lib/store';
import type { CaseData } from '../lib/types';
import { ReportPanel } from '../components/ReportPanel';
import { Reference } from '../components/Communication';
import { LiveFeed } from '../components/LiveFeed';
import { formatDateTime } from '../lib/utils';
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
  const stats = c.communication_stats;
  const label = stats?.practice ? 'Fictional practice' : c.synthetic ? 'Simulated call' : 'Twilio Voice';
  const method = stats?.voice_transport === 'gather' ? 'Speech turns' :
    stats?.voice_transport === 'stream' ? 'Media Streams' : '';
  return { status, duration, caller, label, method };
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
        <Panel><Empty text={store.loaded ? "No calls loaded" : "Loading calls..."} hint="Call transcripts appear here when a voice investigation starts." /><LoadMore store={store} /></Panel>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
          <div className="min-w-0 flex flex-col gap-4">
            {cd && info && (
              <div className="rounded-xl p-5 text-white bg-[var(--ink)]">
                <div className="w-11 h-11 bg-white/10 text-blue-200 rounded-lg float-right ml-2 flex items-center justify-center">
                  <PhoneCall size={20} />
                </div>
                <p className="text-sm text-gray-300">{info.label}{info.method && ' · ' + info.method}</p>
                <h2 className="text-2xl font-bold mb-2">{info.caller || 'Caller'}</h2>
                <div className="flex flex-wrap items-center gap-3 border-t border-white/20 pt-3 text-sm font-semibold">
                  <span className={info.status === 'Failed' ? 'text-red-300' : info.status === 'Live' ? 'text-blue-200' : ''}>{info.status}</span>
                  {info.duration != null && <span>{info.duration} s</span>}
                </div>
                <p className="mt-2 text-sm text-gray-300">Interaction {cd.case.interaction_type || 'unknown'}
                  {cd.case.interaction_type === 'mixed' && cd.case.current_interaction && ', currently ' + cd.case.current_interaction}
                </p>
                {cd.case.completion_reason && <p className="text-sm text-gray-300">Completion reason · {cd.case.completion_reason.replace(/_/g, ' ')}</p>}
              </div>
            )}
            <Panel title="Calls">
              <div className="space-y-2 scroll-list max-h-48 lg:max-h-[55vh]">
                {calls.map(c => (
                  <button key={c.id} onClick={() => setSel(c.id)} aria-current={row.id === c.id || undefined} className="case-option flex flex-wrap items-center gap-2">
                    <Reference item={c} />
                    <span className="text-xs text-slate-600">{c.synthetic ? 'Simulation' : 'Voice'} · {c.status} · {formatDateTime(c.updated_at)}</span>
                    <VerdictBadge c={c} />
                  </button>
                ))}
              </div>
              <LoadMore store={store} />
            </Panel>
          </div>
          <div className="min-w-0 flex flex-col gap-4">
            {!cd ? <DetailStatus state={state} retry={() => store.loadDetail(row.id, true)} /> : <>
              <ModeNote c={cd.case} />
              <Panel title={cd.case.status === 'closed' ? 'Transcript' : 'Live Transcript'}
                right={<a className="source-link text-[13px]" href={'/cases?case=' + encodeURIComponent(cd.case.id)}>Open case</a>}>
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
