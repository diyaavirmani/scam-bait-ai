import {useEffect, useRef, useState} from 'react';

interface Recognition {
  lang:string;
  start():void;
  abort():void;
  onresult:(event:{results:ArrayLike<ArrayLike<{transcript:string}>>})=>void;
  onerror:(event:{error:string})=>void;
  onend:()=>void;
}
type Engine = new()=>Recognition;
type Props = {token:string; closed?:boolean; turn:number; activate:(token:string)=>void};

export function BrowserVoice({token,closed,turn,activate}:Props) {
  const browser = window as Window & {SpeechRecognition?:Engine; webkitSpeechRecognition?:Engine};
  const Engine = browser.SpeechRecognition || browser.webkitSpeechRecognition;
  const [phase,setPhase]=useState('');
  const [error,setError]=useState('');
  const [consent,setConsent]=useState(false);
  const [waiting,setWaiting]=useState(0);
  const mic=useRef<Recognition>();
  const pending=useRef<AbortController>();
  useEffect(()=>()=> {
    pending.current?.abort();
    const current=mic.current;
    mic.current=undefined;
    current?.abort();
    window.speechSynthesis?.cancel();
  },[]);

  async function send(action:'start'|'turn'|'end', text='') {
    const request=new AbortController();
    pending.current=request;
    setError('');
    setPhase(action==='turn'?'Waiting for reply…':action==='end'?'Ending…':'Connecting…');
    try {
      const res=await fetch('/practice/view',{method:'POST', headers:{
        'Content-Type':'application/json','X-Practice-Channel':'browser','X-Practice-Action':action,
        'X-Practice-View':token
      },body:JSON.stringify(action==='start'?{consent}:action==='turn'?{text,turn}:{}),
      signal:AbortSignal.any([request.signal,AbortSignal.timeout(35000)])});
      if (!res.ok) {
        setError(res.status===429?'Practice limit reached. Please try again later.':
          res.status===409?'Wait for the transcript to update before trying again.':'Could not connect. Check your session and try again.');
        return;
      }
      const data=await res.json();
      if(request.signal.aborted) return;
      if(action==='start') activate(data.token);
      if(action==='turn') setWaiting(turn);
      if(data.speech) {
        const audio=new SpeechSynthesisUtterance(data.speech);
        audio.lang='en-IN';
        audio.onerror=()=>{if(!request.signal.aborted) setError('Playback unavailable. Read the reply in the transcript.')};
        speechSynthesis.speak(audio);
      }
    } catch {
      if(!request.signal.aborted) setError('Connection interrupted. Check your transcript before retrying.');
    } finally {
      if(!request.signal.aborted) setPhase('');
    }
  }

  function listen() {
    if(!Engine || mic.current) return;
    speechSynthesis.cancel();
    const input=new Engine();
    input.lang='en-IN';
    mic.current=input;
    setError(''); setPhase('Listening…');
    input.onresult=e=>{
      if(mic.current!==input) return;
      mic.current=undefined;
      const text=e.results[0][0].transcript.trim();
      if(text && text.length<=400) void send('turn',text);
      else {setPhase('');setError('Please repeat one short line.')}
    };
    input.onerror=e=>{
      if(mic.current!==input) return;
      mic.current=undefined; setPhase('');
      setError(e.error==='not-allowed'?'Allow microphone access in your browser, or try Messages.':'Speech unavailable. Try again or use Messages.');
    };
    input.onend=()=>{if(mic.current===input){mic.current=undefined;setPhase('');setError('No speech detected. Try again.')}};
    try {input.start()} catch {input.onerror({error:'not-allowed'})}
  }

  if(closed) return null;
  const supported=Engine && window.speechSynthesis && window.SpeechSynthesisUtterance;
  return <div className="browser-voice">
    {!supported ? <p role="status">Voice recognition is unavailable here. Try Chrome with microphone access or choose Messages for Telegram.</p> :
      !token ? <>
        <label><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>
          I agree to AI analysis and storage of this fictional transcript for review. My browser may send audio to its speech provider. <a href="/privacy" target="_blank" rel="noreferrer">Privacy</a></label>
        <button className="blue" disabled={!consent||!!phase} onClick={()=>send('start')}>{phase||'Start browser call'}</button>
      </> : <button className="blue" onClick={listen} disabled={!!phase||waiting>=turn||closed===undefined}>{phase||'Speak one line'}</button>}
    {token && <button className="link" disabled={phase==='Ending…'} onClick={()=>{
      pending.current?.abort();
      const current=mic.current; mic.current=undefined; current?.abort();
      window.speechSynthesis?.cancel(); void send('end');
    }}>End call</button>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
