import { useEffect, useState } from 'react';
import { Phone, Send, FileDown, Printer } from 'lucide-react';
import './practice.css';

const script = [
  'Congratulations! You’ve been selected for the job.',
  'This is Northbridge Careers. There’s a refundable registration fee.',
  'It’s 2,500 rupees. The offer expires today.',
  'Please pay by UPI to confirm the offer.',
  'The ID is jobs@demo. I’ll send the receipt on Telegram.',
];

type View = {
  started: string; updated: string; closed: boolean; mode: string; assessment: string; pattern: string; summary: string;
  messages: {sender: boolean; text: string; time: string; failed: boolean}[];
  items: {kind: string; value: string; turn: number; time: string}[];
};

function csv(view: View, channel: string) {
  const rows = [['Channel', 'Started', 'Assessment', 'Type', 'Value', 'Source turn', 'First seen'],
    ...view.items.map(i => [channel, view.started, view.assessment, i.kind, i.value, String(i.turn), i.time])];
  const content = rows.map(row => row.map(cell => {
    const safe = /^[\s\u0000-\u001f]*[=+@-]/.test(cell) ? "'" + cell : cell;
    return '"' + safe.replace(/"/g, '""') + '"';
  }).join(',')).join('\r\n');
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob(['\uFEFF', content], {type: 'text/csv;charset=utf-8'}));
  link.download = 'practice-' + channel + '.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}

export function Practice({call}: {call: boolean}) {
  const channel = call ? 'call' : 'telegram';
  const storeKey = 'practice-' + channel;
  const target = document.getElementById('root')!.dataset[call ? 'voice' : 'telegram'];
  const [token, setToken] = useState(() => sessionStorage.getItem(storeKey) || '');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [view, setView] = useState<View>();
  const [line, setLine] = useState<number>();
  const Icon = call ? Phone : Send;

  function forget() {
    sessionStorage.removeItem(storeKey);
    setToken(''); setView(undefined); setError(''); setCode(''); setLine(undefined);
  }

  async function pair() {
    setBusy(true);
    try {
      const res = await fetch('/practice/view', {method: 'POST', headers: {
        'X-Practice-Channel': channel, 'X-Practice-Code': code,
      }, signal: AbortSignal.timeout(15000)});
      if (!res.ok) {
        setError(res.status === 429 ? 'Please wait one minute before retrying.' :
          res.status === 403 ? 'Check the code. Each code works once for three minutes.' : 'Service unavailable. Please retry.');
        return;
      }
      const data = await res.json();
      sessionStorage.setItem(storeKey, data.token);
      setToken(data.token); setCode(''); setError('');
    } catch { setError('Unable to connect. Check your connection and browser storage.'); }
    finally { setBusy(false); }
  }

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    let timer: number;
    let closedAt = 0;
    async function refresh() {
      try {
        const response = await fetch('/practice/view', {method: 'POST',
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]),
          headers: {'X-Practice-Channel': channel, 'X-Practice-View': token}});
        if (controller.signal.aborted) return;
        if (response.status === 403) {
          forget(); setError('This view expired. Start a new exercise to reconnect.'); return;
        }
        if (!response.ok) throw Error();
        const data: View = await response.json();
        if (controller.signal.aborted) return;
        setView(data); setError('');
        if (data.closed) {
          closedAt ||= Date.now();
          if (Date.now() - closedAt > 60000) return;
        }
      } catch {
        if (controller.signal.aborted) return;
        setError('Connection interrupted. Retrying…');
      }
      timer = window.setTimeout(refresh, closedAt ? 4000 : 1500);
    }
    refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [channel, token]);

  const turns = view?.messages.filter(m => m.sender).length || 0;
  return <div className="practice">
    <div className="wrap">
      <div className="pr-head">
        <div><strong>AUTHORISED PRACTICE · {call ? 'TWILIO VOICE' : 'TELEGRAM TEXT'}</strong>
          <h1>{call ? 'Follow your call' : 'Follow your chat'}</h1></div>
        {target ? <a className="cta" href={(call ? 'tel:' : 'https://t.me/') + target}
          target={call ? undefined : '_blank'} rel="noopener noreferrer"><Icon size={18}/>
          {call ? 'Call ' + target : 'Open @' + target}</a> : <a className="outline-link" href="#script">Read the script</a>}
      </div>
      <nav className="pr-jump" aria-label="Practice sections">
        <a href="#script">Script</a><a href="#transcript">Transcript · {view?.messages.length || 0}</a>
        <a href="#findings">Evidence · {view?.items.length || 0}</a>
      </nav>
      <div className="pr-grid">
        <aside>
          {!target && !token ? <section>
            <h2>Practice script only</h2>
            <p>{call ? 'The service number isn’t published. You can rehearse the call below.' :
              'The bot link isn’t published. You can rehearse the messages below.'}</p>
            <a className="outline-link" href={call ? '/try/telegram' : '/try/call'}>
              {call ? 'View Telegram practice' : 'View call practice'}
            </a>
          </section> : <section>
            <h2>{token ? (view ? 'Session paired' : 'Opening session…') : 'Connect your session'}</h2>
            {!token && <>
              {call ? <p>Call from an authorised, trial-verified phone. Rates may apply. Listen to the consent notice. If offered, press <b>2</b> for English practice or <b>4</b> for Hindi. Note the code and speak when prompted. You can pair after your first line.</p>
                : <p>Open the private bot chat and tap Start if prompted. Send <b>/practice</b>, read the notice and send <b>/agree</b> if you consent. Send the first line below, then <b>/track</b> for your code.</p>}
              <p>Only approved testers receive codes. Use yours within three minutes. Keep it private.</p>
              <form onSubmit={e => {e.preventDefault(); pair();}}>
                <label>10-digit practice code<input inputMode="numeric" autoComplete="off" required
                  pattern="[0-9]{10}" value={code} onChange={e => setCode(e.target.value.replace(/\D/g,'').slice(0,10))}/></label>
                <button className="cta" disabled={busy || code.length !== 10}>{busy ? 'Pairing…' : 'Show my session'}</button>
              </form>
            </>}
            {token && <><p>{call ? 'Hang up' : 'Send /stop in Telegram'} to finish and review the report. Disconnecting this view only hides it here.</p>
              <button className="outline-link" onClick={() => {
                fetch('/practice/view', {method:'POST', headers:{'X-Practice-View':token,'X-Practice-Channel':channel,'X-Practice-Close':'1'}}).catch(() => {});
                forget();
              }}>Disconnect view</button></>}
            {error && <p role="alert">{error}</p>}
          </section>}
          <section id="script">
            <h2>Practice script</h2>
            <p>Play a fictional recruiter. {call ? 'Say' : 'Send'} one line at a time and wait for the reply. Use made-up details only. Never pay or share private information.</p>
            <ol>{script.map((s,i) => <li key={s}><button aria-pressed={i === (line ?? Math.min(turns,4))}
              onClick={() => setLine(line === i ? undefined : i)}>{i+1}. {call ? s.replace('@',' at ') : s}</button></li>)}</ol>
            <small>AI replies and findings vary. Transcripts may be saved for review. <a href="/privacy">Privacy policy</a></small>
          </section>
        </aside>
        <div>
          <section id="transcript">
            <div className="pr-head"><h2>{view?.closed ? 'Practice report' : 'Live transcript'}</h2>
              <strong role="status">{error ? 'Check connection' : !target && !token ? 'Preview only' : !token ? 'Waiting for code' : !view ? 'Connecting…' :
                view.closed ? 'Complete' : view.mode === 'persona' ? 'Persona active' : 'Listening'}</strong></div>
            {view ? <>
              <p>{new Date(view.started).toLocaleString()} · {turns} incoming turns{view.closed && <> · Last update {new Date(view.updated).toLocaleTimeString()}</>}</p>
              <p>Assessment · <b>{view.assessment.replace(/_/g,' ')}</b> · {view.pattern.replace(/_/g,' ')}</p>
              {view.summary && <p>{view.summary}</p>}
              {view.closed && <div className="actions">
                <button className="cta" onClick={() => window.print()}><Printer size={18}/> Print / Save PDF</button>
                <button className="outline-link" disabled={!view.items.length} onClick={() => csv(view, channel)}><FileDown size={18}/> Evidence CSV</button>
              </div>}
            </> : !target && !token ? <p>Live tracking requires a connected session.</p> : <p>Pair to see only your own conversation. {call ? 'Speech appears after each completed turn.' : 'Messages appear as the bot receives them.'}</p>}
            <div className="pr-log" aria-live="polite">
              {view?.messages.map((m,i) => <div key={i} id={'turn-'+(i+1)} className={m.sender ? 'incoming' : 'reply'}>
                <small>{i+1} · {m.sender ? 'You' : 'ScamBait AI'} · {new Date(m.time).toLocaleTimeString()} {m.failed && '· Delivery failed'}</small>
                {m.text}</div>)}
            </div>
          </section>
          <section id="findings">
            <h2>Extracted evidence · {view?.items.length || 0}</h2>
            <p>Each finding links to the turn it came from. Sensitive details are masked. Check the transcript before relying on a finding.</p>
            {view?.items.map((item,i) => <a className="pr-item" key={i} href={'#turn-'+item.turn}>
              <span>{item.kind.replace(/_/g,' ')} · <b>{item.value}</b></span><strong>Turn {item.turn} ↗</strong></a>)}
          </section>
        </div>
      </div>
    </div>
  </div>;
}
