import { useMemo, useState } from 'react';
import type { Store } from '../lib/store';
import { KIND_LABEL, ROLE_LABEL, formatTime, isGrounded, isLead, newestIntel } from '../lib/utils';
import { Empty, PageHeader, Panel } from '../components/Layout';
import { IntelCard } from '../components/IntelCard';
import { LoadMore, VerdictBadge } from './LiveChats';

const GROUPS = [
  { title: 'UPI IDs', kinds: ['upi'] }, { title: 'Phone Numbers', kinds: ['phone'] },
  { title: 'Bank Accounts and IFSC', kinds: ['bank_account', 'ifsc', 'card'] }, { title: 'Links and APKs', kinds: ['url', 'apk'] },
  { title: 'Wallets and Handles', kinds: ['crypto_wallet', 'social_handle', 'email'] },
  { title: 'Names and References', kinds: ['name', 'organisation', 'employee_id', 'reference_code', 'amount'] },
];

type Scope = 'confirmed' | 'suspected' | 'all';

export const Intelligence = ({ store }: { store: Store }) => {
  const [scope, setScope] = useState<Scope>('confirmed');
  const [showModel, setShowModel] = useState(false);
  const [showRejected, setShowRejected] = useState(false);
  const rows = useMemo(() => newestIntel(Object.entries(store.intelByCase)
    .filter(([id]) => store.rows[id] && (scope === 'all' || isLead(store.rows[id], scope)))
    .flatMap(([id, list]) => list.map((i) => ({ ...i, case_id: id })))
    .filter(i => i.category === 'rejected' ? showRejected : showModel || isGrounded(i))),
    [store.intelByCase, store.rows, scope, showModel, showRejected]);
  const toggle = 'px-3 py-1.5 rounded-lg border text-xs font-semibold';
  return (
    <div>
      <PageHeader title="Intelligence"
        subtitle="Identifiers the sender wrote, with what they were used for. Model-only suggestions are marked and never used as evidence."
        connected={store.connected} />
      <div className="flex flex-wrap items-center gap-2 mb-6">
        {(['confirmed', 'suspected', 'all'] as const).map(option => (
          <button key={option} onClick={() => setScope(option)} aria-pressed={scope === option}
            className={`${toggle} ${scope === option ? 'bg-blue-50 border-blue-200 text-blue-700' : 'bg-white border-slate-200 text-slate-600'}`}>
            {option === 'confirmed' ? 'Confirmed scams' : option === 'suspected' ? 'Suspected scams' : 'All cases, including assistance'}
          </button>
        ))}
        <label className="ml-2 text-xs text-slate-600 flex items-center gap-1">
          <input type="checkbox" checked={showModel} onChange={(e) => setShowModel(e.target.checked)} /> show unverified suggestions
        </label>
        <label className="ml-2 text-xs text-slate-600 flex items-center gap-1">
          <input type="checkbox" checked={showRejected} onChange={e => setShowRejected(e.target.checked)} /> show rejected history
        </label>
      </div>
      {rows.length === 0 ? <Panel><Empty text="No identifiers for this view yet" /></Panel> : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 mb-6">
            {GROUPS.map((g) => (
              <Panel key={g.title} title={g.title} right={<span className="text-xs text-slate-400">{rows.filter((r) => g.kinds.includes(r.kind)).length}</span>}>
                <IntelCard items={rows.filter((r) => g.kinds.includes(r.kind))} max={20} />
              </Panel>
            ))}
          </div>
          <div className="bg-white rounded-[32px] shadow-soft border border-white/60 overflow-hidden">
            <div className="hidden xl:grid grid-cols-12 gap-4 p-6 border-b border-gray-100 text-xs font-bold text-gray-400 uppercase tracking-wider bg-gray-50/50">
              <div className="col-span-2">Type</div><div className="col-span-3">Value</div><div className="col-span-2">Used as</div>
              <div className="col-span-1">Support</div><div className="col-span-2">Case</div><div className="col-span-2">First seen</div>
            </div>
            <div className="p-2 space-y-1 max-h-[480px] overflow-y-auto">
              {rows.map((r, i) => (
                <div key={r.case_id + r.kind + r.value + i} className="grid grid-cols-4 xl:grid-cols-12 gap-3 p-3 items-center rounded-2xl hover:bg-gray-50 text-sm">
                  <div className="col-span-2"><span className="px-3 py-1 bg-gray-100 rounded-lg text-xs font-medium text-gray-600">{KIND_LABEL[r.kind] || r.kind}</span></div>
                  <div className="col-span-3 font-mono text-charcoal break-all">{r.value}</div>
                  <div className="col-span-2 text-xs text-gray-500">{(r.role && ROLE_LABEL[r.role]) || 'not stated'}</div>
                  <div className="col-span-1 break-words text-xs">{isGrounded(r) ? <span className="text-gray-500">{r.category?.replace(/_/g, ' ') || 'sender message'}</span> : <span className="text-yellow-800 font-semibold">{r.category === 'rejected' ? 'Rejected' : 'Unverified'}</span>}</div>
                  <div className="col-span-2 break-all text-xs font-mono text-gray-500 flex flex-col gap-1 items-start">
                    <span>{r.case_id}</span>{store.rows[r.case_id!] && <VerdictBadge c={store.rows[r.case_id!]} />}
                  </div>
                  <div className="col-span-2 text-xs text-gray-400">{formatTime(r.first_seen)}</div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
      <Panel className="mt-6"><LoadMore store={store} /></Panel>
    </div>
  );
};
