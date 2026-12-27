import { Related } from '../components/Related';
import { Participant } from '../components/Participant';
import { useEffect, useMemo, useState } from 'react';
import { ChannelBadge, ChannelFilter, CommunicationStats, Completion, Reference } from '../components/Communication';
import { sortedRows, useCaseDetail, type Store } from '../lib/store';
import { assessment, formatDateTime, isLead, reportState, rollingSummary, ncrpCategory, REVIEW_LABEL } from '../lib/utils';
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
  params: URLSearchParams;
  filter: (changes: Record<string, string>) => void;
  search: string;
  setSearch: (text: string) => void;
  selected: string | null;
  message: string | null;
  select: (id: string, message?: number, replace?: boolean) => void;
}

const decisions = {
  suspected: 'Suspected fraud', confirmed: 'Confirmed fraud', legitimate: 'Legitimate',
  assistance: 'Assistance', needs_review: 'Needs review', unknown: 'Unknown',
};

export const Cases = ({ store, params, filter, search, setSearch, selected, message, select }: CaseProps) => {
  const channel = params.get('channel') || '';
  const lifecycle = params.get('status');
  const decision = params.get('assessment');
  const review = params.get('review');
  const [expanded, setExpanded] = useState(false);
  const filterCount = [lifecycle, decision, review].filter(Boolean).length;
  const term = search.trim().toLowerCase();
  const filtered = !!(term || channel || decision || lifecycle || review);
  const list = useMemo(() => sortedRows(store, c =>
    (!channel || c.channel === channel)
    && (!lifecycle || (lifecycle === 'closed') === (c.status === 'closed'))
    && (!decision || (c.victim_report ? 'assistance' : assessment(c)) === decision)
    && (!review || (c.review_status || 'unreviewed') === review)
    && (!term || c.id.includes(term) || c.scam_type?.replace(/_/g, ' ').toLowerCase().includes(term))),
  [store.rows, channel, lifecycle, decision, review, term]);
  // Pin a default selection in the current history entry before live updates reorder the rows.
  const invalid = selected === null ? message !== null : !/^c_[0-9a-f]{12}$/.test(selected);
  const id = invalid ? null : selected ?? list[0]?.id;
  useEffect(() => {
    if (selected === null && id) select(id, undefined, true);
  }, [id, selected, select]);
  const { cd, state } = useCaseDetail(store, id);
  const jump = (mid: number) => {
    if (!cd) return;
    if (message !== String(mid)) return select(cd.case.id, mid);
    // Jump again even when the same URL is already selected.
    const el = document.querySelector<HTMLElement>('#case-transcript [data-message-id][aria-current="true"]');
    el?.focus({ preventScroll: true });
    el?.scrollIntoView({ block: 'center' });
  };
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
      <PageHeader title="Cases and Export" subtitle="Find a case, check its sources and download the latest report or evidence package." connected={store.connected} />
      <ChannelFilter value={channel} onChange={next => { if (next !== channel) filter({ channel: next }); }} calls />
      <div role="search" aria-label="Filter loaded cases" className="mb-4 space-y-2">
        <div className="grid gap-3 text-[13px] font-semibold sm:grid-cols-2 xl:grid-cols-[1.5fr_1fr_1fr_1fr]">
          <label>Find a loaded case
            <input className="data-input mt-1" type="search" placeholder="Case ID or category"
              autoComplete="off" value={search} onChange={e => setSearch(e.target.value)} />
          </label>
          <button className="secondary sm:hidden" aria-expanded={expanded}
            aria-controls="case-filters" onClick={() => setExpanded(!expanded)}>
            {expanded ? 'Hide filters' : 'Status and review filters'}{filterCount > 0 && ' (' + filterCount + ')'}
          </button>
          <div id="case-filters" className={expanded ? 'contents' : 'hidden sm:contents'}>
            <label>Case status
              <select className="data-input mt-1" value={lifecycle || ''} onChange={e => filter({ status: e.target.value })}>
                <option value="">All statuses</option><option value="active">Active</option><option value="closed">Closed</option>
              </select>
            </label>
            <label>Assessment
              <select className="data-input mt-1" value={decision || ''} onChange={e => filter({ assessment: e.target.value })}>
                <option value="">All assessments</option>
                {Object.entries(decisions).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
            <label>Human review
              <select className="data-input mt-1" value={review || ''} onChange={e => filter({ review: e.target.value })}>
                <option value="">All reviews</option><option value="unreviewed">Not reviewed</option>
                {Object.entries(REVIEW_LABEL).map(([key, label]) => <option key={key} value={key}>{label[0].toUpperCase() + label.slice(1)}</option>)}
              </select>
            </label>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-x-3 text-[13px] text-slate-600">
          <span role="status">{store.loaded ? list.length + ' of ' + Object.keys(store.rows).length + ' loaded cases' : 'Loading case list...'}</span>
          {filtered && <button className="source-link" onClick={() => {
            setSearch('');
            filter({ channel: '', status: '', review: '', assessment: '' });
          }}>Clear filters</button>}
        </div>
      </div>
      {list.length === 0 && selected === null && !invalid ? (
        <Panel>
          <Empty text={!store.loaded ? 'Loading cases...' : filtered ? 'No matching cases loaded' : 'No cases yet'} />
          <LoadMore store={store} />
        </Panel>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[minmax(18rem,31%)_minmax(0,1fr)]">
          <Panel title="Cases" className="lg:sticky lg:top-4 self-start min-w-0">
            {selected && filtered && !list.some(c => c.id === selected) && (
              <p className="text-[13px] text-slate-600 mb-3">The open case is outside these results.</p>
            )}
            {list.length === 0 && store.loaded && filtered && <Empty text="No matching cases loaded" />}
            <div className="space-y-2 max-h-56 lg:max-h-[65vh] scroll-list">
              {list.map((c) => (
                <button key={c.id} onClick={() => select(c.id)} aria-current={id === c.id || undefined} className="case-option">
                  <div className="flex flex-wrap justify-between items-center gap-2"><span className="font-mono text-xs">{c.id}</span><VerdictBadge c={c} /></div>
                  <div className="text-xs text-slate-600 mt-2 leading-relaxed"><ChannelBadge channel={c.channel} /> {c.status}, {c.turns ?? 0} sender {(c.turns ?? 0) === 1 ? 'message' : 'messages'}
                    <span className="block mt-1">Review · {REVIEW_LABEL[c.review_status || ''] || 'Not reviewed'}</span>
                    <time dateTime={c.updated_at} className="block">{formatDateTime(c.updated_at)}</time>
                    {!!c.synthetic && <span className="inline-block text-violet-800 bg-violet-50 rounded px-1.5 mt-1">Synthetic</span>}
                  </div>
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
                <Participant data={cd} jump={jump} />
                <CommunicationStats item={cd.case} />
                <div className="mt-4 grid grid-cols-2 gap-x-3 gap-y-3 text-sm leading-relaxed">
                  <div><p className="text-xs text-slate-600">Channel</p><ChannelBadge channel={cd.case.channel} /> <Reference item={cd.case} /></div>
                  <div><p className="text-xs text-slate-600">Status</p><p>{cd.case.status}</p></div>
                  <div><p className="text-xs text-slate-600">Case category</p><p>{cd.case.scam_type?.replace(/_/g, ' ') || 'Unknown'}</p></div>
                  <div><p className="text-xs text-slate-600">NCRP category (suggested)</p><p>{suspect ? ncrpCategory(cd.case.scam_type) : 'Not a confirmed scam'}</p></div>
                  <div><p className="text-xs text-slate-600">Network lead</p><p className="font-mono text-[13px]">{networkLabel}{network && store.networkStatus !== 'ready' && ' (may be outdated)'}</p></div>
                  <div><p className="text-xs text-slate-600">Messages</p><p>{cd.messages.length}</p></div>
                  <div><p className="text-xs text-slate-600">Opened</p><time dateTime={cd.case.created_at}>{formatDateTime(cd.case.created_at) || 'Unknown'}</time></div>
                  <div><p className="text-xs text-slate-600">Last update</p><time dateTime={cd.case.updated_at}>{formatDateTime(cd.case.updated_at) || 'Unknown'}</time></div>
                </div>
                <Completion cd={cd} store={store} />
                {summary && (
                  <p className="text-sm text-slate-600 mt-4"><b>Rolling summary (model-written)</b> {summary}</p>
                )}
              </Panel>
              <Related rows={cd.related || []} jump={jump} />
              <ReviewTranscript cd={cd} message={message} loading={state === 'loading'} />
              <EvidencePanel cd={cd} store={store} open={jump} />
              <ReviewPanel cd={cd} store={store} />
              <ReportPanel cd={cd} jump={jump} checking={state === 'loading'} store={store} />
              {report && <ExportPanel cd={cd} report={report} checking={state === 'loading'}
                refresh={() => store.loadDetail(cd.case.id, true)} />}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
