import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  ArrowRight, ChevronRight, HelpCircle, Eraser, FileSearch, History, MessagesSquare,
  Play, Plus, LockKeyhole, X,
} from 'lucide-react';
import { Brand } from '../components/Brand';
import { modeLabels, time, type Mode, type Provider, type Choose } from './api';
import { useInvestigation, type Controller } from './useInvestigation';
import { ImportConversation } from './ImportConversation';
import { HistoryList } from './Details';
import { Workspace } from './Workspace';
import './playground.css';

const modes = [
  { mode: 'interactive', icon: MessagesSquare, detail: 'Write a fictional incoming message and see how the agent responds.' },
  { mode: 'guided', icon: Play, detail: 'Play a fictional conversation one step at a time, or let it run.' },
  { mode: 'imported', icon: FileSearch, detail: 'Paste redacted messages and review each speaker before analysis.' },
] as const;

function ModelStatus({ provider }: { provider: Provider }) {
  const [label, description] = {
    live: ['AI connected', 'The backend can use configured AI providers. Some checks use local rules.'],
    limited: ['Limited AI availability', 'Some responses or assessments may be unavailable. Local checks remain active.'],
    simulated: ['Simulation mode', 'Local provider simulations and application rules are active.'],
  }[provider];
  return <span className={'pg-tag ' + (provider === 'limited' ? 'pg-amber' : 'pg-neutral')} title={description}>{label}</span>;
}

type Modal = 'help' | 'history' | 'reset';

function Dialog({ modal, close, ctrl }: { modal: Modal; close: () => void; ctrl: Controller }) {
  const ref = useRef<HTMLDialogElement>(null);
  const session = ctrl.session!;
  useLayoutEffect(() => {
    const node = ref.current!;
    node.showModal();
    return () => node.close();
  }, []);
  return <dialog ref={ref} aria-labelledby="pg-dialog-title" onCancel={close} className="pg-dialog">
    <header className="flex items-center justify-between mb-4">
      <h2 id="pg-dialog-title" className="text-lg font-bold">
        {{ help: 'How it works', history: 'Session history', reset: 'Clear this session?' }[modal]}
      </h2>
      <button className="pg-icon" aria-label="Close" onClick={close}><X /></button>
    </header>
    {modal === 'help' && <div className="space-y-4 leading-relaxed text-slate-700">
      <p>Try a guided scenario first. Use <b>Next message</b> to inspect each turn. Choose <b>Take control</b> to write your own incoming messages in the same investigation.</p>
      <p>Open <b>Evidence</b> and select a message reference to find where a detail came from. <b>Activity</b> shows the actions the application recorded.</p>
      <p>Choose <b>Finish investigation</b> when you’re ready. Open <b>Report</b> for the findings and available downloads. Findings support review and cannot verify anyone’s identity.</p>
      <p>Use fictional or redacted information only. No external messages or complaints are sent.
        {session.provider === 'simulated' ? ' AI providers are simulated locally.' : ' The backend may use configured AI providers to process messages.'}</p>
      <p className="text-xs">This session allows {session.limits.cases} investigations and {session.limits.messages} incoming messages per case.
        {' '}{session.remaining_attempts} processing attempts remain. Session expires {time(session.expires_at, true)}.</p>
    </div>}
    {modal === 'history' && <HistoryList ctrl={ctrl} close={close} />}
    {modal === 'reset' && <>
      <p>Clear the investigations, messages and reports in this demonstration session? You’ll lose access to them. Download any reports you need first.</p>
      <div className="mt-6 flex gap-3 justify-end">
        <button className="pg-btn" onClick={close}>Cancel</button>
        <button className="pg-btn pg-delete" onClick={() => {
          close(); void ctrl.start(true);
        }}>Clear session</button>
      </div>
    </>}
  </dialog>;
}

function Welcome({ ctrl, choose }: { ctrl: Controller; choose: Choose }) {
  const scenarios = ctrl.session!.scenarios;
  const target = scenarios.find(item => item.id === new URLSearchParams(location.search).get('scenario'));
  const disabled = !!ctrl.busy || ctrl.full || !ctrl.canSend;
  const section = useRef<HTMLElement>(null);
  return <main className="pg-welcome">
    <section className="pg-intro">
      <div>
        <h1 tabIndex={-1}>Investigation Playground</h1>
        <p>Explore how ScamBait AI recognises suspicious messages, checks evidence and responds to people who need help.</p>
      </div>
      {scenarios.length > 0 && <button className="pg-btn pg-primary" disabled={disabled}
        onClick={() => choose('guided', target?.id ?? scenarios[0].id, !target)}><Play />{target ? 'Start: ' + target.title : 'Try a sample investigation'}</button>}
    </section>
    <div className="grid gap-3 md:grid-cols-3 mt-6 mb-8">
      {modes.map(({ mode, icon: Icon, detail }) => <button key={mode} className="pg-card" disabled={disabled}
        onClick={() => {
          if (mode === 'guided') {
            section.current?.focus();
            section.current?.scrollIntoView({ block: 'start' });
          } else choose(mode);
        }}>
        <span className="pg-emblem"><Icon /></span>
        <strong>{modeLabels[mode]}<ArrowRight /></strong>
        <span className="pg-copy">{detail}</span>
      </button>)}
    </div>
    <section ref={section} tabIndex={-1} className="pg-catalogue" aria-label="Guided scenarios">
      <h2 className="text-xl font-bold tracking-tight">Choose a guided scenario</h2>
      <p className="pg-copy mt-1 mb-4">Start paused and step through each message at your own pace.</p>
      <div className="pg-scenarios">
        {scenarios.map((s, index) => <button className="pg-scenario" key={s.id} disabled={disabled}
          onClick={() => choose('guided', s.id)}>
          <span className="pg-index">{String(index + 1).padStart(2, '0')}</span>
          <span className="min-w-0 flex-1">
            <strong>{s.title}</strong>
            <span className="pg-copy block my-1">{s.description}</span>
            <span className="text-xs font-medium text-blue-800">{s.steps} messages</span>
          </span>
          <ChevronRight />
        </button>)}
      </div>
      {!scenarios.length && <p className="pg-copy">No scenarios are available. <button className="pg-link" onClick={ctrl.refresh}>Retry</button></p>}
    </section>
  </main>;
}

