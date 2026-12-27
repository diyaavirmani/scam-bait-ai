import { ReviewControls } from '../components/ReviewControls';
import { Related } from '../components/Related';
import { Participant } from '../components/Participant';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Activity, FileText, ListChecks, MessagesSquare, Play, FileSearch } from 'lucide-react';
import { modeLabels, time, words, type Snapshot, type Choose } from './api';
import { KIND_LABEL, ROLE_LABEL } from '../lib/utils';
import { Conversation } from './Conversation';
import { HistoryList, Assessment } from './Details';
import { Report } from './Report';
import type { Controller } from './useInvestigation';

const tabs = [
  { id: 'chat', label: 'Chat' }, { id: 'evidence', label: 'Evidence' },
  { id: 'activity', label: 'Activity' }, { id: 'report', label: 'Report' },
] as const;
type Tab = (typeof tabs)[number]['id'];

const labels: Record<string, string> = {
  observed: 'Observed in message', normalised: 'Normalised', corrected: 'Corrected',
  supported_by_transcript: 'Supported by transcript', human_reviewed: 'Reviewed',
  unverified: 'Unverified suggestion', rejected: 'Rejected',
};

type Jump = (id: number) => void;

function EvidenceList({ data, jump, ctrl }: { data: Snapshot; jump: Jump; ctrl: Controller }) {
  const known = new Set(data.messages.map(m => m.id));
  return <section aria-label="Evidence">
    <h2 className="pg-heading"><ListChecks />Evidence <span className="pg-counter">{data.evidence.length}</span></h2>
    {!data.evidence.length && <p className="pg-copy">{data.case.victim_report
      ? 'Assistance keeps reported details separate from suspect evidence.'
      : 'No details extracted yet. Supporting messages will be linked here.'}</p>}
    {data.evidence.map((item, i) => {
      const ids = [...new Set([item.message_id, ...item.sources?.map(s => s.message_id) || []])]
        .filter((id): id is number => id != null && known.has(id));
      const superseded = item.superseded_by != null;
      return <article key={i} className="pg-evidence">
        <span className="pg-overline">{KIND_LABEL[item.kind] || words(item.kind)}</span>
        <p className={'font-semibold text-base my-1 ' + (superseded ? 'line-through text-slate-500' : '')}>{item.value}</p>
        <p className="pg-copy">{superseded ? 'Superseded' : labels[item.category] || words(item.category)}
          {item.role && item.role !== 'unspecified' && ' · ' + (ROLE_LABEL[item.role] || words(item.role))}
        </p>
        {ids.length ? <div className="flex flex-wrap gap-2 mt-1">
          {ids.map(id => <button className="pg-link" key={id} onClick={() => jump(id)}>Message {id}</button>)}
        </div> : <p className="pg-copy">No linked message available.</p>}
        {item.item_id && <ReviewControls disabled={!!ctrl.busy || ctrl.stale || ctrl.running}
          supported={!!item.confirmable} transcriptionOnly={item.transcription_only} decision={item.decision}
          options={data.evidence.filter(other => other.kind === item.kind && other.item_id && other.item_id !== item.item_id &&
            other.confirmable && other.category !== 'rejected').map(other => ({value: String(other.item_id), label: other.value + ' · Message ' + other.message_id}))}
          save={(decision, replacement) => void ctrl.send({ type: 'review', item_id: item.item_id!,
            expected_revision: item.revision ?? 0, decision, replacement_id: replacement ? Number(replacement) : undefined })} />}
        {!!item.reviews?.length && <details className="mt-2"><summary>Review history ({item.reviews.length})</summary>
          {item.reviews.map((review, index) => <p key={index}>{review.decision === 'confirmed' && item.transcription_only ? 'Wording confirmed' : words(review.decision)} · {time(review.at, true)}</p>)}
        </details>}
      </article>;
    })}
  </section>;
}

function Timeline({ data, jump }: { data: Snapshot; jump: Jump }) {
  const events = [...new Map(data.activity.map(e => [e.id, e])).values()].sort((a, b) => a.id - b.id);
  return <section>
    <h2 className="pg-heading"><Activity />Agent activity</h2>
    {!events.length && <p className="pg-copy">No recorded activity yet.</p>}
    <ol className="pg-timeline">
      {events.map(e => <li key={e.id}>
        <time>{time(e.ts)}</time>
        <p>{e.label}</p>
        {e.message_id != null && data.messages.some(m => m.id === e.message_id) &&
          <button className="pg-link" onClick={() => jump(e.message_id!)}>Message {e.message_id}</button>}
      </li>)}
    </ol>
  </section>;
}

