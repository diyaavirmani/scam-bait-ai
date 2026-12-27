import { channelLabels } from '../lib/channels';
import { useEffect, useState } from 'react';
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

const operations: Record<string, string> = {
  flag: 'Detection', persona: 'Persona', moderation: 'Moderation', report: 'Report',
  report_fallback: 'Report fallback', extract: 'Extraction', call_batch: 'Call analysis',
};
const ProviderCard = ({ item, missing, ...props }: Pick<CardProps, 'icon' | 'label'> & { item?: Provider; missing: string }) => (
  <StatusCard {...props} value={item?.inference_state === 'degraded' ? 'Degraded' :
    item?.inference_state === 'not_checked' ? 'Inference untested' : item ? labels[item.inference_state || item.state] || 'Unknown' : missing}>
    {item?.catalog_state && <p>Catalogue {labels[item.catalog_state].toLowerCase()}{item.models_listed && ' · Models listed at startup'}</p>}
    {Object.entries(item?.operations || {}).map(([op, data]) => operations[op] &&
      (['flag', 'persona'].includes(op) || data.observed_at) &&
      <p key={op}>{operations[op]}: {labels[data.state]}{data.error && ' (' + data.error + ')'}</p>)}
    {item?.fallback_used && <p>Fallback used</p>}
    {item?.operation === 'startup' && <p>Startup check only</p>}
    {item?.decisions_state && <p>Decisions: {labels[item.decisions_state]}</p>}
    {item?.last_success && <p>Last successful request {formatDateTime(item.last_success)}{item.last_latency_ms != null && ' (' + item.last_latency_ms + ' ms)'}</p>}
    {item?.last_failure && <p>Last failure {formatDateTime(item.last_failure)}{item.last_failure_category && ' (' + item.last_failure_category + ')'}</p>}
  </StatusCard>
);

const CHANNEL_STATE = {
  awaiting_first_event: 'Awaiting interaction', verified: 'Verified', stale: 'Stale',
  configured: 'Configured', disabled: 'Disabled', not_configured: 'Not configured', degraded: 'Degraded',
};

interface Diagnostics {
  voice: { voice_published: boolean; publication_enabled: boolean; voice_enabled: boolean;
    voice_configured: boolean; demo_caller_configured: boolean; demo_caller_valid: boolean;
    practice_available: boolean; consent_enabled: boolean; transport: string };
  telegram_registration?: { state: string; pending?: number; recent_error?: boolean; identity_confirmed: boolean;
    accepts_messages?: boolean; checked_at: string };
  channel_status: Record<string, { last_success?: string; last_failure?: string; last_activity?: string;
    interaction_completed: boolean; failure_category?: string; events: Record<string, string> }>;
}

const ChannelCard = ({ channel, health, diagnostics, ...props }: Pick<CardProps, 'icon' | 'label'> & {
  channel: 'voice' | 'telegram'; health: Health | null; diagnostics?: Diagnostics;
}) => {
  const detail = diagnostics?.channel_status[channel];
  const voice = channel === 'voice' && diagnostics?.voice;
  const bot = channel === 'telegram' && diagnostics?.telegram_registration;
  const observed = health?.channel_status?.[channel];
  const legacy = health?.channels?.[channel];
  const value = observed ? CHANNEL_STATE[observed.state] : legacy == null ? 'Unknown' : legacy ? 'Configured' : 'Not configured';
  return (
    <StatusCard {...props} value={value}>
      {voice && <>
        <p>{voice.transport === 'gather' ? 'Speech turns' : 'Media Streams'} · {!voice.voice_enabled ? 'Disabled' :
          !voice.voice_configured ? 'Incomplete configuration' : voice.voice_published ? 'Published' :
          voice.publication_enabled ? 'Publication blocked' : 'Publication disabled'}</p>
        <p>Consent {voice.consent_enabled ? 'enabled' : 'disabled'} · Practice {voice.practice_available ? 'available' :
          !voice.demo_caller_configured ? 'caller not set' : !voice.demo_caller_valid ? 'caller invalid' : 'unavailable'}</p>
      </>}
      {bot && <>
        <p>Webhook {bot.state} · Bot identity {bot.identity_confirmed ? 'confirmed' : 'unconfirmed'}</p>
        <p>Checked {formatDateTime(bot.checked_at)}{bot.pending != null && ' · ' + bot.pending + ' queued'}</p>
        {bot.accepts_messages === false && <p>Text updates disabled</p>}
        {bot.recent_error && <p>Recent webhook delivery error</p>}
      </>}
      {detail && <>
        <p>{detail.interaction_completed ? 'Last complete exchange ' + formatDateTime(detail.last_success!) : 'No complete exchange observed since startup'}</p>
        {detail.last_activity && <p>Last activity {formatDateTime(detail.last_activity)}</p>}
        {detail.last_failure && <p>Last failure {formatDateTime(detail.last_failure)} ({detail.failure_category})</p>}
        {Object.keys(detail.events).length > 0 && <details><summary className="cursor-pointer py-2">Observed events</summary>
          {Object.entries(detail.events).map(([event, at]) => <p key={event}>{event.replace(/_/g, ' ')} · {formatDateTime(at)}</p>)}
        </details>}
      </>}
      {observed && observed.pending > 0 && <p>{observed.pending} pending</p>}
      {value === 'Configured' && <p>Live operation unverified</p>}
      {value === 'Degraded' && <p>Check channel processing and delivery outcomes.</p>}
    </StatusCard>
  );
};

export const System = ({ store }: { store: Store }) => {
  const h = store.health;
  const [diagnostics, setDiagnostics] = useState<Diagnostics>();
  const [error, setError] = useState(false);
  useEffect(() => {
    if (!h?.dashboard_auth) { setDiagnostics(undefined); return; }
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 8500);
    let active = true;
    fetch('/health/diagnostics', { cache: 'no-store', signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (!data.channel_status || !data.voice) throw new Error();
        if (active) { setDiagnostics(data); setError(false); }
      })
      .catch(() => { if (active) { setDiagnostics(undefined); setError(true); } })
      .finally(() => window.clearTimeout(timeout));
    return () => { active = false; controller.abort(); window.clearTimeout(timeout); };
  }, [h]);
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
        {h?.dashboard_auth && !diagnostics && <p role="status" className="mb-3 text-sm">{error ? 'Diagnostics unavailable. Refresh to retry.' : 'Checking channel details...'}</p>}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <ChannelCard icon={PhoneCall} label="Twilio Voice" channel="voice" health={h} diagnostics={diagnostics} />
          <ChannelCard icon={MessagesSquare} label={channelLabels.telegram} channel="telegram" health={h} diagnostics={diagnostics} />
          {(h?.channel_status?.sms?.state === 'degraded' || !!h?.channel_status?.sms?.pending) &&
            <StatusCard icon={MessageSquare} label="Twilio SMS" value="Legacy delivery issue">
              <p>{h?.channel_status?.sms?.pending} pending</p>
            </StatusCard>}
        </div>
      </section>
      <SpeedPanel store={store} />
    </div>
  );
};
