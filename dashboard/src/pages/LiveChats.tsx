import { Participant } from '../components/Participant';
import { useEffect, useMemo, useState } from 'react';
import { sortedRows, useCaseDetail, type DetailState, type Store } from '../lib/store';
import type { Case, CaseData, Health } from '../lib/types';
import { assessment, caseLabel, reportState, rollingSummary, deciderLabel, detections, formatTime, pct, personaMeta, seconds } from '../lib/utils';
import { Empty, Notice, PageHeader, Panel } from '../components/Layout';
import { ChannelBadge, ChannelFilter, CommunicationStats, Completion, Reference } from '../components/Communication';
import { LiveFeed } from '../components/LiveFeed';
import { ReportPanel } from '../components/ReportPanel';
import { IntelCard } from '../components/IntelCard';

export const VerdictBadge = ({ c }: { c: Case }) => {
  const { text, tone } = caseLabel(c);
  return <span className={`text-[10px] uppercase font-bold px-2 py-0.5 rounded border ${tone}`}>{text}</span>;
};

/** Shown in place of a case that is loading or that failed to load (never an empty pane that looks like no data). */
export const DetailStatus = ({ state, retry }: { state?: DetailState; retry: () => void }) => (
  state === 'error' ? (
    <Notice tone="error">This case could not be loaded. <button onClick={retry} className="underline font-semibold">Retry</button></Notice>
  ) : <Notice tone="info">Loading the case...</Notice>
);

export const ModeNote = ({ c }: { c: Case }) => {
  if (c.victim_report) {
    const kind = c.assistance_kind === 'help' ? 'Help requested without a reported loss.'
      : c.assistance_kind === 'possible_loss' ? 'Possible loss, awaiting clarification.' : 'Reported loss, not independently verified.';
    return <Notice tone="info">{kind} The sender is excluded from suspect reports and networks.</Notice>;
  }
  const fraud = assessment(c);
  if (fraud === 'legitimate') return <Notice tone="info">Judged legitimate. This case is left out of networks and suspect reports.</Notice>;
  if (fraud === 'suspected') return <Notice tone="warn">Provisional lead. Fraud has not been confirmed.</Notice>;
  if (fraud !== 'confirmed' && (c.turns ?? 0) > 0) return <Notice tone="warn">No decision yet. Review this conversation on the Cases page.</Notice>;
  return null;
};

export const LoadMore = ({ store }: { store: Store }) => {
  const shown = Object.keys(store.rows).length;
  const total = store.snapshot?.total_cases ?? shown;
  if (shown >= total) return null;
  return (
    <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
      <span>{shown} of {total} cases loaded</span>
      <button disabled={store.loadingMore} onClick={store.loadMore} className="px-3 py-1 rounded border border-slate-200 bg-white hover:bg-slate-50 font-semibold">
        {store.loadingMore ? 'Loading...' : 'Load more'}
      </button>
    </div>
  );
};

