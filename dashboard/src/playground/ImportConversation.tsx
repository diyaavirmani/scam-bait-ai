import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, FileSearch } from 'lucide-react';
import { describe, request, type ImportLine } from './api';
import type { Controller } from './useInvestigation';

const example = 'Sender: Someone asked my father for a deposit to confirm his interview.\nMe: Did he pay?\nSender: No, he wants to check if the offer is genuine.';
const speakerLine = /^(?:\[?([0-9]{4}-[0-9]{2}-[0-9]{2}T[^\]\s]+)\]?\s+)?([\p{L}\p{M}\d _.-]{1,36}):\s*(?!\/\/)(.*)$/u;

function parse(text: string) {
  const entries: {speaker: string; text: string; timestamp?: string}[] = [];
  let error = '';
  for (const raw of text.trim().split(/\r?\n/)) {
    const match = speakerLine.exec(raw.trim());
    if (match) {
      const [, timestamp, speaker, message] = match;
      if (timestamp && (!/(Z|[+-]\d\d:\d\d)$/i.test(timestamp) || !Number.isFinite(Date.parse(timestamp)))) {
        error = 'Use an ISO timestamp with a time zone, or remove the timestamp.';
      }
      entries.push({ speaker: speaker.trim(), text: message, ...(timestamp && { timestamp }) });
    } else if (!entries.length) {
      entries.push({ speaker: '', text: raw.trim() });
    } else {
      entries[entries.length - 1].text += '\n' + raw;
    }
  }
  // A lone prefix such as “Bank notice:” may be part of the message. Only remove
  // it when it is an explicit speaker label, repeated, or paired with another speaker.
  if (entries.length === 1 && !entries[0].timestamp && entries[0].speaker &&
      !/^(sender|recipient|other person|me|them|other)$/i.test(entries[0].speaker)) {
    entries[0] = { speaker: '', text: text.trim() };
  }
  const speakers = [...new Set(entries.map(line => line.speaker))];
  if (entries.length > 100) error = 'Use at most 100 messages.';
  else if (entries.reduce((size, entry) => size + entry.text.length, 0) > 20000) {
    error = 'The transcript can contain up to 20,000 characters in total.';
  } else if (speakers.length > 2 || (speakers.length === 2 && speakers.includes(''))) {
    error = 'Label each message consistently with one of two speaker names.';
  } else if (entries.some(line => !line.text.trim() || line.text.length > 4000)) {
    error = 'Each message needs 1–4,000 characters.';
  }
  return { entries, speakers, error };
}

