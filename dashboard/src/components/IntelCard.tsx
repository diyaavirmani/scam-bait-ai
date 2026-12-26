import { useState } from 'react';
import { Phone, Building2, Link2, CreditCard, AtSign, Smartphone, Wallet, Hash, User } from 'lucide-react';
import { KIND_LABEL, ROLE_LABEL, isGrounded, newestIntel } from '../lib/utils';
import type { Intel } from '../lib/types';
import { Empty } from './Layout';

const ICON: Record<string, any> = {
  phone: Phone, bank_account: Building2, ifsc: Building2, upi: CreditCard, card: CreditCard, email: AtSign,
  url: Link2, apk: Smartphone, crypto_wallet: Wallet, name: User, organisation: User,
};

/** Model-only suggestion (no sender message contains it) or the role the sender gave the value. */
export const IntelTags = ({ item }: { item: Intel }) => (
  <>
    {!isGrounded(item) && (
      <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded border bg-yellow-50 text-yellow-800 border-yellow-200">
        {item.category === 'rejected' ? 'Rejected, excluded from evidence' : 'Unverified, not evidence'}
      </span>
    )}
    {item.category === 'human_reviewed' && <span className="text-xs text-blue-700">Reviewed</span>}
    {item.category === 'corrected' && <span className="text-xs text-blue-700">Corrected</span>}
    {item.role && ROLE_LABEL[item.role] && (
      <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded border bg-white text-slate-500 border-slate-200 whitespace-nowrap">
        {ROLE_LABEL[item.role]}
      </span>
    )}
  </>
);

export const IntelCard = ({ items, max = 50, empty }: { items: Intel[]; max?: number; empty?: string }) => {
  const [expanded, setExpanded] = useState(false);
  const ordered = newestIntel(items);
  return (
    <div className="flex flex-col gap-2 overflow-y-auto pr-2 max-h-[420px]">
      {items.length > max && (
        <button className="text-xs font-semibold text-blue-700 text-left" aria-expanded={expanded}
          onClick={() => setExpanded(value => !value)}>
          {expanded ? 'Show less' : 'Show all ' + items.length}
        </button>
      )}
      {items.length === 0 ? <Empty text={empty || 'No identifiers yet'} /> : ordered.slice(0, expanded ? undefined : max).map((item, idx) => {
        const Icon = ICON[item.kind] || Hash;
        return (
          <div key={(item.case_id || '') + item.kind + item.value + idx}
            className={`flex flex-wrap items-center gap-2 p-3 rounded-lg border transition-colors ${isGrounded(item) ? 'bg-slate-50 border-slate-100 hover:bg-slate-100' : 'bg-white border-dashed border-yellow-300'}`}>
            <div className="text-blue-500 bg-blue-50 p-1.5 rounded-md"><Icon size={12} /></div>
            <span className="text-sm font-medium text-slate-700 font-mono break-all">{item.value}</span>
            <IntelTags item={item} />
            <span className="ml-auto text-[10px] uppercase font-bold text-slate-400 bg-white px-1.5 py-0.5 rounded border border-slate-200 whitespace-nowrap">
              {KIND_LABEL[item.kind] || item.kind}
            </span>
          </div>
        );
      })}
    </div>
  );
};
