import { useState } from 'react';
import type { Report } from '../lib/types';

const role: Record<string, string> = {
  requested: 'Requested', attempted: 'Attempted payment', reversed: 'Reported reversal',
  superseded: 'Superseded', quoted: 'Quoted amount', failed: 'Failed payment',
  reported_paid: 'Reported payment', negated: 'Payment denied', reward: 'Claimed reward',
  balance: 'Reported balance', return: 'Promised return', unverified: 'Context uncertain',
};

export function ReportFacts({ report, jump }: { report: Report; jump?: (id: number) => void }) {
  const facts = report.analytics;
  if (!facts) return null;
  const { active, human_reviewed, rejected, corrected, unverified } = facts.evidence;
  return <section aria-label="Report facts" className="my-4 rounded-lg bg-slate-50 p-3 text-[13px] leading-relaxed text-slate-700">
    <h3 className="mb-1 text-sm font-bold text-slate-900">Evidence at generation</h3>
    <p>{active} supported, including {human_reviewed} confirmed by a reviewer.</p>
    <p>{corrected} corrected · {rejected} excluded · {unverified} unverified</p>
    {!!facts.financial.length && <>
      <h4 className="font-bold text-sm mt-3 pt-3 border-t border-slate-200">Financial mentions</h4>
      <p>Participant statements only. No payment or loss has been independently verified.</p>
      <ul className="mt-2 divide-y divide-slate-200">{facts.financial.map((row, i) =>
        <li key={i} className="py-2 flex justify-between flex-wrap gap-x-2">
          <span>{role[row.role] || 'Context uncertain'}{row.corrected && ' (corrected)'}</span>
          <strong>{row.value || 'Amount unspecified'}</strong>
          <small className="w-full text-xs text-slate-600">
            {jump ? <button className="source-link" onClick={() => jump(row.message_id)}>
              Source message ID {row.message_id}
            </button> : 'Source message ID ' + row.message_id}
            {row.correction_message_ids.map(id => <span key={id}> · {jump
              ? <button className="source-link" onClick={() => jump(id)}>Updated in {id}</button>
              : 'Updated in ' + id}</span>)}
          </small>
        </li>)}</ul>
    </>}
    {facts.unresolved.length > 0 && <p className="mt-2">Unresolved items include {facts.unresolved.map(x => x.split('_').join(' ')).join(', ')}.</p>}
    {!!facts.related.length && <p className="mt-2">{facts.related.length} related case links for review. Similar wording does not establish identity.</p>}
  </section>;
}

export function ReportDownload({ path, version, historical = false }: {
  path: string; version?: number; historical?: boolean;
}) {
  const [state, setState] = useState<'idle' | 'pending' | 'error'>('idle');
  const download = async () => {
    setState('pending');
    try {
      const response = await fetch(path + '/export.json' + (historical ? '?version=' + version : ''),
        { cache: 'no-store', signal: AbortSignal.timeout(30000) });
      if (!response.ok || !response.headers.get('content-type')?.includes('application/json')
        || (version && Number(response.headers.get('X-Report-Version')) !== version)) throw new Error();
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = path.split('/').pop() + '-v' + version + '.json';
      link.click();
      URL.revokeObjectURL(url);
      setState('idle');
    } catch {
      setState('error');
    }
  };
  return <>
    <button type="button" className="secondary text-[13px]" disabled={state === 'pending'} onClick={download}>
      {state === 'pending' ? 'Preparing download…' : historical ? 'Download version ' + version + ' JSON' : 'Download JSON'}
    </button>
    {state === 'error' && <p role="alert" className="text-red-700">Download failed. Refresh the report and retry.</p>}
  </>;
}
