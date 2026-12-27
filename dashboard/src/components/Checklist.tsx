import type { ChecklistState } from '../lib/types';

const objective: Record<string, string> = {
  intent: 'Participant purpose', category: 'Incident category', identity: 'Claimed affiliation',
  request: 'Requested action', pressure: 'Pressure indicators', indicators: 'Supplied indicators',
  financial_demand: 'Payment request', payment_method: 'Payment method', harm: 'Reported harm',
  support: 'Supporting messages', review: 'Human review', outcome: 'Outcome',
};
const next: Record<string, string> = {
  stop_processing: 'Stop processing', conclude_investigation: 'No further contact',
  provide_assistance: 'Provide protective guidance', provide_verification_guidance: 'Explain how to verify independently',
  observe: 'Observe', await_more_context: 'Wait for context', request_human_review: 'Request human review',
  request_clarification: 'Clarify the request', continue_authorised_investigation: 'Continue within policy',
};
const status: Record<string, string> = {
  established: 'Established', pending: 'Pending', needs_review: 'Needs review', unavailable: 'Unavailable',
};
const wording: Record<string, string> = {
  reported_paid: 'Participant reports a payment', possible_harm: 'Possible compromise', denied: 'Payment denied',
  failed: 'Unsuccessful payment reported', uncertain: 'Uncertain',
};
export function Checklist({ value, openSource, messages }: {
  value: ChecklistState; openSource: (id: number, label: string) => React.ReactNode; messages: {id: number}[];
}) {
  return <section aria-label="Investigation checklist" className="mt-3 border-t border-slate-200 pt-3">
    <details>
      <summary className="cursor-pointer font-semibold text-sm text-slate-900">Investigation checklist
        <span className="block mt-1 text-[13px] leading-snug font-normal text-slate-600">{value.established} of {value.applicable} applicable objectives established</span>
        {value.applicable > 0 && <span aria-hidden="true" className="block my-2 h-1.5 rounded-full bg-slate-200">
          <span className="block h-full bg-blue-700 rounded-full" style={{ width: (100 * value.established / value.applicable) + '%' }} />
        </span>}
      </summary>
      <ul className="my-2 divide-y divide-slate-200">{value.objectives.map(item =>
        <li className="py-2 break-words" key={item.id}>
          <div className="flex flex-wrap justify-between items-center gap-x-2">
            <strong>{objective[item.id]}</strong>
            <span className={'text-xs font-medium ' + (item.status === 'needs_review' ? 'text-amber-800' : item.status === 'established' ? 'text-blue-800' : 'text-slate-600')}>
              {status[item.status]}
            </span>
          </div>
          {item.observation && <p className="first-letter:uppercase">{wording[item.observation] || item.observation.replace(/_/g, ' ')}</p>}
          <div className="flex flex-wrap gap-2">{item.message_ids.map(mid => {
            const index = messages.findIndex(m => m.id === mid);
            return index < 0 ? null : <span key={mid}>{openSource(mid, 'Message ' + (index + 1))}</span>;
          })}</div>
        </li>)}</ul>
    </details>
    <p className="mt-3 font-semibold text-slate-600">Next action</p>
    <p className="font-semibold text-blue-800">{next[value.next_action]}</p>
  </section>;
}
