import { useLayoutEffect, useRef, useState } from 'react';
import { ArrowDown, CheckCircle2, FileText, MessagesSquare, Pause, Play, RotateCcw, Send, StepForward } from 'lucide-react';
import { type Choose, time, words, type Observation } from './api';
import type { Controller } from './useInvestigation';

interface ConversationProps {
  ctrl: Controller;
  choose: Choose;
  focus?: { id: number };
  evidence: () => void;
  report: () => void;
}

function Composer({ ctrl }: { ctrl: Controller }) {
  const [text, setText] = useState('');
  const box = useRef<HTMLTextAreaElement>(null);
  const limit = ctrl.snapshot!.case.turns >= ctrl.session!.limits.messages;
  const disabled = !!ctrl.busy || ctrl.stale || !ctrl.canSend || limit;
  const submit = () => {
    if (disabled || !text.trim()) return;
    const sent = text;
    void ctrl.send({ type: 'messages', text: sent.trim() }, () => {
      setText(previous => previous === sent ? '' : previous);
      box.current?.focus();
    });
  };
  if (limit) return <p className="pg-banner">Message limit reached. Finish the investigation to prepare a report.</p>;
  return <form className="pg-composer" onSubmit={e => { e.preventDefault(); submit(); }}>
    <label className="sr-only" htmlFor="pg-message">Fictional incoming message</label>
    <div className="pg-entry">
      <textarea ref={box} id="pg-message" rows={2} maxLength={4000} value={text}
        placeholder="Write a fictional incoming message…" onChange={e => setText(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }} />
      <button className="pg-btn pg-primary" disabled={!text.trim() || disabled} aria-label="Send message">
        <Send /><span className="hidden sm:inline">Send</span>
      </button>
    </div>
    <div className="flex gap-2 flex-wrap mt-2 text-xs text-slate-600">
      {!text && !ctrl.snapshot!.messages.length && <button type="button" className="pg-link"
        onClick={() => { setText('I got a job offer asking for a ₹2,500 deposit. Is it genuine?'); box.current?.focus(); }}>
        Use example
      </button>}
      <span className="hidden md:inline">Enter to send · Shift + Enter for a new line</span>
      <span className="ml-auto">{text.length.toLocaleString()} / 4,000</span>
    </div>
  </form>;
}

function Playback({ ctrl, choose }: Pick<ConversationProps, 'ctrl' | 'choose'>) {
  const { snapshot, running, setRunning, scenario, busy, canSend, stale } = ctrl;
  const step = snapshot!.case.step;
  const blocked = !!busy || !canSend || stale || !scenario || step >= scenario.steps;
  const manual = () => { setRunning(false); ctrl.setManual(true); };
  return <section className="pg-playback" aria-label="Guided playback">
    {scenario ? <>
      <div className="flex items-center gap-3">
        <span className="text-xs font-semibold text-slate-600">Message {step} of {scenario.steps}</span>
        <progress value={step} max={scenario.steps} aria-label="Scenario messages played" className="flex-1 min-w-0 h-2" />
      </div>
      <div className="flex flex-wrap gap-2 my-3">
        <button className="pg-btn pg-primary" disabled={!running && blocked} onClick={() => setRunning(!running)}>
          {running ? <><Pause />Pause</> : <><Play />{step ? 'Resume' : 'Start'}</>}
        </button>
        <button className="pg-btn" disabled={running || blocked}
          onClick={() => ctrl.send({ type: 'next', step })}><StepForward />Next message</button>
        <button className="pg-btn" onClick={manual}>Take control</button>
      </div>
      <div className="flex gap-4 flex-wrap">
        <button className="pg-link" disabled={!!busy || ctrl.full || !canSend}
          onClick={() => choose('guided', scenario.id)}><RotateCcw />Restart scenario</button>
        <button className="pg-link" disabled={!!busy} onClick={() => { setRunning(false); void ctrl.send({ type: 'finish' }); }}>
          Stop simulation
        </button>
      </div>
    </> : <div role="alert">This scenario is unavailable. <button className="pg-link" onClick={manual}>Take control</button></div>}
  </section>;
}

function messageLabel(message: Observation, imported: boolean) {
  if (imported) return message.role === 'sender' ? 'Imported sender' : 'Imported recipient';
  if (message.role === 'sender') return 'Simulated sender';
  const source = message.provenance;
  if (source === 'guidance' || source === 'assistance') return 'Safety guidance';
  if (source === 'clarification') return 'Clarification';
  return 'ScamBait AI';
}

