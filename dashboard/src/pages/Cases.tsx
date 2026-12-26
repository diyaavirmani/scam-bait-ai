import { useEffect, useMemo, useState } from 'react';
import { Download } from 'lucide-react';
import { sortedRows, useCaseDetail, type Store } from '../lib/store';
import { KIND_LABEL, formatDateTime, isGrounded, isLead, rollingSummary, ncrpCategory } from '../lib/utils';
import { Empty, Notice, PageHeader, Panel } from '../components/Layout';
import { IntelTags } from '../components/IntelCard';
import { ReportPanel } from '../components/ReportPanel';
import { ReviewPanel } from '../components/ReviewPanel';
import { DetailStatus, LoadMore, ModeNote, VerdictBadge } from './LiveChats';

interface Downloaded { hash: string; pkg: string; }

async function download(caseId: string, ext: 'csv' | 'pdf'): Promise<Downloaded> {
  const r = await fetch(`/api/v1/cases/${caseId}/export.${ext}`);
  if (!r.ok) throw new Error('export failed ' + r.status);
  const out = { hash: r.headers.get('X-SHA256') || '', pkg: r.headers.get('X-Package-Id') || '' };
  const blob = await r.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${caseId}.${ext}`;
  a.click();
  URL.revokeObjectURL(url);
  return out;
}

export const Cases = ({ store, selected, select }: { store: Store; selected: string | null; select: (id: string, replace?: boolean) => void }) => {
  const list = useMemo(() => sortedRows(store), [store.rows]);
  const [files, setFiles] = useState<Record<string, Downloaded>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  // Pin a default selection in the current history entry before live updates reorder the rows.
  const invalid = selected !== null && !/^c_[0-9a-f]{12}$/.test(selected);
  const id = invalid ? null : selected ?? list[0]?.id;
  useEffect(() => {
    if (selected === null && id) select(id, true);
  }, [id, selected, select]);
  const { cd, state } = useCaseDetail(store, id);
  const summary = cd && state !== 'loading' && rollingSummary(cd);
  const lead = cd && isLead(cd.case);
  const network = lead ? store.networks.find(n => n.case_ids.includes(cd.case.id)) : undefined;
  const suspect = cd && isLead(cd.case, 'confirmed');
  const networkLabel = !lead ? 'Excluded' : network
    ? network.network_id + ' (' + network.case_ids.length + ' cases)' + (network.provisional !== false ? ', provisional' : '')
    : store.networkStatus === 'ready' ? 'None' : store.networkStatus === 'error' ? 'Unavailable' : 'Checking...';
  const run = async (ext: 'csv' | 'pdf') => {
    if (!cd) return;
    setErrors(s => ({ ...s, [cd.case.id]: '' }));
    try {
      const d = await download(cd.case.id, ext);
      setFiles((s) => ({ ...s, [cd.case.id + ext]: d }));
    } catch (e: any) {
      setErrors(s => ({ ...s, [cd.case.id]: String(e.message || e) }));
    }
  };
  return (
    <div>
      <PageHeader title="Cases and Export" subtitle="Case files, reports and evidence packages (CSV and PDF with SHA-256) for 1930 / NCRP." connected={store.connected} />
      {list.length === 0 && selected === null ? <Panel><Empty text={store.loaded ? 'No cases yet' : 'Loading cases...'} /></Panel> : (
        <div className="grid grid-cols-12 gap-6">
          <Panel title="Cases" className="col-span-12 lg:col-span-4">
            <div className="space-y-2 max-h-[640px] overflow-y-auto">
              {list.map((c) => (
                <button key={c.id} onClick={() => select(c.id)} className={`w-full text-left p-3 rounded-lg border text-sm ${id === c.id ? 'bg-blue-50 border-blue-200' : 'bg-slate-50 border-slate-100 hover:bg-slate-100'}`}>
                  <div className="flex justify-between items-center gap-2"><span className="font-mono text-xs">{c.id}</span><VerdictBadge c={c} /></div>
                  <div className="text-xs text-slate-400 mt-1">{c.channel}, {c.status}, {c.turns ?? 0} sender {(c.turns ?? 0) === 1 ? 'message' : 'messages'}, {formatDateTime(c.updated_at)}</div>
                </button>
              ))}
            </div>
            <LoadMore store={store} />
          </Panel>
          {invalid && <div className="col-span-12 lg:col-span-8"><Notice tone="error">Invalid case reference. Select a case from the list.</Notice></div>}
          {id && !cd && <div className="col-span-12 lg:col-span-8"><DetailStatus state={state} retry={() => store.loadDetail(id, true)} /></div>}
          {cd && (
            <div className="col-span-12 lg:col-span-8 space-y-6">
              <Panel title={'Case ' + cd.case.id} right={<VerdictBadge c={cd.case} />}>
                <ModeNote c={cd.case} />
                <div className="grid grid-cols-2 gap-4 text-sm">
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
              <ReviewPanel key={cd.case.id} cd={cd} busy={!!store.reviewing[cd.case.id]} save={store.saveReview} />
              <ReportPanel cd={cd} checking={state === 'loading'} />
              <Panel title="Intel" right={<span className="text-xs text-slate-400">only values the sender wrote go into exports</span>}>
                {cd.intel.length === 0 ? <Empty text="No identifiers yet" /> : (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                    {cd.intel.map((i) => (
                      <div key={i.kind + i.value} className={`flex flex-wrap items-center justify-between gap-2 p-2 rounded-lg border text-sm ${isGrounded(i) ? 'bg-slate-50 border-slate-100' : 'bg-white border-dashed border-yellow-300'}`}>
                        <span className="text-xs font-bold uppercase text-slate-400">{KIND_LABEL[i.kind] || i.kind}</span>
                        <span className="font-mono break-all text-right">{i.value}</span>
                        <span className="w-full flex flex-wrap gap-1"><IntelTags item={i} /></span>
                      </div>
                    ))}
                  </div>
                )}
              </Panel>
              <Panel title="Export">
                {!suspect && (
                  <Notice tone="info">
                    This export records the conversation and names no suspects.
                  </Notice>
                )}
                <div className="flex gap-3 mb-4">
                  <button onClick={() => run('csv')} className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700"><Download size={16} /> CSV</button>
                  <button onClick={() => run('pdf')} className="flex items-center gap-2 px-4 py-2 rounded-lg bg-charcoal text-white text-sm font-semibold hover:bg-black"><Download size={16} /> PDF</button>
                </div>
                <p className="text-xs text-slate-400 mb-2">Both files come from one fixed evidence package for this version of the case; the PDF names the hash of that CSV. A new message or identifier makes a new package.</p>
                {errors[cd.case.id] && <p className="text-sm text-red-600 mb-2">{errors[cd.case.id]}</p>}
                {(['csv', 'pdf'] as const).map((ext) => files[cd.case.id + ext] ? (
                  <p key={ext} className="text-xs font-mono text-slate-600 break-all">
                    {ext.toUpperCase()} SHA-256: {files[cd.case.id + ext].hash}{files[cd.case.id + ext].pkg ? ' (package ' + files[cd.case.id + ext].pkg + ')' : ''}
                  </p>
                ) : null)}
                {cd.evidence.length > 0 && (
                  <div className="mt-3 space-y-1">
                    <p className="text-xs text-slate-400">Recorded evidence files</p>
                    {cd.evidence.map((e, i) => <p key={i} className="text-xs font-mono text-slate-500 break-all">{e.kind}: {e.sha256} ({formatDateTime(e.created_at)})</p>)}
                  </div>
                )}
              </Panel>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
