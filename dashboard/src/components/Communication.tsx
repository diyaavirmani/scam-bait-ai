import { useState } from 'react';
import type { Store } from '../lib/store';
import type { Case, CaseData } from '../lib/types';
import { formatDateTime } from '../lib/utils';

const channels: Record<string, string> = {
  sms: 'Twilio SMS', telegram: 'Telegram', api: 'HTTP API', call: 'Twilio Voice',
};

export const ChannelBadge = ({ channel }: { channel: string }) => (
  <span className="inline-block text-[11px] font-semibold rounded px-2 py-0.5 bg-slate-100 text-slate-700">
    {channels[channel] || 'Unknown channel'}
  </span>
);

export const ChannelFilter = ({ value, onChange, calls = false }: {
  value: string; onChange: (channel: string) => void; calls?: boolean;
}) => (
  <div role="group" aria-label="Filter by channel" className="flex flex-wrap gap-2 mb-4">
    {['', ...Object.keys(channels)].filter(key => calls || key !== 'call').map(key => (
      <button key={key} type="button" onClick={() => onChange(key)} aria-pressed={value === key}
        className={'text-sm font-semibold rounded-lg border px-3 py-2 ' + (value === key
          ? 'bg-blue-50 border-blue-300 text-blue-700' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-100')}>
        {channels[key] || (calls ? 'All cases' : 'All messages')}
      </button>
    ))}
  </div>
);

// Show a short internal reference, never the address, bot chat ID or provider SID.
export const Reference = ({ item }: { item: Case }) => (
  <span className="font-mono text-xs text-slate-600">#{item.id.slice(-6)}</span>
);

export const CommunicationStats = ({ item }: { item: Case }) => {
  const stats = item.communication_stats;
  if (!stats) return null;
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 mt-3 text-xs text-slate-600">
      <span>Incoming {stats.incoming}</span>
      <span>Outgoing {stats.outgoing}</span>
      {item.channel === 'sms' && <>
        {stats.estimated_segments != null && <span>Estimated SMS segments {stats.estimated_segments}</span>}
        {stats.reported_segments != null && <span>Provider-reported segments {stats.reported_segments}</span>}
      </>}
      {item.channel === 'call' && stats.duration_seconds != null && <span>Call duration {stats.duration_seconds} s</span>}
    </div>
  );
};

export const Completion = ({ cd, store }: { cd: CaseData; store: Store }) => {
  const [failed, setFailed] = useState(false);
  const c = cd.case;
  const busy = store.busy(c.id, 'finish');
  const finish = async () => {
    setFailed(false);
    try {
      await store.submit(c.id, 'finish', undefined);
    } catch {
      setFailed(true);
    }
  };
  if (c.status === 'closed') return (
    <p className="mt-4 text-sm"><b>Completion reason</b> {c.completion_reason?.replace(/_/g, ' ') || 'Unavailable'}
      {c.completed_at && ', ' + formatDateTime(c.completed_at)}</p>
  );
  return (
    <div className="mt-4 space-y-2">
      <button disabled={busy} onClick={finish}
        className="px-3 py-2 rounded-lg bg-charcoal text-white text-sm font-semibold hover:bg-black disabled:opacity-50">
        {busy ? 'Finishing...' : 'Finish investigation'}
      </button>
      <p className="text-xs text-slate-600">Closes the investigation and requests a report. The fraud assessment stays unchanged.</p>
      {failed && <p className="text-red-700 text-sm" role="alert">Could not finish the investigation. Please retry.</p>}
    </div>
  );
};
