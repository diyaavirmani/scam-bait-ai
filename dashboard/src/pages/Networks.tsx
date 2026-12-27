import { channelLabels } from '../lib/channels';
import { useEffect, useState } from 'react';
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
          : <button className="secondary" onClick={() => store.loadNetworks()}>{ready ? 'Refresh' : 'Retry'}</button>}
      </div>
      {ready && networks.length === 0 && <Panel><Empty text="No shared identifiers between eligible cases yet" /></Panel>}
      {networks.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {networks.map((n) => (
            <div key={n.network_id} className={`surface p-4 sm:p-5 ${store.flashNetwork === n.network_id ? 'flash' : ''}`}>
              <div className="flex flex-wrap gap-2 justify-between items-start mb-4">
                <div className="p-2 rounded-lg bg-blue-50 text-blue-700"><NetIcon size={22} /></div>
                <div className="flex flex-wrap gap-2">
                  <span className="text-xs font-bold px-2 py-1 rounded-lg bg-yellow-50 text-yellow-800 border border-yellow-200">{n.provisional !== false ? 'Provisional lead' : 'Lead'}, unreviewed</span>
                  <span className="text-xs font-bold px-2 py-1 bg-gray-50 rounded-lg text-slate-600">{n.case_ids.length} cases</span>
                </div>
              </div>
              <h3 className="font-mono text-sm font-semibold mb-1">{n.network_id}</h3>
              <p className="text-xs text-slate-600 mb-4">{(n.scam_types || []).join(', ') || 'scam type not set'}{n.last_seen ? ', last seen ' + formatDateTime(n.last_seen) : ''}</p>
              <div className="space-y-2 mb-4">
                {n.shared.map((s) => (
                  <div key={s.field + s.value} className="text-sm p-2 rounded-lg bg-slate-50 border border-slate-100">
                    <div className="flex flex-wrap justify-between gap-2">
                      <span className="text-xs font-bold uppercase text-slate-600">{KIND_LABEL[s.field] || s.field}</span>
                      <span className="font-mono break-all">{mask(s.value)}</span>
                      <span className="text-xs text-slate-500">{s.case_count} cases</span>
                    </div>
                    {s.evidence && s.evidence.length > 0 && (
                      <div className="mt-1 flex items-center flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600">
                        <span>written in:</span>
                        {s.evidence.map((e) => (
                          <button key={e.case_id + (e.message_id ?? '')} onClick={() => openCase(e.case_id, e.message_id ?? undefined)} className="font-mono source-link">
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
                  <button key={id} onClick={() => openCase(id)} className="text-xs font-mono px-2.5 py-2 rounded-md bg-blue-50 text-blue-800 font-semibold hover:bg-blue-100">{id}</button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
      <Campaigns refreshed={refreshed} openCase={openCase} />
    </div>
  );
};

interface Campaign { id: string; label: string; members: number; synthetic_members: number }
interface Membership { members: { case_id: string; synthetic: boolean; channel: string }[]; truncated: boolean }

function Campaigns({ refreshed, openCase }: { refreshed?: string; openCase: (id: string) => void }) {
  const [groups, setGroups] = useState<Campaign[]>();
  const [selected, setSelected] = useState('');
  const [detail, setDetail] = useState<Membership>();
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setFailed(false);
    setDetail(undefined);
    const load = async () => {
      const res = await fetch('/api/v1/campaigns' + (selected ? '/' + encodeURIComponent(selected) : ''), { signal });
      if (!res.ok) throw new Error('Campaign request failed');
      const data = await res.json();
      if (!Array.isArray(selected ? data.members : data.campaigns)) throw new Error('Missing campaigns');
      if (!signal.aborted) {
        if (selected) setDetail(data);
        else setGroups(data.campaigns);
      }
    };
    load().catch(() => { if (!signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [refreshed, selected, retry]);
  return <section className="surface mt-5 p-4 sm:p-5 space-y-3" aria-label="Script campaigns">
    <h2 className="font-semibold">Script campaigns</h2>
    <p className="text-sm text-slate-600">These groups use similar wording. A shared script does not establish a shared identity.</p>
    {selected && <button className="secondary" onClick={() => setSelected('')}>All campaigns</button>}
    {failed ? <p role="alert">Campaigns unavailable. <button className="source-link" onClick={() => setRetry(n => n + 1)}>Retry campaigns</button></p>
      : selected ? detail ? <>
        <h3 className="font-medium break-words">{groups?.find(g => g.id === selected)?.label}</h3>
        <div className="flex flex-wrap gap-3">{detail.members.map(m =>
          <button className="source-link" key={m.case_id} onClick={() => openCase(m.case_id)}>
            {m.case_id} · {channelLabels[m.channel] || m.channel}{m.synthetic ? ' · Synthetic' : ''}
          </button>)}</div>
        {detail.truncated && <p>Showing the first {detail.members.length} members.</p>}
      </> : <p role="status">Loading members...</p>
      : !groups ? <p role="status">Loading campaigns...</p>
      : !groups.length ? <p className="text-sm">No script campaigns yet.</p>
      : groups.map(g => <button key={g.id} className="block text-left source-link break-words" onClick={() => setSelected(g.id)}>
          {g.label} · {g.members} {g.members === 1 ? 'case' : 'cases'}{g.synthetic_members > 0 ? ' · ' + g.synthetic_members + ' synthetic' : ''}
        </button>)}
  </section>;
}
