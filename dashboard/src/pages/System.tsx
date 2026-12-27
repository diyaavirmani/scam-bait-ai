import { useState } from 'react';
import { RefreshCw, Database, Cpu, BrainCircuit, Radio, Server, PhoneCall, MessagesSquare, MessageSquare, type LucideIcon } from 'lucide-react';
import type { Health } from '../lib/types';
import type { Store } from '../lib/store';
import type { Provider, ProviderState } from '../lib/health';
import { formatDateTime } from '../lib/utils';
import { PageHeader } from '../components/Layout';
import { SpeedPanel } from './LiveChats';

const labels: Record<ProviderState, string> = {
  healthy: 'Healthy', unavailable: 'Unavailable', not_configured: 'Not configured',
  not_checked: 'Not checked', stale: 'Stale',
};

interface CardProps { icon: LucideIcon; label: string; value: string; children?: React.ReactNode; }
function statusTone(value: string) {
  if (['Reachable', 'Connected', 'Healthy', 'Operational'].includes(value)) return 'text-emerald-800 bg-emerald-50';
  if (['Unavailable', 'Unreachable', 'Offline'].includes(value)) return 'text-red-800 bg-red-50';
  if (['Reconnecting', 'Degraded', 'Stale'].includes(value)) return 'text-amber-900 bg-amber-50';
  return 'text-slate-700 bg-slate-100';
}

const StatusCard = ({ icon: Icon, label, value, children }: CardProps) => (
  <div className="surface p-4">
    <div className="flex items-center gap-2 mb-3">
      <Icon className="shrink-0 text-slate-600" size={18} /><h3 className="text-sm font-semibold">{label}</h3>
    </div>
    <span className={'inline-flex rounded-md px-2 py-1 text-[13px] font-semibold ' + statusTone(value)}>{value}</span>
    {children && <div className="empty:hidden text-[13px] text-slate-600 space-y-1 mt-3 leading-relaxed">{children}</div>}
  </div>
);

const ProviderCard = ({ item, missing, ...props }: Pick<CardProps, 'icon' | 'label'> & { item?: Provider; missing: string }) => (
  <StatusCard {...props} value={item ? labels[item.state] || 'Unknown' : missing}>
    {item?.fallback_used && <p>Fallback used</p>}
    {item?.operation === 'startup' && <p>Startup check only</p>}
    {item?.decisions_state && <p>Decisions: {labels[item.decisions_state]}</p>}
    {item?.last_success && <p>Last success {formatDateTime(item.last_success)}{item.last_latency_ms != null && ' (' + item.last_latency_ms + ' ms)'}</p>}
    {item?.last_failure && <p>Last failure {formatDateTime(item.last_failure)}{item.last_failure_category && ' (' + item.last_failure_category + ')'}</p>}
  </StatusCard>
);

const CHANNEL_STATE = {
  configured: 'Configured', disabled: 'Disabled', not_configured: 'Not configured', degraded: 'Degraded',
};

const ChannelCard = ({ channel, health, ...props }: Pick<CardProps, 'icon' | 'label'> & {
  channel: 'voice' | 'sms' | 'telegram'; health: Health | null;
}) => {
  const observed = health?.channel_status?.[channel];
  const legacy = health?.channels?.[channel];
  const value = observed ? CHANNEL_STATE[observed.state] : legacy == null ? 'Unknown' : legacy ? 'Configured' : 'Not configured';
  return (
    <StatusCard {...props} value={value}>
      {observed && observed.pending > 0 && <p>{observed.pending} pending</p>}
      {value === 'Configured' && <p>Live operation unverified</p>}
      {value === 'Degraded' && <p>Check channel processing and delivery outcomes.</p>}
    </StatusCard>
  );
};

export const System = ({ store }: { store: Store }) => {
  const h = store.health;
  const [refreshing, setRefreshing] = useState(false);
  const busy = refreshing || store.systemStatus === 'Checking';
  const missing = busy ? 'Checking' : 'Status unavailable';
  const refresh = async () => {
    setRefreshing(true);
    try { await store.refreshHealth(); } finally { setRefreshing(false); }
  };
  return (
    <div>
      <PageHeader title="System Health" subtitle="Updated every 15 seconds. Provider status reflects recent requests. Channel configuration alone cannot confirm live operation."
        connected={store.connected} action={<button onClick={refresh} disabled={busy} aria-busy={busy} className="secondary">
          <RefreshCw size={16} aria-hidden="true" />{busy ? 'Checking health...' : 'Refresh health'}
        </button>} />
      <section className="mb-6">
        <h2 className="eyebrow mb-3">Infrastructure</h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <StatusCard icon={Server} label="Backend API" value={h ? 'Reachable' : store.systemStatus} />
          <StatusCard icon={Database} label="Database (SQLite)" value={h ? (h.checks.database ? 'Connected' : 'Unreachable') : 'Unknown'} />
          <StatusCard icon={Radio} label="Live event stream (SSE)" value={store.connected ? 'Connected' : 'Reconnecting'} />
        </div>
      </section>
      <section className="mb-6" aria-label="AI providers" aria-busy={busy}>
        <h2 className="eyebrow mb-3">AI providers</h2>
        {!h && !busy && <p role="status" className="text-sm text-slate-700 mb-3">Health data is unavailable. Refresh to check again.</p>}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <ProviderCard missing={missing} icon={Cpu} label="Cerebras" item={h?.providers?.cerebras} />
          <ProviderCard missing={missing} icon={BrainCircuit} label="OpenAI" item={h?.providers?.openai} />
        </div>
      </section>
      <section className="mb-6">
        <h2 className="eyebrow mb-3">Channels</h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <ChannelCard icon={PhoneCall} label="Twilio Voice" channel="voice" health={h} />
          <ChannelCard icon={MessageSquare} label="Twilio SMS" channel="sms" health={h} />
          <ChannelCard icon={MessagesSquare} label="Telegram" channel="telegram" health={h} />
        </div>
      </section>
      <SpeedPanel store={store} />
    </div>
  );
};
