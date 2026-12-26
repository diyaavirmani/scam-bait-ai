import { useEffect, useMemo, useState } from 'react';
import type { CaseData } from '../lib/types';
import { sortedRows, useCaseDetail, type Store } from '../lib/store';
import { formatDateTime, isLead, reportState, rollingSummary, ncrpCategory } from '../lib/utils';
import { Empty, Notice, PageHeader, Panel } from '../components/Layout';
import { EvidencePanel } from '../components/EvidencePanel';
import { ReviewTranscript } from '../components/ReviewTranscript';
import { ExportPanel } from '../components/ExportPanel';
import { ReportPanel } from '../components/ReportPanel';
import { ReviewPanel } from '../components/ReviewPanel';
import { DetailStatus, LoadMore, ModeNote, VerdictBadge } from './LiveChats';

const Completion = ({ cd, store }: { cd: CaseData; store: Store }) => {
  const [failed, setFailed] = useState(false);
  const c = cd.case;
  const busy = store.busy(c.id, 'finish');
  const finish = async () => {
    setFailed(false);
    try {
      await store.submit(c.id, 'finish', undefined);
    } catch {
      setFailed(true);
    }
  };
  if (c.status === 'closed') return (
    <p className="mt-4 text-sm"><b>Completion reason</b> {c.completion_reason?.replace(/_/g, ' ') || 'Unavailable'}
      {c.completed_at && ', ' + formatDateTime(c.completed_at)}</p>
  );
  return (
    <div className="mt-4 space-y-2">
      <button disabled={busy} onClick={finish}
        className="px-3 py-2 rounded-lg bg-charcoal text-white text-sm font-semibold hover:bg-black disabled:opacity-50">
        {busy ? 'Finishing...' : 'Finish investigation'}
      </button>
      <p className="text-xs text-slate-600">Closes the investigation and requests a report. The fraud assessment stays unchanged.</p>
      {failed && <p className="text-red-700 text-sm" role="alert">Could not finish the investigation. Please retry.</p>}
    </div>
  );
};

interface CaseProps {
  store: Store;
  selected: string | null;
  message: string | null;
  select: (id: string, message?: number, replace?: boolean) => void;
}

export const Cases = ({ store, selected, message, select }: CaseProps) => {
  const list = useMemo(() => sortedRows(store), [store.rows]);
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
      {list.length === 0 && selected === null && !invalid ? <Panel><Empty text={store.loaded ? 'No cases yet' : 'Loading cases...'} /></Panel> : (
        <div className="grid grid-cols-12 gap-6">
          <Panel title="Cases" className="col-span-12 lg:col-span-4 lg:sticky lg:top-4 self-start min-w-0">
            <div className="space-y-2 max-h-52 lg:max-h-[65vh] overflow-y-auto">
              {list.map((c) => (
                <button key={c.id} onClick={() => select(c.id)} className={`w-full text-left p-3 rounded-lg border text-sm ${id === c.id ? 'bg-blue-50 border-blue-200' : 'bg-slate-50 border-slate-100 hover:bg-slate-100'}`}>
                  <div className="flex flex-wrap justify-between items-center gap-2"><span className="font-mono text-xs">{c.id}</span><VerdictBadge c={c} /></div>
                  <div className="text-xs text-slate-400 mt-1">{c.channel}, {c.status}, {c.turns ?? 0} sender {(c.turns ?? 0) === 1 ? 'message' : 'messages'}, {formatDateTime(c.updated_at)}</div>
                </button>
              ))}
            </div>
            <LoadMore store={store} />
          </Panel>
          {invalid && <div className="col-span-12 lg:col-span-8"><Notice tone="error">Invalid case reference. Select a case from the list.</Notice></div>}
          {id && !cd && <div className="col-span-12 lg:col-span-8"><DetailStatus state={state} retry={() => store.loadDetail(id, true)} /></div>}
          {cd && (
            <div key={cd.case.id} className="col-span-12 lg:col-span-8 min-w-0 break-words space-y-6">
              <Panel title={'Case ' + cd.case.id} right={<VerdictBadge c={cd.case} />}>
                <ModeNote c={cd.case} />
                <Completion cd={cd} store={store} />
                <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
                  <div><p className="text-xs text-slate-400">Channel</p><p className="break-all">{cd.case.channel} ({cd.case.external_id})</p></div>
                  <div><p className="text-xs text-slate-400">Status</p><p>{cd.case.status}</p></div>
                  <div><p className="text-xs text-slate-400">Scam type</p><p>{cd.case.scam_type}</p></div>
                  <div><p className="text-xs text-slate-400">NCRP category (suggested)</p><p>{suspect ? ncrpCategory(cd.case.scam_type) : 'Not a confirmed scam'}</p></div>
                  <div><p className="text-xs text-slate-400">Network lead</p><p className="font-mono">{networkLabel}{network && store.networkStatus !== 'ready' && ' (may be outdated)'}</p></div>
                  <div><p className="text-xs text-slate-400">Messages</p><p>{cd.messages.length}</p></div>
                </div>
                {summary && (
                  <p className="text-sm text-slate-600 mt-4"><b>Rolling summary (model-written)</b> {summary}</p>
                )}
              </Panel>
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