export function Playground() {
  const ctrl = useInvestigation();
  const { session, snapshot, busy, failure, stale } = ctrl;
  const [modal, setModal] = useState<Modal>();
  const [importing, setImporting] = useState(false);
  useEffect(() => {
    if (!session || busy === 'reset') {
      setImporting(false);
      setModal(undefined);
    }
  }, [session, busy]);
  useEffect(() => { document.title = 'Investigation Playground · ScamBait AI'; }, []);
  const view = snapshot?.case.id || (importing ? 'import' : 'welcome');
  const lastView = useRef(view);
  useLayoutEffect(() => {
    // Move keyboard focus only when the view changes, never on a live refresh.
    if (view === lastView.current || !session || busy === 'reset' || (ctrl.selected && !snapshot)) return;
    lastView.current = view;
    window.scrollTo(0, 0);
    document.querySelector<HTMLElement>('.pg main h1')?.focus({ preventScroll: true });
  }, [view, session, busy, ctrl.selected, snapshot]);
  const choose: Choose = (mode, scenario, play) => {
    if (busy) return;
    setImporting(mode === 'imported');
    if (!mode || mode === 'imported') ctrl.open();
    else void ctrl.send({ type: 'cases', mode, scenario }, () => ctrl.setRunning(!!play));
  };
  const show = (target: Modal) => { ctrl.setRunning(false); setModal(target); };
  const workspace = !!snapshot && !importing;
  const limit = session && (!ctrl.canSend || (ctrl.full && !workspace));
  return <div className={'pg' + (workspace ? ' pg-active' : '')}>
    <header className="pg-top">
      <div className="pg-top-inner">
        <Brand />
        <div className="pg-flags">
          <span className="pg-tag pg-demo">Synthetic demo</span>
          {session && <ModelStatus provider={snapshot?.provider || session.provider} />}
        </div>
        {session && <nav className="pg-actions" aria-label="Session controls">
          {(workspace || importing || ctrl.selected) && <button className="pg-btn" disabled={!!busy}
            onClick={() => choose()}><Plus />New investigation</button>}
          <button className="pg-icon" title="Session history" aria-label="Session history" onClick={() => show('history')}><History /><span className="hidden lg:inline text-xs">History</span></button>
          <button className="pg-icon" title="How it works" aria-label="How it works" onClick={() => show('help')}><HelpCircle /><span className="hidden lg:inline text-xs">How it works</span></button>
          <button className="pg-icon" title="Reset session" aria-label="Reset session" disabled={busy === 'reset'}
            onClick={() => show('reset')}><Eraser /><span className="hidden lg:inline text-xs">Reset</span></button>
        </nav>}
      </div>
    </header>
    <div className="pg-alerts">
      <p className="pg-privacy"><LockKeyhole aria-hidden="true" />Use fictional or redacted information. Never share passwords or OTPs. AI findings support review. No complaints are filed.</p>
      {session && ctrl.connected === false && <p role="status" className="pg-banner">Live updates disconnected. Reconnecting… <button className="pg-link" onClick={ctrl.refresh}>Refresh</button></p>}
      {stale && <p role="alert" className="pg-banner">Updates may be delayed. <button className="pg-link" onClick={ctrl.refresh}>Reconnect</button></p>}
      {limit && <p role="status" className="pg-banner">{!ctrl.canSend ? 'The processing limit has been reached.' : 'This session is full.'} You can still open session history.</p>}
      {failure && <div className="pg-banner" role="alert">{failure.message}{' '}
        {failure.retry && <button className="pg-link" onClick={failure.retry} disabled={!!busy}>Retry</button>}
        {!session && !failure.retry && <button className="pg-link" onClick={() => void ctrl.start()}>Start new session</button>}
        {session && <button className="pg-link ml-3" onClick={ctrl.dismiss}>Dismiss</button>}
      </div>}
      {busy === 'cases' && <p role="status" className="pg-banner">Starting investigation…</p>}
    </div>
    {session && modal && <Dialog ctrl={ctrl} modal={modal} close={() => setModal(undefined)} />}
    {busy === 'reset' || !session || (ctrl.selected && !snapshot)
      ? !failure && <p className="p-8 text-center" role="status">{busy === 'reset' ? 'Clearing session…' : stale ? 'Waiting for connection' : 'Loading investigation…'}</p>
      : importing && !snapshot
        ? <ImportConversation ctrl={ctrl} close={() => setImporting(false)} />
        : snapshot
          ? <Workspace key={snapshot.case.id} ctrl={ctrl} choose={choose} />
          : <Welcome ctrl={ctrl} choose={choose} />}
  </div>;
}
