import { assessment, modeLabels, time, words, type Snapshot } from './api';
import type { Controller } from './useInvestigation';

export function HistoryList({ ctrl, close }: { ctrl: Controller; close?: () => void }) {
  const session = ctrl.session!;
  if (!session.cases.length) return <p className="pg-copy">Your investigations will appear here.</p>;
  return <div className="space-y-1">
    {session.cases.map(c => {
      const title = session.scenarios.find(s => s.id === c.scenario)?.title;
      return <button key={c.id} disabled={!!ctrl.busy} className="pg-row"
        aria-current={ctrl.selected === c.id ? 'page' : undefined} onClick={() => { close?.(); ctrl.open(c.id); }}>
        <b>{title || modeLabels[c.mode]}</b>
        <span>{title && modeLabels[c.mode] + ' · '}{time(c.created_at, true)}</span>
        <span>{c.status === 'closed' ? 'Complete' : 'Active'} · {c.victim_report ? 'Assistance required' : assessment(c.fraud_assessment)}</span>
      </button>;
    })}
  </div>;
}

export function Assessment({ data }: { data: Snapshot }) {
  const { case: c, decision } = data;
  const label = c.victim_report ? 'Assistance required' : assessment(c.fraud_assessment);
  const tone = c.victim_report ? 'pg-blue' : ({
    suspected: 'pg-amber', confirmed: 'pg-risk', needs_review: 'pg-amber', legitimate: 'pg-green',
  } as Record<string, string>)[c.fraud_assessment] || 'pg-neutral';
  return <section className="pg-assessment" aria-label="Current assessment">
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 justify-between">
      <h2 className="pg-overline">Current assessment</h2>
      <span role="status" className={'pg-tag ' + tone}>{label}</span>
    </div>
    {data.provider === 'simulated' && <p className="pg-copy mt-2">Local checks are active. No live AI providers are connected.</p>}
    {decision.explanation && <p className="pg-copy mt-2">{decision.explanation}</p>}
    <dl className="pg-facts">
      <dt>Interaction</dt><dd>{words(c.interaction_type)}</dd>
      <dt>Response mode</dt><dd>{words(c.conversation_mode)}</dd>
      {c.assistance_kind && <><dt>Assistance</dt><dd>{words(c.assistance_kind)}</dd></>}
      {c.scam_type && !['unknown', 'other', 'not_a_scam'].includes(c.scam_type) && !c.victim_report && <>
        <dt>Possible category</dt><dd>{words(c.scam_type)}</dd>
      </>}
      {decision.confidence != null && <><dt>Decision confidence</dt><dd>{String(decision.confidence)}</dd></>}
    </dl>
    {decision.uncertain && !c.victim_report && <p className="pg-copy mt-2">The available information is inconclusive.</p>}
    {data.provider === 'limited' && <p className="pg-banner mt-2">Some AI checks are unavailable. Results may be incomplete.</p>}
  </section>;
}
