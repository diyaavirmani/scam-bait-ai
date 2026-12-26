import { ReportDownload, ReportFacts } from '../components/ReportFacts';
import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Download, FileText } from 'lucide-react';
import { type Choose, BASE, modeLabels, time, words } from './api';
import { Assessment } from './Details';
import type { Controller } from './useInvestigation';

function Downloads({ id }: { id: string }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const request = useRef<AbortController>();
  useEffect(() => () => request.current?.abort(), []);
  const download = async (format: 'csv' | 'pdf') => {
    if (busy) return;
    const ctrl = new AbortController();
    request.current = ctrl;
    setBusy(true);
    setFailed(false);
    try {
      const result = await fetch(BASE + '/cases/' + encodeURIComponent(id) + '/export.' + format,
        { signal: AbortSignal.any([ctrl.signal, AbortSignal.timeout(30000)]), credentials: 'same-origin', cache: 'no-store' });
      if (!result.ok || !result.headers.get('content-type')?.includes(format)) throw new Error();
      const blob = await result.blob();
      if (ctrl.signal.aborted || !blob.size) throw new Error();
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = id + '.' + format;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch {
      if (!ctrl.signal.aborted) setFailed(true);
    } finally {
      setBusy(false);
    }
  };
  return <>
    <button className="pg-btn pg-primary" disabled={busy} onClick={() => download('pdf')}><Download />Download PDF</button>
    <button className="pg-btn" disabled={busy} onClick={() => download('csv')}><Download />Download CSV</button>
    {failed && <p className="pg-banner mt-2" role="alert">Download failed. Check the session and try again.</p>}
  </>;
}

export function Report({ ctrl, back, choose }: { ctrl: Controller; back: () => void; choose: Choose }) {
  const data = ctrl.snapshot!;
  const { case: c, report_state: { status, report, generated_at: at } } = data;
  const path = BASE + '/cases/' + encodeURIComponent(c.id);
  const previous = (data.report_state.versions || []).filter(v => v.report.version !== report?.version).reverse();
  const current = status === 'available' && report;
  const grounded = data.evidence.filter(e => e.superseded_by == null &&
    !['unverified', 'rejected'].includes(e.category) && (e.message_id || e.sources?.length));
  return <section>
    <h2 className="pg-heading"><FileText />Investigation report</h2>
    <p role="status" className={status === 'failed' || status === 'outdated' ? 'pg-banner' : 'pg-copy mb-3'}>
      {current ? 'Available · Version ' + report.version + (at ? ' · ' + time(at, true) : '') :
        status === 'failed' ? 'Generation failed. Your messages and evidence are still available.' :
        status === 'outdated' ? 'Outdated. A change to this investigation requires a new report.' :
        status === 'generating' ? 'Generating report…' :
        ctrl.closed ? 'No report has been generated yet.' : 'Finish the investigation to prepare a report.'}
    </p>
    {current ? <div className="flex flex-wrap gap-2 items-center mb-4">
      <Downloads id={c.id} />
      <ReportDownload path={path} version={report.version} />
    </div> : ctrl.closed && status !== 'generating' &&
      <button className="pg-btn" disabled={!!ctrl.busy || !ctrl.canSend} onClick={() => ctrl.send({ type: 'report' })}>
        {ctrl.busy === 'report' ? 'Requesting report…' : 'Regenerate report'}
      </button>}
    {previous.length > 0 && <details className="my-2 text-sm">
      <summary className="cursor-pointer font-semibold">Previous versions ({previous.length})</summary>
      <p>Historical copies may contain outdated conclusions.</p>
      {previous.map(v => <div key={v.report.version} className="border-b py-3">
        <h3>Version {v.report.version}{v.generated_at && ' · ' + time(v.generated_at, true)}</h3>
        <p>{v.report.summary}</p>
        <ReportFacts report={v.report} />
        <ReportDownload path={path} version={v.report.version} historical />
      </div>)}
    </details>}
    {ctrl.closed && <>
      {current && <div className="space-y-2 text-sm leading-relaxed whitespace-pre-wrap mt-4 pt-4 border-t">
        {report.summary && <>
          <h3 className="font-bold">Summary</h3>
          <p>{report.summary}</p>
        </>}
        {report.risk && <p><b>Reported risk</b> {words(report.risk)}</p>}
        {report.key_points?.length ? <ul className="list-disc pl-4">{report.key_points.map((item, i) => <li key={i}>{item}</li>)}</ul> : null}
        {report.modus_operandi && <p>{report.modus_operandi}</p>}
        {report.recommended_action && <p><b>Suggested next steps</b> {report.recommended_action}</p>}
      </div>}
      <div className="mt-4"><Assessment data={data} /></div>
      {current && <ReportFacts report={report} />}
      {!report?.analytics && grounded.filter(e => e.kind === 'amount').map((e, i) => <p key={i} className="mt-2"><b>{e.value}</b> · {words(e.role || 'amount')}</p>)}
      <h3 className="font-bold mt-4">Investigation details</h3>
      <dl className="pg-facts mb-4">
        <dt>Investigation</dt><dd>{c.id}</dd>
        <dt>Mode</dt><dd>{modeLabels[c.mode]}</dd>
        <dt>Started</dt><dd>{time(c.created_at, true)}</dd>
        {c.completed_at && <><dt>Completed</dt><dd>{time(c.completed_at, true)}</dd></>}
        {c.duration_seconds != null && <><dt>Duration</dt><dd>{c.duration_seconds}s</dd></>}
        <dt>Sender turns</dt><dd>{c.turns}</dd>
        <dt>Linked findings</dt><dd>{grounded.length}</dd>
        <dt>Reason</dt><dd>{words(c.completion_reason)}</dd>
      </dl>
      <button className="pg-btn mt-5" onClick={() => choose()}>Start new investigation</button>
    </>}
    <p className="mt-4"><button className="pg-link" onClick={back}><ArrowLeft />Return to conversation</button></p>
  </section>;
}