function Sidebar({ ctrl, choose }: { ctrl: Controller; choose: Choose }) {
  const disabled = !!ctrl.busy || ctrl.full || !ctrl.canSend;
  return <aside className="pg-sidebar">
    <p className="pg-overline">Investigation modes</p>
    <div className="mt-2 mb-5">
      {([['interactive', MessagesSquare], ['guided', Play], ['imported', FileSearch]] as const).map(([mode, Icon]) =>
        <button type="button" key={mode} className="pg-mode" disabled={disabled}
          aria-current={ctrl.snapshot!.case.mode === mode ? 'page' : undefined}
          onClick={() => mode === 'guided' ? choose() : choose(mode)}><Icon />{modeLabels[mode]}</button>)}
    </div>
    <p className="pg-overline border-t pt-4">Guided scenarios</p>
    <div className="mt-2 mb-5">
      {ctrl.session!.scenarios.map(s => <button className="pg-row" key={s.id} disabled={disabled}
        aria-current={s.id === ctrl.scenario?.id ? 'page' : undefined} onClick={() => choose('guided', s.id)}>
        {s.title}
      </button>)}
    </div>
    <p className="pg-overline border-t pt-4 mb-2">Session history</p>
    <HistoryList ctrl={ctrl} />
  </aside>;
}

export function Workspace({ ctrl, choose }: { ctrl: Controller; choose: Choose }) {
  const [tab, setTab] = useState<Tab>('chat');
  const [mobile, setMobile] = useState(() => window.matchMedia('(max-width: 899px)').matches);
  useEffect(() => {
    const query = window.matchMedia('(max-width: 899px)');
    const change = () => setMobile(query.matches);
    query.addEventListener('change', change);
    return () => query.removeEventListener('change', change);
  }, []);
  const activeTab = !mobile && tab === 'chat' ? 'evidence' : tab;
  const [focus, setFocus] = useState<{ id: number }>();
  const panel = useRef<HTMLElement>(null);
  // On mobile the previous panel can be display:none. Reset after React reveals the new one.
  useLayoutEffect(() => {
    if (panel.current && activeTab !== 'chat') panel.current.scrollTop = 0;
  }, [activeTab]);
  const data = ctrl.snapshot!;
  const origin = useRef<HTMLElement | null>(null);
  const jump = (id: number) => {
    origin.current = document.activeElement instanceof HTMLButtonElement ? document.activeElement : null;
    setFocus({ id });
    setTab('chat');
  };
  const select = (id: Tab) => {
    setFocus(undefined);
    if (panel.current && id === activeTab) panel.current.scrollTop = 0;
    setTab(id);
  };
  const moveTo = (id: Tab) => {
    select(id);
    requestAnimationFrame(() => {
      const target = id === 'chat' ? document.querySelector<HTMLElement>('.pg-chat h1')
        : id === 'evidence' && origin.current?.isConnected ? origin.current : panel.current;
      target?.focus();
    });
  };
  return <main className={'pg-workspace pg-tab-' + tab}>
    <Sidebar ctrl={ctrl} choose={choose} />
    <nav className="pg-tabs" aria-label="Investigation panels">
      {tabs.map(({ id, label }) => <button key={id} onClick={() => select(id)} aria-pressed={activeTab === id}>
        {label}{id === 'evidence' && data.evidence.length > 0 && <span aria-hidden="true" className="pg-counter">{data.evidence.length}</span>}
      </button>)}
    </nav>
    <section className="pg-chat" aria-label="Investigation conversation">
      <Conversation ctrl={ctrl} choose={choose} focus={focus}
        evidence={() => moveTo('evidence')} report={() => moveTo('report')} />
    </section>
    <aside className="pg-findings" aria-label="Investigation findings" ref={panel} tabIndex={0}>
      {tab !== 'report' && <Assessment data={data} />}
      {activeTab !== 'activity' && activeTab !== 'report' && <Participant data={data} jump={jump} />}
      {(tab === 'evidence' || tab === 'chat') && <EvidenceList data={data} jump={jump} ctrl={ctrl} />}
      {tab === 'evidence' || tab === 'chat' ? <Related rows={data.related || []} jump={jump} open={ctrl.open} /> : null}
      {tab === 'activity' && <Timeline data={data} jump={jump} />}
      {tab === 'report' && <Report ctrl={ctrl} back={() => moveTo('chat')} choose={choose} />}
      {tab !== 'report' && ctrl.closed &&
        <button className="pg-link mt-5" onClick={() => moveTo('report')}><FileText />Report · {words(data.report_state.status)}</button>}
    </aside>
  </main>;
}
