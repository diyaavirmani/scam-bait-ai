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
  return (
    <div>
      <PageHeader title="Intelligence"
        subtitle="Identifiers the sender wrote, with what they were used for. Model-only suggestions are marked and never used as evidence."
        connected={store.connected} />
      <div className="flex flex-wrap items-center gap-2 mb-6">
        {(['confirmed', 'suspected', 'all'] as const).map(option => (
          <button key={option} onClick={() => setScope(option)} aria-pressed={scope === option}
            className="filter-btn">
            {option === 'confirmed' ? 'Confirmed scams' : option === 'suspected' ? 'Suspected scams' : 'All cases, including assistance'}
          </button>
        ))}
        <label className="text-[13px] text-slate-700 flex items-center gap-2 px-1 min-h-10 cursor-pointer">
          <input type="checkbox" className="w-4 h-4" checked={showModel} onChange={(e) => setShowModel(e.target.checked)} /> Show unverified suggestions
        </label>
        <label className="text-[13px] text-slate-700 flex items-center gap-2 px-1 min-h-10 cursor-pointer">
          <input type="checkbox" className="w-4 h-4" checked={showRejected} onChange={e => setShowRejected(e.target.checked)} /> Show rejected history
        </label>
      </div>
      {rows.length === 0 ? <Panel><Empty text="No identifiers for this view yet"
        hint={scope === 'all' ? 'Identifiers appear when supported details are found in a conversation.' :
          'Choose a different case filter to see identifiers from other investigations.'} /></Panel> : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 mb-4">
            {GROUPS.map((g) => (
              <Panel key={g.title} title={g.title} right={<span className="text-xs text-slate-600">{rows.filter((r) => g.kinds.includes(r.kind)).length}</span>}>
                <IntelCard items={rows.filter((r) => g.kinds.includes(r.kind))} max={20} />
              </Panel>
            ))}
          </div>
          <section className="surface">
            <h2 className="px-4 py-3 text-base font-bold">Identifier history</h2>
            <div className="overflow-y-auto max-h-[480px]" tabIndex={0} role="region" aria-label="Identifier history">
              <table className="intel-table w-full table-fixed text-left text-[13px]" aria-label="Identifiers by case">
                <thead className="sticky top-0 bg-slate-100 text-slate-600">
                  <tr>
                    <th className="w-[14%]">Type</th><th className="w-[24%]">Value</th>
                    <th>Used as</th><th>Support</th><th className="w-[20%]">Case</th><th>First seen</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200">
                  {rows.map((r, i) => (
                    <tr key={r.case_id + r.kind + r.value + i} className="hover:bg-slate-50">
                      <td data-label="Type">{KIND_LABEL[r.kind] || r.kind}</td>
                      <td data-label="Value"><span className="font-mono font-medium">{r.value}</span></td>
                      <td data-label="Used as">{(r.role && ROLE_LABEL[r.role]) || 'Not stated'}</td>
                      <td data-label="Support">{isGrounded(r) ? r.category?.replace(/_/g, ' ') || 'Sender message'
                        : <span className="text-amber-800 font-semibold">{r.category === 'rejected' ? 'Rejected' : 'Unverified'}</span>}</td>
                      <td data-label="Case">
                        <div className="flex flex-col items-start gap-1">
                          <a className="font-mono source-link" href={'/cases?case=' + encodeURIComponent(r.case_id)}>{r.case_id}</a>
                          {store.rows[r.case_id] && <VerdictBadge c={store.rows[r.case_id]} />}
                        </div>
                      </td>
                      <td data-label="First seen">{formatTime(r.first_seen) || 'Unknown'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
      <LoadMore store={store} />
    </div>
  );
};
