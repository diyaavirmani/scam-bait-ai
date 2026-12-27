import { useState } from 'react';
import type { Store } from '../lib/store';
import type { CaseData } from '../lib/types';
import { REVIEW_LABEL, formatDateTime } from '../lib/utils';
import { Panel } from './Layout';

const NAME_KEY = 'scambait.reviewer';

export function savedName(): string {
  try {
    return window.localStorage.getItem(NAME_KEY) || '';
  } catch {
    return '';
  }
}

function saveName(name: string) {
  try {
    window.localStorage.setItem(NAME_KEY, name);
  } catch {
    /* private window: the name is just not remembered */
  }
}

const ACTIONS = [
  { decision: 'confirmed_scam', label: 'Confirm scam', cls: 'bg-red-50 hover:bg-red-100 text-red-800 border border-red-200',
    help: 'Confirm the fraud assessment. A sender receiving assistance stays excluded from suspect reports.' },
  { decision: 'not_scam', label: 'Not a scam', cls: 'bg-blue-50 hover:bg-blue-100 text-blue-800 border border-blue-200',
    help: 'Verdict not scam. The case closes and leaves networks and suspect fields.' },
  { decision: 'needs_more_info', label: 'Needs more information', cls: 'bg-white hover:bg-slate-50 text-slate-700 border border-slate-300',
    help: 'Recorded only. The verdict stays as it is.' },
];

/** A person's decision on the case (POST /api/v1/cases/{id}/review). A human verdict beats later automatic ones. */
export const ReviewPanel = ({ cd, store }: { cd: CaseData; store: Store }) => {
  const busy = store.busy(cd.case.id, 'review');
  const [note, setNote] = useState('');
  const [reviewer, setReviewer] = useState(savedName);
  const [error, setError] = useState('');
  const submit = async (decision: string) => {
    setError('');
    try {
      await store.submit(cd.case.id, 'review', { decision, note, reviewer });
      saveName(reviewer);
      setNote('');
    } catch {
      setError('Review not saved. Check the case and try again.');
    }
  };
  const latest = cd.reviews[cd.reviews.length - 1];
  return (
    <Panel id="case-review" title="Human Review" right={<span className="text-xs text-slate-600">{latest ? 'latest: ' + (REVIEW_LABEL[latest.decision] || latest.decision) : 'not reviewed'}</span>}>
      <p className="text-[13px] leading-relaxed text-slate-600 mb-3">
        Read the transcript and the identifiers, then record a decision. It goes into the evidence package with your name
        and note. A confirmed or legitimate decision takes precedence over automatic checks.
      </p>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-3">
        <label className="text-[13px] font-medium">Reviewer (optional)
          <input disabled={busy} value={reviewer} onChange={(e) => setReviewer(e.target.value.slice(0, 80))} aria-label="Case reviewer" placeholder="Your name or initials"
          className="data-input mt-1" />
        </label>
        <label className="text-[13px] font-medium">Review note
          <input disabled={busy} value={note} onChange={(e) => setNote(e.target.value.slice(0, 2000))} aria-label="Case review note" placeholder="Note (why)"
          className="data-input mt-1" />
        </label>
      </div>
      <div className="flex flex-wrap gap-2 mb-2">
        {ACTIONS.map((a) => (
          <button key={a.decision} disabled={busy} title={a.help} onClick={() => submit(a.decision)}
            className={`px-3 py-2 rounded-lg text-sm font-semibold disabled:opacity-50 ${a.cls}`}>{a.label}</button>
        ))}
      </div>
      {error && <p role="alert" className="text-sm text-red-700 mb-2">{error}</p>}
      {cd.reviews.length > 0 && (
        <div className="mt-3 space-y-1">
          {[...cd.reviews].reverse().map((r) => (
            <p key={r.id} className="text-xs text-slate-600 break-words">
              <b>{REVIEW_LABEL[r.decision] || r.decision}</b>{r.reviewer ? ' by ' + r.reviewer : ''}, {formatDateTime(r.created_at)}
              {r.note ? ': ' + r.note : ''}
            </p>
          ))}
        </div>
      )}
    </Panel>
  );
};
