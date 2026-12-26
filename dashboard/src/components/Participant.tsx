import { Checklist } from './Checklist';
import type { ParticipantState, ChecklistState } from '../lib/types';

const labels: Record<string, string> = {
  suspected_fraud_attempt: 'Suspected fraud attempt', recovery_assistance: 'Possible harm reported',
  reporting_fraud: 'Reporting a suspicious message', seeking_help: 'Seeking help',
  verifying_legitimacy: 'Verifying legitimacy', commercial_communication: 'Commercial communication',
  legitimate_communication: 'Ordinary communication', unclear: 'Unclear intent',
};
const reasons: Record<string, string> = {
  participant_correction: 'The participant corrected a payment claim.',
  acknowledgement: 'A greeting or acknowledgement gives little context.',
  reported_instruction: 'The participant is relaying someone else’s words.',
  third_party_report: 'The participant is reporting something on someone else’s behalf.',
  reported_harm: 'The participant describes possible harm. This has not been independently verified.',
  explicit_help_request: 'The participant is asking what to do.',
  legitimacy_question: 'The participant wants to check a communication.',
  direct_instruction: 'A request or warning contains signs of pressure.',
  supported_suspicion: 'The investigation indicates a possible suspicious request.',
  commercial_context: 'Promotional wording detected.',
  ordinary_notice: 'This appears to be an informational notice.',
  ordinary_context: 'The current assessment supports ordinary communication.',
  assistance_policy: 'The investigation is in protective mode.',
};
const modes: Record<string, string> = {
  assistance: 'Protective guidance', clarification: 'Ask for context', neutral: 'Observe',
  closed: 'Investigation closed', wrap_up: 'Concluding', automated_observation: 'Observe automation',
  persona: 'Guarded investigation',
};

export function Participant({ data, jump }: {
  data: { case: { id: string }; checklist?: ChecklistState; participant?: ParticipantState | null; messages: {id: number}[] };
  jump?: (id: number) => void;
}) {
  const item = data.participant;
  const index = data.messages.findIndex(m => m.id === item?.message_id);
  const source = (mid: number, label: string) => jump
    ? <button className="text-blue-700 underline" onClick={() => jump(mid)}>{label}</button>
    : <a className="text-blue-700 underline" href={'/cases?case=' + encodeURIComponent(data.case.id) + '&message=' + mid}>{label}</a>;
  return <section aria-label="Participant intent" className="my-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
    <h3 className="text-xs font-semibold text-slate-600">Participant intent</h3>
    {!item ? <p>{data.messages.length ? 'Assessment unavailable' : 'Waiting for a message'}</p> : <>
      <p className="my-1 font-semibold text-slate-900">{labels[item.intent] || 'Unclear intent'}</p>
      <p>{reasons[item.reason] || 'More context is needed.'}</p>
      <p className="mt-1">{modes[item.mode] || 'Awaiting assessment'} {index >= 0 && source(item.message_id, 'Message ' + (index + 1))}</p>
      {item.history.length > 1 && <details className="mt-2"><summary className="cursor-pointer">Changes in intent</summary>
        <ol>{item.history.map(row => <li key={row.message_id}>{source(row.message_id, labels[row.intent] || 'Unclear intent')}</li>)}</ol>
      </details>}
    </>}
    {data.checklist && <Checklist value={data.checklist} openSource={source} messages={data.messages} />}
  </section>;
}