export const DetectionPanel = ({ cd, health }: { cd: CaseData; health: Health | null }) => {
  const rows = detections(cd).sort((a, b) => (a.id ?? 0) - (b.id ?? 0));
  const provider = health?.providers?.openai;
  const decisionsDown = provider?.decisions_state === 'unavailable'
    || (!provider?.decisions_state && provider?.state === 'unavailable' && !health?.checks.decisions?.available);
  return (
    <Panel title="Detection (model opinions)" right={decisionsDown ? <span className="text-xs font-semibold px-2 py-1 rounded bg-yellow-50 text-yellow-700 border border-yellow-200">Decisions unavailable</span> : undefined}>
      <Participant data={cd} />
      {rows.length === 0 ? <Empty text="No verdict yet" /> : (
        <div className="space-y-2 max-h-64 overflow-y-auto">
          {rows.slice(-8).map((e, i) => (
            <div key={(e.id ?? i) + ''} className="grid grid-cols-6 gap-2 items-center break-words text-xs p-2 rounded-lg bg-slate-50 border border-slate-100">
              <span className="col-span-2 text-xs font-bold uppercase text-slate-500">{e.data.recheck ? 'recheck' : e.data.stage}</span>
              <span className="col-span-3">Cerebras <b>{pct(e.data.p_cerebras)}</b></span>
              <span className="col-span-3">Decisions {e.data.reason_code === 'low_risk_primary'
                ? 'Not requested' : e.data.decisions_available === false
                ? <span className="text-slate-600">Unavailable at detection</span> : <b>{pct(e.data.p_decisions)}</b>}</span>
              <span className={`col-span-2 font-bold ${e.data.verdict === 'scam' ? 'text-red-600' : e.data.verdict === 'not_scam' ? 'text-green-600' : 'text-slate-500'}`}>{e.data.verdict}</span>
              <span className="col-span-2 text-[11px] text-slate-500">{deciderLabel(e.data.decided_by)}</span>
              {e.data.reason_code && <span className="col-span-full text-slate-600">
                {e.data.reason_code.replaceAll('_', ' ')}
                {e.data.models && Object.values(e.data.models).length > 0 && ' · ' + Object.values(e.data.models).join(', ')}
              </span>}
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
};

export const SpeedPanel = ({ store }: { store: Store }) => {
  const steps = Object.values(store.speed);
  const limits = Object.values(store.ratelimit);
  return (
    <Panel title="Cerebras Speed Meter">
      {steps.length === 0 ? <Empty text="No model calls yet" /> : (
        <div className="space-y-2">
          {steps.map((s: any) => (
            <div key={s.step} className="flex flex-wrap justify-between text-sm p-2 rounded-lg bg-slate-50 border border-slate-100">
              <span className="font-semibold text-slate-700">{s.step}</span>
              <span className="text-slate-500">{s.provider === 'openai' ? 'OpenAI' : 'Cerebras'} {s.model}</span>
              <span className="font-mono">{seconds(s.ms)}{typeof s.tokens_per_s === 'number' ? ', ' + Math.round(s.tokens_per_s) + ' tok/s' : ''}</span>
            </div>
          ))}
        </div>
      )}
      {limits.length > 0 && (
        <div className="mt-4 space-y-2">
          {limits.map((l: any) => (
            <div key={l.model}>
              <div className="flex justify-between text-xs text-slate-500 mb-1"><span>{l.model}</span><span>{l.rpm_used} of {l.rpm_limit} per min{l.waiting ? ', ' + l.waiting + ' waiting' : ''}</span></div>
              <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
                <div className={`h-full rounded-full ${l.waiting ? 'bg-yellow-400' : 'bg-mint-500'}`} style={{ width: Math.min(100, (100 * l.rpm_used) / Math.max(1, l.rpm_limit)) + '%' }} />
              </div>
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
};

export const LiveChats = ({ store }: { store: Store }) => {
  const [channel, setChannel] = useState('');
  const chats = useMemo(() => sortedRows(store, c => c.channel !== 'call' && (!channel || c.channel === channel)),
    [store.rows, channel]);
  const [sel, setSel] = useState<string | null>(null);
  const row = chats.find(c => c.id === sel) || chats[0];
  // A new inbound message can reorder the list while an operator is reading another chat.
  useEffect(() => { setSel(row?.id ?? null); }, [row?.id]);
  const { cd, state } = useCaseDetail(store, row?.id);
  const meta = cd ? personaMeta(cd) : {};
  const scammerTurns = cd ? cd.messages.filter((m) => m.role === 'scammer').length : row?.turns ?? 0;
  const maxTurns = store.snapshot?.max_turns ?? 20;
  return (
    <div>
      <PageHeader title="Live Chats" subtitle="Twilio SMS, Telegram and HTTP API conversations with detection, evidence and delivery outcomes." connected={store.connected} />
      <ChannelFilter value={channel} onChange={setChannel} />
      {chats.length === 0 ? (
        <Panel>
          <Empty text={store.loaded ? 'No matching chats loaded' : 'Loading chats...'} />
          <LoadMore store={store} />
        </Panel>
      ) : (
        <div className="grid grid-cols-12 gap-6">
          <Panel title="Chats" className="col-span-12 lg:col-span-3">
            <div className="space-y-2 max-h-[640px] overflow-y-auto">
              {chats.map((c) => (
                <button key={c.id} onClick={() => setSel(c.id)} className={`w-full text-left p-3 rounded-lg border text-sm ${row?.id === c.id ? 'bg-blue-50 border-blue-200' : 'bg-slate-50 border-slate-100 hover:bg-slate-100'}`}>
                  <div className="flex flex-wrap items-center gap-2"><ChannelBadge channel={c.channel} /><Reference item={c} /></div>
                  {c.last_message && <p className="truncate my-2">{c.last_message}</p>}
                  <div className="flex flex-wrap items-center gap-2 mt-1 text-xs text-slate-600">
                    <VerdictBadge c={c} />{c.status} · {formatTime(c.last_message_at || c.updated_at)}
                  </div>
                </button>
              ))}
            </div>
            <LoadMore store={store} />
          </Panel>
          {row && !cd && <div className="col-span-12 lg:col-span-9"><DetailStatus state={state} retry={() => store.loadDetail(row.id, true)} /></div>}
          {row && cd && (
            <>
              <Panel title="Transcript" right={<ChannelBadge channel={cd.case.channel} />} className="col-span-12 lg:col-span-5 self-start">
                <p className="mb-3 text-xs text-slate-600"><Reference item={cd.case} /> · {cd.case.status} · {scammerTurns} of {maxTurns} sender messages</p>
                <ModeNote c={cd.case} />
                <div className="h-[440px]"><LiveFeed messages={cd.messages.map((m) => ({
                  ...m, channel: cd.case.channel, fraud_assessment: cd.case.fraud_assessment,
                  victim_report: cd.case.victim_report, verdict: cd.case.verdict, meta: meta[m.id],
                }))} limit={cd.messages.length} /></div>
                <CommunicationStats item={cd.case} />
                <Completion key={cd.case.id} cd={cd} store={store} />
              </Panel>
              <div className="col-span-12 lg:col-span-4 space-y-6 min-w-0">
                <DetectionPanel cd={cd} health={store.health} />
                <ReportPanel key={cd.case.id} cd={cd} checking={state === 'loading'} store={store} />
                {reportState(cd).status === 'not_generated' && state !== 'loading' && rollingSummary(cd) &&
                  <Panel title="Rolling Summary"><p className="text-sm text-slate-600">{rollingSummary(cd)}</p></Panel>}
                <Panel title="Extracted Intel"><IntelCard items={cd.intel} /></Panel>
                <SpeedPanel store={store} />
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
};