export function Conversation({ ctrl, choose, focus, evidence, report }: ConversationProps) {
  const { scenario, snapshot, busy, closed, manual } = ctrl;
  const { case: c, messages } = snapshot!;
  const imported = c.mode === 'imported';
  const guided = c.mode === 'guided' && !manual;
  const pending = busy === 'messages' || busy === 'next';
  const feed = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const [unread, setUnread] = useState(false);
  const [selected, setSelected] = useState<number>();
  const latest = () => {
    if (feed.current) feed.current.scrollTop = feed.current.scrollHeight;
    pinned.current = true;
    setUnread(false);
  };
  useLayoutEffect(() => {
    if (pinned.current) latest();
    else setUnread(true);
  }, [messages.length]);
  // Use the same persisted IDs as ReviewTranscript and preserve position while the reader is inspecting a source.
  useLayoutEffect(() => {
    if (!focus) return;
    const node = feed.current?.querySelector<HTMLElement>('[data-message-id="' + focus.id + '"]');
    if (!node) return;
    setSelected(focus.id);
    node.focus({ preventScroll: true });
    node.scrollIntoView({ block: 'center' });
    const timer = window.setTimeout(() => setSelected(undefined), 4500);
    return () => window.clearTimeout(timer);
  }, [focus]);
  return <>
    <header className="pg-conversation-head">
      <div className="min-w-0">
        <p className="pg-overline">{closed ? 'Investigation complete' : guided ? 'Guided simulation' : scenario ? 'Manual chat' : 'Interactive chat'}</p>
        <h1>{scenario?.title || (imported ? 'Imported conversation' : 'Conversation')}</h1>
      </div>
      {!closed && <button className="pg-btn" disabled={!!busy || !messages.length}
        onClick={() => { ctrl.setRunning(false); void ctrl.send({ type: 'finish' }); }}>Finish investigation</button>}
    </header>
    <div ref={feed} className="pg-feed" role="log" aria-label="Conversation transcript" tabIndex={0}
      onScroll={e => {
        const node = e.currentTarget;
        pinned.current = node.scrollHeight - node.clientHeight - node.scrollTop < 45;
        if (pinned.current) setUnread(false);
      }}>
      {!messages.length && <div className="pg-blank">
        <span className="pg-emblem"><MessagesSquare /></span>
        <h2>{guided ? 'Ready to play' : 'Try a fictional message'}</h2>
        <p>{guided ? scenario?.description : 'Write as the person contacting the agent. Try a payment request, an ordinary notice or a request for help.'}</p>
        {guided && <p>Start playback or send one message at a time. Pause at any point to inspect the findings.</p>}
      </div>}
      {imported && <p className="pg-copy">Imported text with speaker roles supplied by you. No replies were sent.</p>}
      {messages.map(message => <article key={message.id} data-message-id={message.id} tabIndex={-1}
        aria-current={selected === message.id || undefined}
        className={'pg-bubble ' + (message.role === 'sender' ? 'pg-incoming' : 'pg-answer')}>
        <div className="flex flex-wrap justify-between items-center gap-x-3 text-xs mb-1">
          <b>{messageLabel(message, imported)}</b>
          <time>{message.source_timestamp ? time(message.source_timestamp, true) : time(message.ts)}</time>
        </div>
        <p dir="auto" className="whitespace-pre-wrap">{message.text}</p>
        {message.role === 'assistant' && !imported && message.provenance && !['live', 'guidance', 'clarification'].includes(message.provenance) && <span className="text-xs text-slate-600">
          {words(message.provenance)}
        </span>}
      </article>)}
      {closed && <p className="pg-resolved"><CheckCircle2 />Completed · {words(c.completion_reason)}</p>}
    </div>
    {unread && <button onClick={latest} className="pg-link mx-auto py-2"><ArrowDown />New messages</button>}
    {selected != null && <button onClick={evidence} className="pg-link mx-auto py-2">Return to evidence</button>}
    <span role="status" className={pending || busy === 'finish' ? 'pg-pending' : 'sr-only'}>
      {pending ? 'Assessing conversation…' : busy === 'finish' ? 'Finishing investigation…' : ''}
    </span>
    {closed ? <div className="pg-composer flex gap-2 flex-wrap">
      <button className="pg-btn pg-primary" onClick={report}><FileText />View report</button>
      <button className="pg-btn" onClick={() => choose()}>Start new investigation</button>
    </div> : guided ? <Playback ctrl={ctrl} choose={choose} /> : !imported && <Composer ctrl={ctrl} />}
  </>;
}
