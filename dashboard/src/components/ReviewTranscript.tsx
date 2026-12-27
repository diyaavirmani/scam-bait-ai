import { useLayoutEffect, useRef, useState } from 'react';
import type { CaseData } from '../lib/types';
import { personaMeta } from '../lib/utils';
import { LiveFeed } from './LiveFeed';
import { Notice, Panel } from './Layout';

export const ReviewTranscript = ({ cd, message, loading }: {
  cd: CaseData; message: string | null; loading: boolean;
}) => {
  const region = useRef<HTMLDivElement>(null);
  const [highlight, setHighlight] = useState(false);
  const [seen, setSeen] = useState(cd.messages.length);
  const target = message && /^[1-9]\d*$/.test(message) ? Number(message) : null;
  const selected = cd.messages.find(m => m.case_id === cd.case.id && m.id === target)?.id ?? null;
  const sources = new Set((cd.evidence_records || []).flatMap(r => r.sources.map(s => s.message_id)));
  // Scroll only when the selection resolves. Live updates must leave a reviewer in place.
  useLayoutEffect(() => {
    if (selected === null) return;
    const el = region.current?.querySelector<HTMLElement>('[data-message-id="' + selected + '"]');
    if (!el) return;
    el.focus({ preventScroll: true });
    el.scrollIntoView({ block: 'center' });
    setHighlight(true);
    const timer = window.setTimeout(() => setHighlight(false), 3000);
    return () => window.clearTimeout(timer);
  }, [selected]);
  const meta = personaMeta(cd);
  const messages = cd.messages.map(m => ({ ...m, channel: cd.case.channel, fraud_assessment: cd.case.fraud_assessment,
    victim_report: cd.case.victim_report, review_status: cd.case.review_status, verdict: cd.case.verdict,
    meta: meta[m.id] }));
  const latest = () => {
    region.current?.querySelector<HTMLElement>('[data-message-id]:last-child')?.scrollIntoView({ block: 'nearest' });
    setSeen(messages.length);
  };
  return (
    <Panel id="case-transcript" title="Transcript" right={<span className="text-xs text-slate-500">{messages.length} messages</span>}>
      {message !== null && !loading && selected === null && (
        <Notice tone="warn">The linked message is unavailable in this case. Check the evidence reference.</Notice>
      )}
      {!!cd.case.imported && <Notice tone="info">Imported transcript. Sender roles and times were supplied with the transcript.</Notice>}
      <div className={messages.length ? 'h-80 sm:h-96' : ''} ref={region} role="region" aria-label="Conversation transcript">
        <LiveFeed messages={messages} empty="No messages yet" review={{ selected, highlight, evidence: sources }} />
      </div>
      {messages.length > seen && (
        <button className="text-sm text-blue-700 mt-3 underline" onClick={latest}>View new messages</button>
      )}
    </Panel>
  );
};
