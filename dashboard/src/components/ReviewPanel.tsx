import { useState } from 'react';
import type { CaseData } from '../lib/types';
import { REVIEW_LABEL, formatDateTime } from '../lib/utils';
import { Panel } from './Layout';

const NAME_KEY = 'scambait.reviewer';

function savedName(): string {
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
  { decision: 'confirmed_scam', label: 'Confirm scam', cls: 'bg-red-600 hover:bg-red-700 text-white',
    help: 'Verdict scam. An open case is engaged: the persona baits from the next message.' },
  { decision: 'not_scam', label: 'Not a scam', cls: 'bg-green-600 hover:bg-green-700 text-white',
    help: 'Verdict not scam. The case closes and leaves networks and suspect fields.' },
  { decision: 'needs_more_info', label: 'Needs more information', cls: 'bg-white hover:bg-slate-50 text-slate-700 border border-slate-300',
    help: 'Recorded only. The verdict stays as it is.' },
];

/** A person's decision on the case (POST /api/v1/cases/{id}/review). A human verdict beats later automatic ones. */
export const ReviewPanel = ({ cd, onDone }: { cd: CaseData; onDone: () => void }) => {
  const [note, setNote] = useState('');
  const [reviewer, setReviewer] = useState(savedName);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submit = async (decision: string) => {
    setBusy(true);
    setError('');
    try {
      const r = await fetch(`/api/v1/cases/${cd.case.id}/review`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision, note, reviewer }),
      });
      if (!r.ok) throw new Error('review not saved (' + r.status + ')');
      saveName(reviewer);
      setNote('');
      onDone();
    } catch (e: any) {
      setError(String(e?.message || e));
    } finally {
      setBusy(false);
    }
  };
  const latest = cd.reviews[cd.reviews.length - 1];
  return (
    <Panel title="Human Review" right={<span className="text-xs text-slate-400">{latest ? 'latest: ' + (REVIEW_LABEL[latest.decision] || latest.decision) : 'not reviewed'}</span>}>
      <p className="text-xs text-slate-500 mb-3">
        Read the transcript and the identifiers, then record a decision. It goes into the evidence package with your name
        and note, and no automatic check can overturn it.
      </p>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-3">
        <input value={reviewer} onChange={(e) => setReviewer(e.target.value.slice(0, 80))} placeholder="Your name or initials"
          className="px-3 py-2 rounded-lg border border-slate-200 text-sm" />
        <input value={note} onChange={(e) => setNote(e.target.value.slice(0, 2000))} placeholder="Note (why)"
          className="px-3 py-2 rounded-lg border border-slate-200 text-sm" />
      </div>
      <div className="flex flex-wrap gap-2 mb-2">
        {ACTIONS.map((a) => (
          <button key={a.decision} disabled={busy} title={a.help} onClick={() => submit(a.decision)}
            className={`px-3 py-2 rounded-lg text-sm font-semibold disabled:opacity-50 ${a.cls}`}>{a.label}</button>
        ))}
      </div>
      {error && <p className="text-sm text-red-600 mb-2">{error}</p>}
      {cd.reviews.length > 0 && (
        <div className="mt-3 space-y-1">
          {[...cd.reviews].reverse().map((r) => (
            <p key={r.id} className="text-xs text-slate-600">
              <b>{REVIEW_LABEL[r.decision] || r.decision}</b>{r.reviewer ? ' by ' + r.reviewer : ''}, {formatDateTime(r.created_at)}
              {r.note ? ': ' + r.note : ''}
            </p>
          ))}
        </div>
      )}
    </Panel>
  );
};
