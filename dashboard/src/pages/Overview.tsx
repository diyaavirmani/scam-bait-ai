import { useMemo } from 'react';
import type { Store } from '../lib/store';
import { isGrounded, isLead } from '../lib/utils';
import { PageHeader, Panel } from '../components/Layout';
import { StatsHeader } from '../components/StatsHeader';
import { ScamVolumeChart } from '../components/ScamVolumeChart';
import { IntelCard } from '../components/IntelCard';
import { LiveFeed, type FeedMsg } from '../components/LiveFeed';

export const Overview = ({ store }: { store: Store }) => {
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
  }, [store.scammerTimes]);
  const feed: FeedMsg[] = useMemo(
    () => store.feed.map(m => {
      const c = store.rows[m.case_id];
      return c ? { ...m, verdict: c.verdict, fraud_assessment: c.fraud_assessment,
        review_status: c.review_status, victim_report: c.victim_report } : m;
    }),
    [store.feed, store.rows],
  );
  // identifiers the sender wrote in confirmed scam cases; model-only suggestions are on the Intelligence page
  const intel = useMemo(() => Object.entries(store.intelByCase)
    .filter(([id]) => store.rows[id] && isLead(store.rows[id], 'confirmed'))
    .flatMap(([, list]) => list.filter(isGrounded))
    .sort((a, b) => (a.first_seen || '').localeCompare(b.first_seen || '')), [store.intelByCase, store.rows]);

  return (
    <div className="space-y-6">
      <PageHeader title="Dashboard Overview" subtitle="Detection, engagement and evidence across every case. Hover a figure for its definition." connected={store.connected} />
      <StatsHeader snapshot={store.snapshot} />
      <div className="grid grid-cols-12 gap-6">
        <Panel title="Message Volume" className="col-span-12 lg:col-span-8">
          <ScamVolumeChart data={chart} />
        </Panel>
        <Panel title="Latest Identifiers" right={<span className="text-xs text-slate-400">confirmed scams, written by the sender</span>} className="col-span-12 lg:col-span-4">
          <IntelCard items={intel} max={8} />
        </Panel>
        <Panel title="Live Feed" right={<span className="text-xs text-slate-400 font-mono">Real-time</span>} className="col-span-12 h-[420px] flex flex-col">
          <div className="flex-1 overflow-hidden"><LiveFeed messages={feed} /></div>
        </Panel>
      </div>
    </div>
  );
};
