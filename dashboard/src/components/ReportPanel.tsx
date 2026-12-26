import type { CaseData } from '../lib/types';
import { formatDateTime, reportState } from '../lib/utils';
import { Notice, Panel } from './Layout';

const LABEL = {
  not_generated: 'Not generated', generating: 'Generating', available: 'Available',
  outdated: 'Outdated', failed: 'Failed',
};

export const ReportPanel = ({ cd, title = 'Case Report', checking }: { cd: CaseData; title?: string; checking?: boolean }) => {
  const { status, report, generated_at, error } = reportState(cd);
  if (checking) return <Panel title={title}><p role="status">Checking report status...</p></Panel>;
  return (
    <Panel title={title} right={<span role="status" className="text-sm font-semibold text-slate-700">{LABEL[status]}</span>}>
      {status === 'failed' && <Notice tone="error">The report could not be generated.</Notice>}
      {status === 'outdated' && <Notice tone="warn">
        {error ? 'The newer report could not be generated.' : 'This report does not match a verified current case revision.'} This previous version may be incomplete or incorrect.
      </Notice>}
      {status === 'generating' && report && <Notice tone="info">Showing a previous version while the new report is generated.</Notice>}
      {report && (
        <div className="text-sm text-slate-600 space-y-2">
          <p className="text-xs text-slate-500">
            {report.generated_by === 'deterministic' ? 'Template-based' : 'Model-written'}{report.version ? ', version ' + report.version : ''}{generated_at ? ', generated ' + formatDateTime(generated_at) : ''}
          </p>
          <p className="font-semibold text-slate-800">{report.summary}</p>
          {report.modus_operandi && <p>{report.modus_operandi}</p>}
          {Array.isArray(report.key_points) && <ul className="list-disc pl-5">{report.key_points.map(k => <li key={k}>{k}</li>)}</ul>}
          {report.risk && <p className="text-xs text-slate-500">Risk: {report.risk}. {report.recommended_action && 'Recommended: ' + report.recommended_action}</p>}
          {typeof report.identifiers_removed === 'number' && report.identifiers_removed > 0 && (
            <p className="text-xs text-yellow-800">{report.identifiers_removed} identifier(s) the model wrote were removed because no sender message contains them.</p>
          )}
        </div>
      )}
    </Panel>
  );
};
