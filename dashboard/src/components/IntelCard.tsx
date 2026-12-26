import { Phone, Building2, Link2, CreditCard, AtSign, Smartphone, Wallet, Hash, User } from 'lucide-react';
import { KIND_LABEL, ROLE_LABEL, isGrounded } from '../lib/utils';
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
      <span title="A model suggested this value but no sender message contains it. It is not evidence and is left out of exports, reports and networks."
        className="text-[10px] font-semibold px-1.5 py-0.5 rounded border bg-yellow-50 text-yellow-800 border-yellow-200 whitespace-nowrap">
        model only, not evidence
      </span>
    )}
    {item.role && ROLE_LABEL[item.role] && (
      <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded border bg-white text-slate-500 border-slate-200 whitespace-nowrap">
        {ROLE_LABEL[item.role]}
      </span>
    )}
  </>
);

export const IntelCard = ({ items, max = 50, empty }: { items: Intel[]; max?: number; empty?: string }) => (
  <div className="flex flex-col gap-2 overflow-y-auto pr-2 max-h-[420px]">
    {items.length === 0 ? <Empty text={empty || 'No identifiers yet'} /> : items.slice(-max).reverse().map((item, idx) => {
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
