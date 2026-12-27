import { useEffect, useState, useRef } from 'react';
import { ArrowUpRight, Phone, Send, Copy, Check, MessagesSquare, Fingerprint, FolderArchive, ShieldCheck, ArrowRight, FileDown, Menu, X } from 'lucide-react';
import { Brand } from './components/Brand';
import {BrowserVoice} from './BrowserVoice';
import './practice.css';

const script = [
  'Congratulations! You’ve been selected for the job.',
  'This is Northbridge Careers. There’s a refundable registration fee.',
  'It’s 2,500 rupees. The offer expires today.',
  'Please pay by UPI to confirm the offer.',
  'The ID is jobs@demo. I’ll send the receipt on Telegram.',
];

type View = {
  started: string; ended: string | null; closed: boolean; mode: string; assessment: string; pattern: string; summary: string;
  messages: {sender: boolean; text: string; time: string; failed: boolean}[];
  items: {kind: string; value: string; turn: number; time: string}[];
};

function csv(view: View, channel: string) {
  const rows = [['Channel', 'Started', 'Ended', 'Duration', 'Assessment', 'Type', 'Value', 'Source turn', 'First seen'],
    ...view.items.map(i => [channel, view.started, view.ended || "", elapsed(view), view.assessment, i.kind, i.value, String(i.turn), i.time])];
  if (!view.items.length) rows.push([channel, view.started, view.ended || '', elapsed(view), view.assessment, '', '', '', '']);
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

type SavedView = {token:string; expiry:number; view?:View};

function useSession(call: boolean, browser=false) {
  const channel = browser ? 'browser' : call ? 'call' : 'telegram';
  const storeKey = 'practice-' + channel;
  const target = browser ? undefined : document.getElementById('root')!.dataset[call ? 'voice' : 'telegram'];
  const [token, setToken] = useState(() => sessionStorage.getItem(storeKey) || '');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [view, setView] = useState<View>();
  const historyKey = storeKey+'-history';
  const [archive,setArchive] = useState<SavedView[]>(()=>{
    try { return (JSON.parse(sessionStorage.getItem(historyKey)||'[]') as SavedView[]).filter(s=>s.expiry>Date.now()); }
    catch { return []; }
  });
  const archiveTokens = archive.map(s=>s.token).join(',');
  useEffect(()=>{
    sessionStorage.setItem(historyKey,JSON.stringify(archive.map(({token,expiry})=>({token,expiry}))));
  },[archive,historyKey]);
  useEffect(()=>{
    const controller = new AbortController();
    async function refreshArchive() {
      for (const saved of archive) {
        if (controller.signal.aborted) return;
        if (saved.expiry<=Date.now()) {setArchive(items=>items.filter(i=>i.token!==saved.token));continue;}
        try {
          const res = await fetch('/practice/view',{method:'POST',headers:{
            'X-Practice-Channel':channel,'X-Practice-View':saved.token,
          },signal:AbortSignal.any([controller.signal,AbortSignal.timeout(12000)])});
          if (controller.signal.aborted) return;
          if (res.status===403) setArchive(items=>items.filter(i=>i.token!==saved.token));
          else if (res.ok) {
            const data:View=await res.json();
            if (!controller.signal.aborted) setArchive(items=>items.map(i=>i.token===saved.token?{...i,view:data}:i));
          }
        } catch { /* Keep private history during transient outages. */ }
      }
    }
    refreshArchive();
    const timer=window.setInterval(refreshArchive,10000);
    return ()=>{controller.abort();clearInterval(timer)};
  },[archiveTokens,channel]);

  function select(saved?:SavedView) {
    const expiry=Number(sessionStorage.getItem(storeKey+'-expiry'));
    setArchive(items=>[
      ...items.filter(i=>i.token!==saved?.token && i.token!==token),
      ...(token && expiry>Date.now() ? [{token,expiry,view}] : []),
    ]);
    if (saved) {
      sessionStorage.setItem(storeKey,saved.token);
      sessionStorage.setItem(storeKey+'-expiry',String(saved.expiry));
      setToken(saved.token);setView(saved.view);setError('');setCode('');
    } else forget();
  }

  function forget() {
    sessionStorage.removeItem(storeKey);
    sessionStorage.removeItem(storeKey+'-expiry');
    setToken(''); setView(undefined); setError(''); setCode('');
  }

  function activate(value:string) {
      sessionStorage.setItem(storeKey, value);
      sessionStorage.setItem(storeKey+'-expiry', String(Date.now()+1800000));
      setView(undefined); setToken(value); setCode(''); setError('');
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
      activate(data.token);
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
          if (Date.now() - closedAt > 60000) { timer = window.setTimeout(forget, Math.max(0, Number(sessionStorage.getItem(storeKey+'-expiry'))-Date.now())); return; }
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

  function disconnect() {
    fetch('/practice/view', {method:'POST', headers:{'X-Practice-View':token,'X-Practice-Channel':channel,'X-Practice-Close':'1'}}).catch(() => {});
    forget();
  }

  async function pdf(exportToken=token) {
    setBusy(true);
    try {
      const res = await fetch('/practice/view', {method:'POST',headers:{
        'X-Practice-Channel':channel,'X-Practice-View':exportToken,'X-Practice-Export':'pdf'}});
      if (!res.ok || !res.headers.get('content-type')?.includes('application/pdf')) throw Error();
      const link = document.createElement('a');
      link.href = URL.createObjectURL(await res.blob());
      link.download = 'practice-'+channel+'.pdf';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    } catch { setError('PDF could not be downloaded. Please try again.'); }
    finally { setBusy(false); }
  }

  return {browser,activate,channel,call,target,token,view,busy,error,code,setCode,pair,disconnect,pdf,archive,select};
}

type Session = ReturnType<typeof useSession>;
const stamp = (s:string) => new Date(s).toLocaleString('en-IN',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
function elapsed(view:View) {
  if (view.closed && !view.ended) return 'Not recorded';
  const seconds = Math.max(0, Math.floor(((view.ended ? Date.parse(view.ended) : Date.now()) - Date.parse(view.started))/1000));
  return [Math.floor(seconds/3600), Math.floor(seconds/60)%60, seconds%60].map(n=>String(n).padStart(2,'0')).join(':');
}

function PhonePreview({session:s}: {session:Session}) {
  const {call,view,target} = s;
  const action = call ? 'Dial number' : 'Start bot';
  const Icon = call ? Phone : Send;
  const history = useRef<HTMLDivElement>(null);
  useEffect(()=>{
    if (history.current) history.current.scrollTop = history.current.scrollHeight;
  },[view?.messages.length,call]);
  return <div className={'handset '+(call?'dial':'chat')}>
    <div className="phone-top"><span>5G</span><i/><span>•••</span></div>
    <div className="identity"><span><Icon size={20}/></span><div>ScamBait AI<small>{s.browser?'Browser voice':call?'Voice by Twilio':'Telegram bot'}</small></div></div>
    <div className="screen" ref={history}>
      {call && !s.browser && <div className="number">{target || 'Number not published'}{view && <small>{elapsed(view)}</small>}</div>}
      {view?.messages.length ? view.messages.slice(-5).map((m,i)=><div key={i} className={m.sender?'mine':'theirs'}>{m.text}{m.failed && ' (delivery failed)'}</div>)
       : <p>{s.browser?'Your conversation will appear here as you speak.':call ? 'Call from your phone and read one line at a time.' : 'Open Telegram and tap Start. Follow the steps on this page.'}</p>}
    </div>
    {s.browser ? <small>{view?elapsed(view):"Microphone practice"}</small> : target ? <a className="connect" href={(call?'tel:':'https://t.me/')+target+(call?'':'?start=demo')} target={call?undefined:'_blank'} rel="noopener noreferrer"><Icon size={18}/>{action}</a>
      : <small>{call?'Calling is not published':'Bot link is not published'}</small>}
    <div className="gesture"/>
  </div>;
}

function Guide({session:s}:{session:Session}) {
  const {call,view,token,target} = s;
  const [copied,setCopied] = useState(-1);
  const [copyError,setCopyError] = useState(false);
  const n = view?.messages.filter(m=>m.sender).length || 0;
  async function copy(text:string,i:number) {
    try { await navigator.clipboard.writeText(text); setCopied(i); setCopyError(false); }
    catch { setCopyError(true); }
  }
  return <section className="guide panel">
    <div>
      <h2 id="script">Follow this script to see how it works!</h2>
      <p>Play a recruiter. {call?'Say':'Send'} one line at a time. Wait for each reply and use fictional details only.</p>
      <ol>{script.map((text,i)=><li key={i} aria-current={n===i && !view?.closed?'step':undefined}>
        <span>{i+1}</span><div>{call?text.replace('@',' at '):text}</div>
        {!call && <button title="Copy line" aria-label={'Copy line '+(i+1)} onClick={()=>copy(text,i)}>{copied===i?<Check size={18}/>:<Copy size={18}/>}</button>}
      </li>)}</ol>
      {copyError && <p role="alert">Select the line and copy it manually.</p>}
      {s.browser && <BrowserVoice key={token} token={token} closed={view?.closed} turn={n+1} activate={s.activate}/>}
      {!token && !s.browser && <form onSubmit={e=>{e.preventDefault();s.pair()}}>
        <label htmlFor="track">Connect your live transcript</label>
        <p>{call?'From your approved phone, listen to the notice. To consent, press 2 for English or 4 for Hindi. Note the spoken code and start speaking when prompted.':
          <>Tap Start or send <b>/demo</b>. Read the notice. If you agree, send <b>/agree</b>, then line 1. Send <b>/track</b> to get your code.</>}</p>
        <div className="formrow"><input id="track" required autoComplete="off" inputMode="numeric" placeholder="10-digit code" pattern="[0-9]{10}" value={s.code}
          onChange={e=>s.setCode(e.target.value.replace(/\D/g,'').slice(0,10))}/>
          <button className="blue" disabled={s.busy||s.code.length!==10}>{s.busy?'Connecting…':'Show my session'}</button></div>
        {!target && <p>{call?'The trial number is private. Approved callers can use the number and instructions supplied through the Twilio Console. Enter your viewer code here.':'If you have already started an authorised exercise with the bot, enter its viewer code here.'}</p>}
        <small>Keep your code private and use it within three minutes.</small>
      </form>}
      {!s.browser && !target && !token && <p role="status">{call?'The Twilio number':'The Telegram bot'} has not been published. Public calling or messaging is not available through this page.</p>}
      {token && (!s.browser||view?.closed) && <p>{view?.closed?'Exercise complete.':call?'Hang up to finish.':'Send /stop to finish.'} <button className="link" onClick={s.disconnect}>Disconnect view</button>{view?.closed && <button className="link" onClick={()=>s.select()}>Start another exercise</button>}</p>}
      {s.error && <p role="alert">{s.error}</p>}
    </div>
    <PhonePreview session={s}/>
  </section>;
}

function Extraction({session:s}:{session:Session}) {
  const {view:v}=s;
  return <div id="extraction" className="extract">
    <section className="panel"><div className="heading"><h2>Live transcript</h2><small role="status">{s.error?'Check connection':!v?'Waiting for session':v.closed?'Complete':v.mode==='persona'?'Persona active':'Listening'}</small></div>
      {!v?.messages.length && <p>{s.call?'Completed speech turns':'Telegram messages'} will appear here after pairing.</p>}
      <div aria-live="polite">{v?.messages.map((m,i)=><article key={i} id={'turn-'+(i+1)}>
        <small>{i+1} · {m.sender?'You':'ScamBait AI'} · {stamp(m.time)} {m.failed && '· Delivery failed'}</small>{m.text}
      </article>)}</div>
    </section>
    <section className="panel"><h2>Extracted evidence</h2>
      {v && <p>{v.assessment.replace(/_/g,' ')} · {v.pattern.replace(/_/g,' ')}</p>}
      {!v?.items.length && <p>No source-linked findings yet.</p>}
      {v?.items.map((item,i)=><a className="finding" key={i} href={'#turn-'+item.turn}>
        <small>{item.kind.replace(/_/g,' ')} · {stamp(item.time)}</small>
        <b>{item.value}</b><span>Turn {item.turn} <ArrowUpRight size={15} aria-hidden/></span></a>)}
      {v?.summary && <p>{v.summary}</p>}
    </section>
  </div>;
}

function Collected({sessions,review}:{sessions:Session[],review:(s:Session,saved?:SavedView)=>void}) {
  return <section id="collected" className="panel"><h2>Collected</h2>
    <p>Paired sessions in this tab (available for thirty minutes) · Times shown in your local time zone</p>
    <table><thead><tr>{['Session','Start time','End time','Duration','Findings','Download'].map(k=><th key={k}>{k}</th>)}</tr></thead>
      <tbody>{sessions.flatMap(s=>[{token:s.token,view:s.view,expiry:0},...s.archive].map(record=>{
        const v=record.view;
        if (!v) return null;
        return <tr key={record.token}>
          <td data-label="Session"><button className="link" onClick={()=>review(s,record.token===s.token?undefined:record)}>{s.browser?'Browser call':s.call?'Call':'Telegram'}</button></td>
          <td data-label="Start time">{stamp(v.started)}</td>
          <td data-label="End time">{v.ended ? stamp(v.ended) : v.closed?'Not recorded':'In progress'}</td>
          <td data-label="Duration">{elapsed(v)}</td>
          <td data-label="Findings">{v.items.length}</td>
          <td data-label="Download">{v.closed ? <div className="downloads">
            <button title={v.items.length?'Export findings':'Export session metadata'} onClick={()=>csv(v,s.channel)}>CSV</button>
            <button disabled={s.busy} onClick={()=>s.pdf(record.token)}>PDF</button></div>:'After completion'}</td>
        </tr>;
      }))}</tbody></table>
    {!sessions.some(s=>s.view||s.archive.some(a=>a.view)) && <p>Pair a call or chat to see its timeline and downloads.</p>}
    {sessions.map(s=>s.error && <p role="alert" key={s.channel}>{s.error}</p>)}
  </section>;
}

export function Practice({call}:{call:boolean}) {
  const voice=useSession(true), chat=useSession(false), browser=useSession(true,true);
  const [phone,setPhone]=useState(false);
  const [onCall,setOnCall]=useState(call);
  const [menu,setMenu]=useState(false);
  const [section,setSection]=useState('guide');
  const active=onCall?(phone?voice:browser):chat;
  const dialog=useRef<HTMLDialogElement>(null);
  const [finished,setFinished]=useState<string>();
  useEffect(()=>{
    if(finished) return;
    for (const s of [browser,voice,chat]) {
      if (!s.view?.closed) continue;
      const key='finished-'+s.channel;
      const completed=(sessionStorage.getItem(key)||'').split(',');
      if(completed.includes(s.view.started)) continue;
      sessionStorage.setItem(key,[...completed,s.view.started].slice(-100).join(','));
      setFinished(s.channel);
      if (!dialog.current?.open) dialog.current?.showModal();
      break;
    }
  },[browser.view?.closed,browser.view?.started,voice.view?.closed,chat.view?.closed,voice.view?.started,chat.view?.started,finished]);

  function go(id:string, next=onCall) {
    setMenu(false); setSection(id); setOnCall(next);
    const path=next?'/try/call':'/try/telegram';
    if (location.pathname!==path) window.history.replaceState(null,'',path);
    requestAnimationFrame(()=>document.getElementById(id)?.scrollIntoView({block:'start'}));
  }
  const nav = [
    ['Call',Phone,'guide',true],['Messages',MessagesSquare,'guide',false],
    ['Live extraction',Fingerprint,'extraction',onCall],['Collected',FolderArchive,'collected',onCall],
  ] as const;
  return <div className="practice">
    <aside>
      <header><Brand/><button aria-label="Toggle menu" aria-expanded={menu} onClick={()=>setMenu(!menu)}>{menu?<X/>:<Menu/>}</button></header>
      <nav aria-label="Practice console" className={menu?'open':''}>
        <small>Practice console</small>
        {nav.map(([title,Icon,id,next])=><button key={title} aria-current={section===id && onCall===next?'page':undefined} onClick={()=>go(id,next)}><Icon size={18}/>{title}</button>)}
      </nav>
      <a href="/privacy"><ShieldCheck size={17}/>Privacy</a>
    </aside>
    <main id="guide">
      <h1>{onCall?'Call':'Messages'}</h1>
      {onCall && <div className="voice-options">
        <button aria-pressed={!phone} onClick={()=>setPhone(false)}>Browser call</button>
        <button aria-pressed={phone} onClick={()=>setPhone(true)}>Twilio phone</button>
      </div>}
      <p>{active.browser?'Use your microphone. Tap Speak one line for each turn. No phone number needed.':
        onCall&&!voice.target?'Approved trial callers can pair a private call using a viewer code.':onCall?'Call the AI agent using the number below. Verified Twilio trial callers only. Rates may apply.':
        chat.target?'Start a private text conversation with the Telegram bot.':'Rehearse the messages below.'}</p>
      <Guide key={active.channel} session={active}/>
      <Extraction session={active}/>
      <Collected sessions={[browser,voice,chat]} review={(s,saved)=>{if(saved)s.select(saved);setPhone(s.channel==='call');go('extraction',s.call)}}/>
    </main>
    <dialog ref={dialog} aria-labelledby="finished" onClose={()=>setFinished(undefined)}>
      <h2 id="finished">{finished==='telegram'?'Chat':'Call'} complete</h2>
      <p>Your transcript and collected evidence are ready to review on this page.</p>
      <button className="blue" onClick={()=>{dialog.current?.close();setPhone(finished==='call');go('extraction',finished!=='telegram')}}>Review session <ArrowRight size={17}/></button>
      <button className="link" onClick={()=>{dialog.current?.close();go('collected')}}><FileDown size={17}/> Downloads</button>
      <button className="link" onClick={()=>dialog.current?.close()}>Dismiss</button>
    </dialog>
  </div>;
}
