import { channelLabels } from '../lib/channels';
import { useState } from 'react';
import type { RelatedCase } from '../lib/types';

const reason = { shared: 'Shared identifier', similar: 'Similar wording', both: 'Shared identifier and wording', indirect: 'Indirect lead' };

export function Related({ rows, open, jump }: {
  rows: RelatedCase[]; open?: (cid: string) => void; jump: (mid: number) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  if (!rows.length) return null;
  return <section className={open ? "my-4 text-sm text-slate-700" : "surface p-4 text-sm text-slate-700"} aria-label="Related investigations">
    <h3 className="font-bold text-base text-slate-900">Related investigations ({rows.length})</h3>
    <p className="text-[13px] my-2 text-slate-600">Review leads only. A match does not establish identity.</p>
    <ul className="divide-y divide-slate-200">{rows.slice(0, expanded ? undefined : 3).map(row => {
      const target = row.shared[0]?.there || row.script?.sources[1]?.[0];
      const here = row.shared[0]?.here || row.script?.sources[0]?.[0];
      const label = (row.channel ? channelLabels[row.channel] || row.channel : 'Case') + ' · ' + row.case_id;
      return <li key={row.case_id} className="py-2 break-words">
        <p className="font-medium">{reason[row.relationship]}</p>
        {row.via && <p>Via {open
          ? <button className="source-link" onClick={() => open(row.via!)}>{row.via}</button>
          : <a className="source-link" href={'/cases?case=' + encodeURIComponent(row.via)}>{row.via}</a>}</p>}
        {row.shared.length > 0 && <p>Shared fields · {[...new Set(row.shared.map(i => i.kind.replace(/_/g, ' ')))].join(', ')}</p>}
        {row.script && <p>Text similarity {row.script.similarity.toFixed(2)} / 1</p>}
        <div className="flex flex-wrap gap-2 text-blue-700">
          {here && <button onClick={() => jump(here)} className="source-link">This source</button>}
          {open ? <button className="source-link" onClick={() => open(row.case_id)}>{label}</button>
            : <a className="source-link" href={'/cases?case=' + encodeURIComponent(row.case_id) + (target ? '&message=' + target : '')}>{label}</a>}
        </div>
      </li>;
    })}</ul>
    {rows.length > 3 && <button className="source-link" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? 'Show fewer leads' : 'Show all ' + rows.length + ' leads'}
    </button>}
  </section>;
}
