import { channelLabels } from '../lib/channels';
import { useMemo, useState, useEffect } from 'react';
import type { Store } from '../lib/store';
import { isGrounded, isLead } from '../lib/utils';
import { PageHeader, Panel } from '../components/Layout';
import { Assessments, Definitions, Engagement, StatsHeader } from '../components/StatsHeader';
import { ScamVolumeChart } from '../components/ScamVolumeChart';
import { IntelCard } from '../components/IntelCard';
import { LiveFeed, type FeedMsg } from '../components/LiveFeed';

export const Overview = ({ store }: { store: Store }) => {
  const [minute, setMinute] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setMinute(n => n + 1), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  const chart = useMemo(() => {
    const now = Date.now();
    const buckets = Array.from({ length: 60 }, (_, i) => {
      const t = new Date(now - (59 - i) * 60000);
      return { name: t.toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false }), messages: 0 };
    });
    for (const ts of store.scammerTimes) {
      const age = Math.floor((now - new Date(ts).getTime()) / 60000);
      if (age >= 0 && age < 60) buckets[59 - age].messages += 1;
    }
    return buckets;
  }, [store.scammerTimes, minute]);
  const feed: FeedMsg[] = useMemo(
    () => store.feed.map(m => {
      const c = store.rows[m.case_id];
      return c ? { ...m, channel: c.channel, verdict: c.verdict, fraud_assessment: c.fraud_assessment,
        review_status: c.review_status, victim_report: c.victim_report } : m;
    }),
    [store.feed, store.rows],
  );
  // identifiers the sender wrote in confirmed scam cases; model-only suggestions are on the Intelligence page
  const liveOnly = store.snapshot?.live_only;
  const intel = useMemo(() => Object.entries(store.intelByCase)
    .filter(([id]) => store.rows[id] && !(liveOnly && store.rows[id].synthetic) && isLead(store.rows[id], 'confirmed'))
    .flatMap(([, list]) => list.filter(isGrounded)), [store.intelByCase, store.rows, liveOnly]);

  const snapshot = store.snapshot;
  const channels = snapshot?.totals.channel_counts;
  return (
    <div className="space-y-4">
      <PageHeader title="Dashboard Overview" subtitle={liveOnly ? "Counts and charts exclude synthetic cases. The activity feed includes fictional practice." : "Monitor incoming messages, case assessments and evidence across all channels."} connected={store.connected} />
      <StatsHeader snapshot={snapshot} />
      <div className="grid gap-4 xl:grid-cols-[1.3fr_1fr]">
        {snapshot && <Panel title="Message Volume">
          <ScamVolumeChart data={chart} />
          {channels && <div className="mt-2 pt-3 border-t flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600">
            <b>Investigations by channel</b>
            <span>Twilio Voice {channels.call ?? 0}</span><span>Twilio SMS {channels.sms ?? 0}</span>
            <span>{channelLabels.telegram} {channels.telegram ?? 0}</span><span>HTTP API {channels.api ?? 0}</span>
          </div>}
        </Panel>}
        {snapshot && <Assessments snapshot={snapshot} />}
      </div>
      {snapshot && <Engagement snapshot={snapshot} />}
      <div className="grid gap-4 md:grid-cols-[1.3fr_1fr]">
        <Panel title="Live Feed" className="h-[400px] flex flex-col"
          right={<span className="text-xs text-slate-600">{store.connected ? 'Latest messages' : 'Updates paused'}</span>}>
          <div className="flex-1 min-h-0"><LiveFeed messages={feed} /></div>
        </Panel>
        <Panel title="Latest Identifiers">
          <p className="text-[13px] text-slate-600 mb-3">Written by the sender in confirmed scams.</p>
          <IntelCard items={intel} max={8} />
        </Panel>
      </div>
      {snapshot && <Definitions snapshot={snapshot} />}
    </div>
  );
};
