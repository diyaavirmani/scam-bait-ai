import { useEffect, useRef, useState } from 'react';
import { Download } from 'lucide-react';
import type { CaseData, ReportState } from '../lib/types';
import { formatDateTime, isLead } from '../lib/utils';
import { Notice, Panel } from './Layout';

type Format = 'csv' | 'pdf';
interface Downloaded { hash: string; pkg: string; }
interface Props { cd: CaseData; report: ReportState; checking: boolean; refresh: () => void; }

export const ExportPanel = ({ cd, report, checking, refresh }: Props) => {
  const [files, setFiles] = useState<Partial<Record<Format, Downloaded>>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const request = useRef<AbortController>();
  useEffect(() => {
    setFiles({});
    return () => request.current?.abort();
  }, [report.revision, report.report?.version, report.status]);

  const download = async (ext: Format) => {
    if (request.current) return;
    const controller = request.current = new AbortController();
    setBusy(true);
    setError('');
    try {
      const r = await fetch('/api/v1/cases/' + cd.case.id + '/export.' + ext, { signal: controller.signal });
      if (!r.ok) throw new Error('Export failed');
      const hash = r.headers.get('X-SHA256');
      const pkg = r.headers.get('X-Package-Id');
      const revision = r.headers.get('X-Case-Revision');
      const version = r.headers.get('X-Report-Version');
      const status = r.headers.get('X-Report-Status');
      if (!hash || !pkg) throw new Error('Incomplete package');
      if ((revision && revision !== report.revision) || (status && status !== report.status)
          || (version && Number(version) !== (report.report?.version ?? 0))) {
        setError('This case changed. Check the refreshed version before downloading.');
        refresh();
        return;
      }
      const blob = await r.blob();
      if (controller.signal.aborted) return;
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = cd.case.id + '.' + ext;
      link.click();
      URL.revokeObjectURL(url);
      // A regenerated package cannot be paired with an older download.
      const other = ext === 'csv' ? 'pdf' : 'csv';
      setFiles(previous => ({ ...(previous[other]?.pkg === pkg ? previous : {}), [ext]: { hash, pkg } }));
    } catch {
      if (!controller.signal.aborted) setError('Could not download the evidence package. Please retry.');
    } finally {
      request.current = undefined;
      setBusy(false);
    }
  };
  return (
    <Panel title="Export">
      {!isLead(cd.case) && <Notice tone="info">This export records the conversation and names no suspects.</Notice>}
      {isLead(cd.case, 'suspected') && <Notice tone="info">This export describes provisional leads only.</Notice>}
      {checking ? <p className="text-sm mb-3">Checking package status...</p> : report.status !== 'available' && (
        <Notice tone="warn">Current structured evidence is available. The report is {report.status.replace('_', ' ')}.</Notice>
      )}
      <div className="flex gap-3 flex-wrap mb-4">
        {(['csv', 'pdf'] as const).map(ext => (
          <button key={ext} disabled={busy || checking} onClick={() => download(ext)}
            className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700 disabled:opacity-50">
            <Download size={16} /> {ext.toUpperCase()}
          </button>
        ))}
      </div>
      <p className="text-xs text-slate-600 mb-2">Use files with the same package ID. Changes to a case, its evidence or its report can create a new package.</p>
      {error && <p role="alert" className="text-sm text-red-700 mb-2">{error}</p>}
      {Object.entries(files).map(([ext, file]) => (
        <p key={ext} className="text-xs font-mono text-slate-600 break-all">
          {ext.toUpperCase()} SHA-256: {file.hash} (package {file.pkg})
        </p>
      ))}
      {cd.evidence.length > 0 && (
        <details className="mt-3 text-xs text-slate-600">
          <summary className="cursor-pointer">Recorded evidence files ({cd.evidence.length})</summary>
          {cd.evidence.map((e, i) => <p key={i} className="font-mono break-all">{e.kind}: {e.sha256} ({formatDateTime(e.created_at)})</p>)}
        </details>
      )}
    </Panel>
  );
};
