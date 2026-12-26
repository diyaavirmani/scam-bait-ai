import { Network as NetIcon } from 'lucide-react';
import type { Store } from '../lib/store';
import { KIND_LABEL, formatDateTime, mask } from '../lib/utils';
import { Empty, Notice, PageHeader, Panel } from '../components/Layout';

export const Networks = ({ store, openCase }: { store: Store; openCase: (id: string, message?: number) => void }) => {
  const { networks, networkStatus: status, networkRefreshed: refreshed } = store;
  const ready = status === 'ready';
  const pending = status === 'loading' || status === 'retrying';
  return (
    <div>
      <PageHeader title="Network Leads"
        subtitle="Suspected and confirmed scam cases sharing an exact identifier written by the sender."
        connected={store.connected} />
      <Notice tone="info">
        A lead needs human review and does not prove common ownership. Provisional leads include a suspected case.
        Assistance cases, legitimate and undecided cases, model-only suggestions and common sites are excluded.
      </Notice>
      {status === 'error' && <Notice tone={refreshed ? 'warn' : 'error'}>
        {refreshed ? 'Refresh failed. Previous results may be outdated.' : 'Network leads could not be loaded.'}
      </Notice>}
      <div className="mb-4 flex gap-3 items-center text-sm text-slate-600" role="status">
        {refreshed && <span>Last refreshed {formatDateTime(refreshed)}</span>}
        {pending
          ? <span>{status === 'retrying' ? 'Retrying...' : refreshed ? 'Refreshing... Previous leads may be outdated.' : 'Loading network leads...'}</span>
          : <button className="underline font-semibold text-blue-700" onClick={() => store.loadNetworks()}>{ready ? 'Refresh' : 'Retry'}</button>}
      </div>
      {ready && networks.length === 0 && <Panel><Empty text="No shared identifiers between eligible cases yet" /></Panel>}
      {networks.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {networks.map((n) => (
            <div key={n.network_id} className={`bg-white rounded-[24px] p-6 shadow-soft border border-slate-200 ${store.flashNetwork === n.network_id ? 'flash' : ''}`}>
              <div className="flex justify-between items-start mb-4">
                <div className="p-3 rounded-2xl bg-purple-50 text-purple-500"><NetIcon size={22} /></div>
                <div className="flex gap-2">
                  <span className="text-xs font-bold px-2 py-1 rounded-lg bg-yellow-50 text-yellow-800 border border-yellow-200">{n.provisional !== false ? 'Provisional lead' : 'Lead'}, unreviewed</span>
                  <span className="text-xs font-bold px-2 py-1 bg-gray-50 rounded-lg text-slate-600">{n.case_ids.length} cases</span>
                </div>
              </div>
              <h3 className="font-mono text-sm text-charcoal mb-1">{n.network_id}</h3>
              <p className="text-xs text-gray-400 mb-4">{(n.scam_types || []).join(', ') || 'scam type not set'}{n.last_seen ? ', last seen ' + formatDateTime(n.last_seen) : ''}</p>
              <div className="space-y-2 mb-4">
                {n.shared.map((s) => (
                  <div key={s.field + s.value} className="text-sm p-2 rounded-lg bg-slate-50 border border-slate-100">
                    <div className="flex flex-wrap justify-between gap-2">
                      <span className="text-xs font-bold uppercase text-slate-400">{KIND_LABEL[s.field] || s.field}</span>
                      <span className="font-mono break-all">{mask(s.value)}</span>
                      <span className="text-xs text-slate-500">{s.case_count} cases</span>
                    </div>
                    {s.evidence && s.evidence.length > 0 && (
                      <div className="mt-1 flex flex-wrap gap-1 text-[11px] text-slate-500">
                        <span>written in:</span>
                        {s.evidence.map((e) => (
                          <button key={e.case_id + (e.message_id ?? '')} onClick={() => openCase(e.case_id, e.message_id ?? undefined)} className="font-mono underline hover:text-blue-700">
                            {e.case_id}{e.message_id != null ? ' message ' + e.message_id : ''}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
              <div className="flex flex-wrap gap-2">
                {n.case_ids.map((id) => (
                  <button key={id} onClick={() => openCase(id)} className="text-xs font-mono px-2 py-1 rounded bg-blue-50 text-blue-700 hover:bg-blue-100">{id}</button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
