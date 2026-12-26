import { Related } from '../components/Related';
import { Participant } from '../components/Participant';
import { useEffect, useMemo } from 'react';
import { ChannelBadge, ChannelFilter, CommunicationStats, Completion, Reference } from '../components/Communication';
import { sortedRows, useCaseDetail, type Store } from '../lib/store';
import { formatDateTime, isLead, reportState, rollingSummary, ncrpCategory } from '../lib/utils';
import { Empty, Notice, PageHeader, Panel } from '../components/Layout';
import { EvidencePanel } from '../components/EvidencePanel';
import { ReviewTranscript } from '../components/ReviewTranscript';
import { ExportPanel } from '../components/ExportPanel';
import { ReportPanel } from '../components/ReportPanel';
import { ReviewPanel } from '../components/ReviewPanel';
import { DetailStatus, LoadMore, ModeNote, VerdictBadge } from './LiveChats';

const sections = [
  ['case-transcript', 'Transcript'], ['case-evidence', 'Evidence'], ['case-review', 'Review'],
  ['case-report', 'Report'], ['case-export', 'Export'],
];

interface CaseProps {
  store: Store;
  channel: string;
  filter: (channel: string) => void;
  selected: string | null;
  message: string | null;
  select: (id: string, message?: number, replace?: boolean) => void;
}

export const Cases = ({ store, channel, filter, selected, message, select }: CaseProps) => {
  const list = useMemo(() => sortedRows(store, c => !channel || c.channel === channel), [store.rows, channel]);
  // Pin a default selection in the current history entry before live updates reorder the rows.
  const invalid = selected === null ? message !== null : !/^c_[0-9a-f]{12}$/.test(selected);
  const id = invalid ? null : selected ?? list[0]?.id;
  useEffect(() => {
    if (selected === null && id) select(id, undefined, true);
  }, [id, selected, select]);
  const { cd, state } = useCaseDetail(store, id);
  const summary = cd && state !== 'loading' && rollingSummary(cd);
  const lead = cd && isLead(cd.case);
  const network = lead ? store.networks.find(n => n.case_ids.includes(cd.case.id)) : undefined;
  const suspect = cd && isLead(cd.case, 'confirmed');
  const networkLabel = !lead ? 'Excluded' : network
    ? network.network_id + ' (' + network.case_ids.length + ' cases)' + (network.provisional !== false ? ', provisional' : '')
    : store.networkStatus === 'ready' ? 'None' : store.networkStatus === 'error' ? 'Unavailable' : 'Checking...';
  const report = cd && reportState(cd);
  return (
    <div>
      <PageHeader title="Cases and Export" subtitle="Case files, reports and evidence packages (CSV and PDF with SHA-256) for 1930 / NCRP." connected={store.connected} />
      <ChannelFilter value={channel} onChange={next => { if (next !== channel) filter(next); }} calls />
      {list.length === 0 && selected === null && !invalid ? (
        <Panel>
          <Empty text={!store.loaded ? 'Loading cases...' : channel ? 'No matching cases loaded' : 'No cases yet'} />
          <LoadMore store={store} />
        </Panel>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[minmax(18rem,31%)_minmax(0,1fr)]">
          <Panel title="Cases" className="lg:sticky lg:top-4 self-start min-w-0">
            <div className="space-y-2 max-h-48 lg:max-h-[65vh] scroll-list">
              {list.map((c) => (
                <button key={c.id} onClick={() => select(c.id)} aria-current={id === c.id || undefined} className="case-option">
                  <div className="flex flex-wrap justify-between items-center gap-2"><span className="font-mono text-xs">{c.id}</span><VerdictBadge c={c} /></div>
                  <div className="text-xs text-slate-600 mt-2 leading-relaxed"><ChannelBadge channel={c.channel} /> {c.status}, {c.turns ?? 0} sender {(c.turns ?? 0) === 1 ? 'message' : 'messages'}
                    <span className="block mt-1">{formatDateTime(c.updated_at)}</span></div>
                </button>
              ))}
            </div>
            <LoadMore store={store} />
          </Panel>
          {invalid && <div><Notice tone="error">Invalid case reference. Select a case from the list.</Notice></div>}
          {id && !cd && <div><DetailStatus state={state} retry={() => store.loadDetail(id, true)} /></div>}
          {cd && (
            <div key={cd.case.id} className="min-w-0 space-y-4">
              <Panel title={'Case ' + cd.case.id} right={<VerdictBadge c={cd.case} />}>
                <nav aria-label="Jump to case section" className="flex flex-wrap gap-x-4 gap-y-1 mb-3 border-y py-2 text-[13px]">
                  {sections.map(([target, label]) => <button key={target} className="source-link" onClick={() => {
                    const heading = document.getElementById(target)?.querySelector('h2');
                    heading?.focus({ preventScroll: true });
                    heading?.scrollIntoView({ block: 'start' });
                  }}>{label}</button>)}
                </nav>
                <ModeNote c={cd.case} />
                <Participant data={cd} jump={mid => select(cd.case.id, mid)} />
                <CommunicationStats item={cd.case} />
                <div className="mt-4 grid grid-cols-2 gap-x-3 gap-y-3 text-sm leading-relaxed">
                  <div><p className="text-xs text-slate-600">Channel</p><ChannelBadge channel={cd.case.channel} /> <Reference item={cd.case} /></div>
                  <div><p className="text-xs text-slate-600">Status</p><p>{cd.case.status}</p></div>
                  <div><p className="text-xs text-slate-600">Scam type</p><p>{cd.case.scam_type}</p></div>
                  <div><p className="text-xs text-slate-600">NCRP category (suggested)</p><p>{suspect ? ncrpCategory(cd.case.scam_type) : 'Not a confirmed scam'}</p></div>
                  <div><p className="text-xs text-slate-600">Network lead</p><p className="font-mono text-[13px]">{networkLabel}{network && store.networkStatus !== 'ready' && ' (may be outdated)'}</p></div>
                  <div><p className="text-xs text-slate-600">Messages</p><p>{cd.messages.length}</p></div>
                </div>
                <Completion cd={cd} store={store} />
                {summary && (
                  <p className="text-sm text-slate-600 mt-4"><b>Rolling summary (model-written)</b> {summary}</p>
                )}
              </Panel>
              <Related rows={cd.related || []} jump={mid => select(cd.case.id, mid)} />
              <ReviewTranscript cd={cd} message={message} loading={state === 'loading'} />
              <EvidencePanel cd={cd} store={store} open={mid => {
                if (String(mid) !== message) select(cd.case.id, mid);
                else {
                  const linked = document.querySelector<HTMLElement>('[data-message-id][aria-current="true"]');
                  linked?.focus({ preventScroll: true });
                  linked?.scrollIntoView({ block: 'center' });
                }
              }} />
              <ReviewPanel cd={cd} store={store} />
              <ReportPanel cd={cd} checking={state === 'loading'} store={store} />
              {report && <ExportPanel cd={cd} report={report} checking={state === 'loading'}
                refresh={() => store.loadDetail(cd.case.id, true)} />}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
