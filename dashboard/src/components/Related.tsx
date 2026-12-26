import type { RelatedCase } from '../lib/types';

const reason = { shared: 'Shared identifier', similar: 'Similar wording', both: 'Shared identifier and wording', indirect: 'Indirect network link' };

export function Related({ rows, open, jump }: {
  rows: RelatedCase[]; open?: (cid: string) => void; jump: (mid: number) => void;
}) {
  if (!rows.length) return null;
  return <section className="my-4 text-sm text-slate-700" aria-label="Related investigations">
    <h3 className="font-semibold">Related investigations</h3>
    <p className="text-xs">Review leads only. A match does not establish identity.</p>
    <ul className="divide-y divide-slate-200">{rows.map(row => {
      const target = row.shared[0]?.there || row.script?.sources[1]?.[0];
      const here = row.shared[0]?.here || row.script?.sources[0]?.[0];
      const label = (row.channel || 'Case') + ' · ' + row.case_id;
      return <li key={row.case_id} className="py-2 break-words">
        <p className="font-medium">{reason[row.relationship]}</p>
        {row.shared.length > 0 && <p>Shared fields · {[...new Set(row.shared.map(i => i.kind.replace(/_/g, ' ')))].join(', ')}</p>}
        {row.script && <p>Text similarity {row.script.similarity.toFixed(2)} / 1</p>}
        <div className="flex flex-wrap gap-2 text-blue-700">
          {here && <button onClick={() => jump(here)} className="underline">This source</button>}
          {open ? <button className="underline" onClick={() => open(row.case_id)}>{label}</button>
            : <a className="underline" href={'/cases?case=' + encodeURIComponent(row.case_id) + (target ? '&message=' + target : '')}>{label}</a>}
        </div>
      </li>;
    })}</ul>
  </section>;
}