export function ImportConversation({ ctrl, close }: { ctrl: Controller; close: () => void }) {
  const [text, setText] = useState('');
  const [incoming, setIncoming] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [preview, setPreview] = useState<ImportLine[]>();
  const active = useRef<AbortController>();
  const previewTitle = useRef<HTMLHeadingElement>(null);
  const hasPreview = !!preview;
  useEffect(() => {
    if (hasPreview) previewTitle.current?.focus();
  }, [hasPreview]);
  useEffect(() => () => active.current?.abort(), []);
  const { entries, speakers, error: invalid } = parse(text);
  const disabled = pending || !!ctrl.busy;
  const update = (value: string) => {
    setText(value);
    setIncoming('');
    setError('');
    ctrl.dismiss();
  };
  const prepare = async () => {
    if (disabled) return;
    if (invalid) return setError(invalid);
    if (speakers.length > 1 && !incoming) return setError('Choose which speaker sent the incoming messages.');
    const messages = entries.map(({ speaker, ...entry }) => ({
      ...entry, role: speakers.length === 1 || incoming === speaker ? 'sender' : 'assistant',
    }));
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setError('');
    try {
      const data = await request<{ messages: ImportLine[] }>('/preview', { messages }, controller.signal);
      setPreview(data.messages);
    } catch (err) {
      if (!controller.signal.aborted) setError(describe(err));
    } finally {
      setPending(false);
    }
  };
  const hasSender = preview?.some(line => line.role === 'sender');
  return <main className="pg-import">
    <button className="pg-link mb-5" onClick={close} disabled={!!ctrl.busy}><ArrowLeft />Back to modes</button>
    <h1 tabIndex={-1} className="text-2xl font-bold">Analyse conversation</h1>
    <p className="pg-copy mt-2">Remove personal information first. You’ll see a masked preview before analysis. Nobody in the conversation will be contacted.</p>
    {!preview ? <>
      <div className="flex flex-wrap items-center justify-between mt-6 mb-2 gap-2">
        <label htmlFor="pg-paste" className="font-bold">Redacted conversation</label>
        <button className="pg-link" disabled={disabled} onClick={() => update(example)}>Use example</button>
      </div>
      <textarea id="pg-paste" className="pg-input" rows={9} value={text} placeholder={example}
        onChange={e => update(e.target.value)} disabled={disabled} maxLength={30000} aria-describedby="pg-format" />
      <p className="pg-copy mt-2" id="pg-format">Paste a single message or start each turn with a speaker label like “Sender:” or “Me:”. Unlabelled lines continue the previous turn. Use up to 100 messages, 4,000 characters each and 20,000 total.</p>
      <details className="mt-2 text-xs text-slate-600">
        <summary>Optional timestamps</summary>
        <p className="mt-2">Include a date and time zone before a label, for example [2026-03-05T09:15:00+05:30] Sender: Hello.</p>
      </details>
      {speakers.length === 2 && !invalid && <label className="block font-semibold mt-4">
        Which speaker sent the incoming messages?
        <select className="pg-input block mt-2" value={incoming} disabled={disabled}
          onChange={e => { setIncoming(e.target.value); setError(''); }}>
          <option value="">Select a speaker</option>
          {speakers.map(name => <option key={name} value={name}>{name}</option>)}
        </select>
      </label>}
      <button className="pg-btn pg-primary mt-5" onClick={prepare} disabled={disabled || !text.trim()}>
        <FileSearch />{pending ? 'Preparing preview…' : 'Preview conversation'}
      </button>
    </> : <>
      <h2 ref={previewTitle} tabIndex={-1} className="mt-6 mb-2 font-bold">Check the speaker for each message</h2>
      <p className="pg-copy">Sender messages are assessed. Recipient replies provide context only. Review the text again for private details.</p>
      <ol className="divide-y divide-slate-200 my-3">
        {preview.map((line, i) => <li key={i} className="flex flex-wrap items-start py-3 gap-3">
          <select className="pg-input" aria-label={'Speaker for message ' + (i + 1)} disabled={disabled} value={line.role}
            onChange={e => {
              const role = e.target.value as ImportLine['role'];
              setPreview(preview.map((item, n) => i === n ? { ...item, role } : item));
              ctrl.dismiss();
            }}>
            <option value="sender">Sender</option>
            <option value="assistant">Recipient</option>
          </select>
          <div className="flex-1 min-w-[9rem]">
            {line.timestamp && <time className="pg-copy">{line.timestamp}</time>}
            <p className="whitespace-pre-wrap">{line.text}</p>
          </div>
        </li>)}
      </ol>
      {!hasSender && <p role="alert">Choose at least one incoming sender message.</p>}
      <div className="flex flex-wrap gap-3 mt-5">
        <button className="pg-btn" disabled={disabled} onClick={() => { setPreview(undefined); ctrl.dismiss(); requestAnimationFrame(() => document.getElementById('pg-paste')?.focus()); }}>Edit conversation</button>
        <button className="pg-btn pg-primary" disabled={disabled || !hasSender || !ctrl.canSend || ctrl.full}
          onClick={() => ctrl.send({ type: 'import', messages: preview }, close)}>
          {ctrl.busy === 'import' ? 'Analysing…' : 'Analyse conversation'}
        </button>
      </div>
    </>}
    {error && <p role="alert" className="pg-banner mt-4">{error}</p>}
  </main>;
}
