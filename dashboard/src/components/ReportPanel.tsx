import { ReportDownload, ReportFacts } from './ReportFacts';
import { useState } from 'react';
import type { Store } from '../lib/store';
import type { CaseData, Report } from '../lib/types';
import { formatDateTime, reportState } from '../lib/utils';
import { Notice, Panel } from './Layout';

const LABEL = {
  not_generated: 'Not generated', generating: 'Generating', available: 'Available',
  outdated: 'Outdated', failed: 'Failed',
};

const ReportBody = ({ report, generated }: { report: Report; generated?: string | null }) => (
  <div className="text-sm text-slate-700 leading-relaxed space-y-3">
    <p className="text-[13px] text-slate-600">
      {report.generated_by === 'deterministic' ? 'Case record' : 'Model-written'}
      {report.version ? ', version ' + report.version : ''}{generated ? ', generated ' + formatDateTime(generated) : ''}
    </p>
    <p className="font-semibold text-slate-800">{report.summary}</p>
    {report.modus_operandi && <p>{report.modus_operandi}</p>}
    {Array.isArray(report.key_points) && <ul className="list-disc pl-5">{report.key_points.map((k, i) => <li key={i}>{k}</li>)}</ul>}
    {report.risk && <p className="text-[13px] text-slate-600">Risk: {report.risk}. {report.recommended_action && 'Recommended: ' + report.recommended_action}</p>}
    <ReportFacts report={report} />
    {!!report.identifiers_removed && <p className="text-xs text-yellow-800">
      {report.identifiers_removed} unsupported or ineligible identifiers omitted.
    </p>}
  </div>
);

export const ReportPanel = ({ cd, title = 'Case Report', checking, store }: {
  cd: CaseData; title?: string; checking?: boolean; store?: Store;
}) => {
  const path = '/api/v1/cases/' + encodeURIComponent(cd.case.id);
  const current = reportState(cd);
  const { report, generated_at, error, revision } = current;
  const [failed, setFailed] = useState(false);
  const pending = store?.busy(cd.case.id, 'report/regenerate');
  const status = pending ? 'generating' : current.status;
  const previous = (current.versions || []).filter(v => v.report.version !== report?.version).reverse();
  const generate = async () => {
    setFailed(false);
    try {
      await store?.submit(cd.case.id, 'report/regenerate', { revision });
    } catch {
      setFailed(true);
    }
  };
  if (checking && !pending) return <Panel id="case-report" title={title}><p role="status">Checking report status...</p></Panel>;
  return (
    <Panel id="case-report" title={title} right={<span role="status" className={'text-[13px] rounded-md px-2 py-1 font-semibold ' +
      (status === 'available' ? 'bg-teal-50 text-teal-800' : status === 'failed' ? 'bg-red-50 text-red-800' :
        status === 'outdated' ? 'bg-amber-50 text-amber-900' : 'bg-slate-100 text-slate-700')}>{LABEL[status]}</span>}>
      {failed && <Notice tone="error">The report request could not be completed. Check the current case and try again.</Notice>}
      {status === 'failed' && <Notice tone="error">The report could not be generated.</Notice>}
      {status === 'outdated' && <Notice tone="warn">
        {error ? 'The newer report could not be generated.' : 'The case has changed.'} This previous version may be incomplete or incorrect.
      </Notice>}
      {status === 'generating' && report && <Notice tone="info">Showing a previous version while the new report is generated.</Notice>}
      {report && <ReportBody report={report} generated={generated_at} />}
      {report && status === 'available' && <span className="inline-block mt-3 mr-2">
        <ReportDownload path={path} version={report.version} />
      </span>}
      {!!previous.length && (
        <details className="text-sm text-slate-700 mt-3">
          <summary className="cursor-pointer font-semibold">Previous versions ({previous.length})</summary>
          <p className="my-2">Historical copies may contain outdated conclusions.</p>
          {previous.map(v => <div key={v.report.version} className="my-3 border-l-2 pl-3">
            <ReportDownload path={path} version={v.report.version} historical />
            <ReportBody report={v.report} generated={v.generated_at} />
          </div>)}
        </details>
      )}
      {store && <button onClick={generate} disabled={status === 'generating'}
        className="action mt-3">
        {status === 'not_generated' ? 'Generate report' : status === 'failed' ? 'Retry report'
          : status === 'generating' ? 'Generating report...' : 'Regenerate report'}
      </button>}
    </Panel>
  );
};
