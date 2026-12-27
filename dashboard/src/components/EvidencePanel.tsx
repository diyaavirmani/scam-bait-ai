import { ReviewControls } from './ReviewControls';
import { useState } from 'react';
import type { Store } from '../lib/store';
import type { CaseData, EvidenceRecord, ItemReview } from '../lib/types';
import { formatDateTime, KIND_LABEL, newestIntel, ROLE_LABEL } from '../lib/utils';
import { Empty, Panel } from './Layout';
import { savedName } from './ReviewPanel';

const LABEL: Record<string, string> = {
  observed: 'Observed in message', normalised: 'Normalised from message', corrected: 'Corrected',
  supported_by_transcript: 'Supported by transcript', human_reviewed: 'Confirmed by reviewer',
  unverified: 'Unverified', rejected: 'Retracted by sender',
};

interface ItemProps {
  item: EvidenceRecord;
  records: EvidenceRecord[];
  caseId: string;
  history: ItemReview[];
  open: (id: number) => void;
  store: Store;
}

const EvidenceItem = ({ item, records, caseId, history, open, store }: ItemProps) => {
  const [reviewer, setReviewer] = useState(savedName);
  const [note, setNote] = useState('');
  const [failure, setFailure] = useState('');
  const [editingAt, setEditingAt] = useState<number>();
  const pending = store.busy(caseId, 'evidence/review');
  const sources = item.sources.filter(s => s.case_id === caseId);
  const supported = sources.length > 0 && item.basis !== 'rejected'
    && ((item.grounded && item.basis !== 'unverified') || item.reported_by.includes('spoken'));
  const rejected = item.review?.decision === 'rejected';
  const origin = item.reported_by.join(', ') || item.method;
  const tag = item.review?.decision === 'corrected' ? 'Replaced by reviewer' : rejected ? 'Rejected by reviewer' : LABEL[item.category] || 'Requires review';
  const save = async (decision: string, replacement?: string) => {
    setFailure('');
    try {
      await store.submit(caseId, 'evidence/review', { kind: item.kind, value: item.value, decision, note, reviewer,
        expected_revision: editingAt ?? item.revision, corrected_value: replacement });
      setEditingAt(undefined);
      setNote('');
    } catch (error) {
      setFailure(error instanceof Error && error.message === 'Conflict'
        ? 'This observation changed. Reload the latest review before saving.'
        : 'Evidence review could not be saved. Check the case and try again.');
    }
  };
  return (
    <section role="group" aria-label={item.value} className="border border-slate-200 rounded-lg p-3 sm:p-4 text-sm min-w-0">
      <div className="flex flex-wrap gap-2 items-center">
        <span className="eyebrow">{KIND_LABEL[item.kind] || item.kind}</span>
        <span className="font-mono text-base font-semibold">{item.value}</span>
        <span className={'text-xs px-2 py-1 rounded font-semibold ' + (item.category === 'rejected'
          ? 'bg-red-50 text-red-800' : supported ? 'bg-blue-50 text-blue-800' : 'bg-yellow-50 text-yellow-800')}>
          {tag}
        </span>
      </div>
      <div className="my-2 flex items-center gap-x-3 gap-y-1 flex-wrap text-[13px] text-slate-600">
        {origin && <span>Source: {origin}</span>}
        {item.role && item.role !== 'unspecified' && <span>Role: {ROLE_LABEL[item.role] || item.role}</span>}
        {sources.map(s => (
          <button key={s.message_id} className="source-link"
            onClick={() => open(s.message_id)}>Message {s.message_id}</button>
        ))}
      </div>
      {!supported && !sources.length && (
        <p className="text-xs mb-2 text-yellow-800">No supporting message. A model suggestion cannot be confirmed without a source.</p>
      )}
      {item.reason && <p className="text-xs mb-2 text-slate-600">{item.reason}</p>}
      {history.length > 0 && <details className="mb-2 text-[13px] text-slate-600">
        <summary className="cursor-pointer font-semibold">Review history ({history.length})</summary>
        {history.slice().reverse().map(r => <p className="mt-1" key={r.id}>
          {r.decision === 'confirmed' && item.transcription_only ? 'Wording confirmed' : r.decision}{r.corrected_value && ' to ' + r.corrected_value}{r.reviewer ? ' by ' + r.reviewer : ''}, {formatDateTime(r.created_at)}{r.note && ' / ' + r.note}
        </p>)}
      </details>}
      {item.intel_ids.length ? (
        <>
          <div className="grid sm:grid-cols-2 gap-2">
            <label className="text-[13px] font-medium">Reviewer (optional)
              <input disabled={pending} maxLength={80} value={reviewer} onChange={e => setReviewer(e.target.value)}
              aria-label="Evidence reviewer" placeholder="Reviewer (optional)" className="data-input mt-1" />
            </label>
            <label className="text-[13px] font-medium">Evidence note
              <input disabled={pending} maxLength={2000} value={note} onChange={e => { setEditingAt(prev => prev ?? item.revision); setNote(e.target.value); }}
              aria-label="Evidence note" placeholder="Evidence note" className="data-input mt-1" />
            </label>
          </div>
          <ReviewControls disabled={pending} supported={item.confirmable ?? supported}
            transcriptionOnly={item.transcription_only} decision={item.review?.decision} save={save}
            options={records.filter(r => r.kind === item.kind && r.norm !== item.norm && r.intel_ids.length && r.confirmable && r.category !== 'unverified' && r.category !== 'rejected')
              .map(r => ({ value: r.value, label: r.value + ' · Message ' + r.message_id }))} />
          {failure && <div role="alert" className="text-red-700 mt-2">{failure}
            <button className="ml-2 underline" onClick={() => { setEditingAt(undefined); store.loadDetail(caseId, true); setFailure(''); }}>Reload review</button>
          </div>}
        </>
      ) : <p className="text-xs text-slate-600">Transcript reference only. Read-only.</p>}
    </section>
  );
};

export const EvidencePanel = ({ cd, store, open }: { cd: CaseData; store: Store; open: (id: number) => void }) => {
  const records = newestIntel((cd.evidence_records || []).map(r => ({ ...r, id: Math.max(0, ...r.intel_ids) })));
  return (
    <Panel id="case-evidence" title="Evidence review">
      <p className="text-[13px] text-slate-600 mb-3 leading-relaxed">
        Review each item against its source. These decisions affect evidence and network leads. The fraud assessment is separate.
      </p>
      {records.length === 0 && !cd.intel.length && <Empty text="No identifiers yet" />}
      {records.length === 0 && cd.intel.length > 0 && <p className="text-sm text-slate-600">Checking evidence status...</p>}
      <div className="space-y-3 sm:max-h-[600px] scroll-list">
        {records.map(item => (
          <EvidenceItem key={item.kind + ':' + item.norm} item={item} records={records} caseId={cd.case.id} store={store} open={open}
            history={(cd.item_reviews || []).filter(r => r.kind === item.kind && r.norm === item.norm)} />
        ))}
      </div>
    </Panel>
  );
};
