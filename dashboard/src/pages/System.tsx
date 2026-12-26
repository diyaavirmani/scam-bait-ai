import { Database, Cpu, BrainCircuit, Radio, Server, PhoneCall, MessagesSquare, MessageSquare, type LucideIcon } from 'lucide-react';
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
const StatusCard = ({ icon: Icon, label, value, children }: CardProps) => (
  <div className="bg-white rounded-[24px] p-5 shadow-soft border border-slate-200 min-w-0">
    <div className="flex items-center gap-2 mb-3 text-slate-600">
      <Icon size={20} /><p className="text-sm font-medium">{label}</p>
    </div>
    <h3 className="text-lg font-bold text-charcoal break-words">{value}</h3>
    {children && <div className="text-xs text-slate-600 space-y-1 mt-3 pt-3 border-t border-slate-100">{children}</div>}
  </div>
);

const ProviderCard = ({ item, ...props }: Pick<CardProps, 'icon' | 'label'> & { item?: Provider }) => (
  <StatusCard {...props} value={item ? labels[item.state] || 'Unknown' : 'Unknown'}>
    {item?.fallback_used && <p>Fallback used</p>}
    {item?.operation === 'startup' && <p>Startup check only</p>}
    {item?.decisions_state && <p>Decisions: {labels[item.decisions_state]}</p>}
    {item?.last_success && <p>Last success {formatDateTime(item.last_success)} ({item.last_latency_ms} ms)</p>}
    {item?.last_failure && <p>Last failure {formatDateTime(item.last_failure)} ({item.last_failure_category})</p>}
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
  return (
    <div>
      <PageHeader title="System Health" subtitle="Updated every 15 seconds. Provider status comes from recent requests. Channel configuration alone cannot confirm live operation." connected={store.connected} />
      <button onClick={store.refreshHealth} className="mb-4 px-3 py-2 rounded-lg text-sm font-semibold border bg-white text-blue-700">
        Refresh health
      </button>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 mb-8">
        <StatusCard icon={Server} label="Backend API" value={h ? 'Reachable' : store.systemStatus} />
        <StatusCard icon={Database} label="Database (SQLite)" value={h ? (h.checks.database ? 'Connected' : 'Unreachable') : 'Unknown'} />
        <StatusCard icon={Radio} label="Live event stream (SSE)" value={store.connected ? 'Connected' : 'Reconnecting'} />
        <ChannelCard icon={PhoneCall} label="Twilio Voice" channel="voice" health={h} />
        <ProviderCard icon={Cpu} label="Cerebras" item={h?.providers?.cerebras} />
        <ProviderCard icon={BrainCircuit} label="OpenAI" item={h?.providers?.openai} />
        <ChannelCard icon={MessageSquare} label="Twilio SMS" channel="sms" health={h} />
        <ChannelCard icon={MessagesSquare} label="Telegram" channel="telegram" health={h} />
      </div>
      <SpeedPanel store={store} />
    </div>
  );
};
