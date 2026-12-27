import { useEffect, useRef, useState } from 'react';
import {
  ArrowUp, ArrowUpRight, Check, ChevronDown, Copy, FileText, Globe2, Link2,
  LockKeyhole, Menu, MessageSquareMore, Network, Phone, Scan, Send, Wallet, X,
} from 'lucide-react';
import { Brand } from './components/Brand';
import './site.css';

const navigation = [['How it works', '/#process'], ['Channels', '/#channels'], ['FAQ', '/#faq']];
const links = [['Contact', '/contact'], ['Privacy Policy', '/privacy'], ['Terms of Use', '/terms'], ['Operator dashboard', '/dashboard']];
const destinations = document.getElementById('root')!.dataset;
const channels = {
  voice: { icon: Phone, label: 'Call the AI Agent', title: 'Voice call', scheme: 'tel:',
    copy: 'Speak with the AI agent by phone. International calling rates may apply.' },
  sms: { icon: MessageSquareMore, label: 'SMS', title: 'SMS', scheme: 'sms:',
    copy: 'Open your messaging app and describe the request. Carrier charges and international limits may apply.' },
  telegram: { icon: Send, label: 'Telegram', title: 'Telegram', scheme: 'https://t.me/',
    copy: 'Start a private text chat with the bot. Leave out photos, documents and voice notes.' },
};
type Channel = keyof typeof channels;
const keys = Object.keys(channels) as Channel[];

function ChannelDetails({ type }: { type: Channel }) {
  const [feedback, setFeedback] = useState('');
  const { icon: Icon, title, copy, scheme, label } = channels[type];
  const value = destinations[type];
  const phone = value?.match(/^\+1(\d{3})(\d{3})(\d{4})$/);
  const formatted = phone ? '+1 (' + phone[1] + ') ' + phone[2] + '-' + phone[3] : value;
  async function copyNumber() {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setFeedback('Number copied');
    } catch {
      setFeedback('Select the number above to copy it manually.');
    }
  }
  return <div className="channel">
    <h3><Icon aria-hidden size={23} />{title}</h3>
    <p>{copy}</p>
    {value ? <>
      {type !== 'telegram' && <div className="number">
        <strong>{formatted}</strong>
        <button type="button" onClick={copyNumber}><Copy size={16} aria-hidden /> Copy number</button>
        <span role="status">{feedback}</span>
      </div>}
      <a className="outline-link" href={scheme + value}>{label}</a>
    </> : <strong className="off">Currently unavailable</strong>}
  </div>;
}

function TryIt() {
  const [expanded, setExpanded] = useState(false);
  const group = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const messaging = destinations.telegram ? 'telegram' : 'sms';

  useEffect(() => {
    if (!expanded) return;
    function dismiss(event: Event) {
      if (!group.current?.contains(event.target as Node)) setExpanded(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setExpanded(false);
        trigger.current?.focus();
      }
    }
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('focusin', dismiss);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('focusin', dismiss);
      document.removeEventListener('keydown', escape);
    };
  }, [expanded]);

  return <div ref={group} className="try-it">
    <button ref={trigger} type="button" className="cta" aria-expanded={expanded}
      aria-controls="try-options" onClick={() => setExpanded(!expanded)}>
      Try it! <ArrowUp size={19} aria-hidden />
    </button>
    <div id="try-options" hidden={!expanded} role="group" aria-label="Contact options">
      {(['voice', messaging] as const).map(type => {
        const call = type === 'voice';
        const Icon = call ? Phone : MessageSquareMore;
        const value = destinations[type];
        const hint = call ? 'Calling rates may apply' : type === 'telegram' ? 'Open Telegram' : 'SMS rates may apply';
        const content = <><Icon aria-hidden size={20} /><span>{call ? 'Call' : 'Message'}
          <small>{value ? hint : 'Currently unavailable'}</small></span></>;
        return value
          ? <a key={type} href={channels[type].scheme + value} onClick={() => setExpanded(false)}>{content}</a>
          : <button key={type} type="button" disabled>{content}</button>;
      })}
    </div>
  </div>;
}

function Header() {
  const menu = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const items = navigation.map(([name, href]) => <a key={href} href={href} onClick={() => menu.current?.close()}>{name}</a>);
  useEffect(() => {
    const screen = matchMedia('(min-width: 52rem)');
    const close = () => { if (screen.matches) menu.current?.close(); };
    screen.addEventListener('change', close);
    return () => screen.removeEventListener('change', close);
  }, []);
  return <header className="site-head">
    <a className="skip" href="#content">Skip to content</a>
    <div className="wrap"><Brand />
      <nav aria-label="Main">{items}</nav>
      <TryIt />
      <button type="button" className="menu" aria-expanded={open} aria-controls="site-nav" aria-label="Navigation menu"
        onClick={() => { menu.current?.showModal(); setOpen(true); }}><Menu /></button>
    </div>
    <dialog id="site-nav" ref={menu} aria-label="Site navigation" onClose={() => setOpen(false)}>
      <button type="button" className="menu" aria-label="Close menu" onClick={() => menu.current?.close()}><X /></button>
      <nav>{items}<a href="/contact">Contact</a></nav>
    </dialog>
  </header>;
}

function Waves() {
  return <svg aria-hidden className="waves" viewBox="0 0 1440 650" preserveAspectRatio="none" fill="none">
    {Array.from({length: 48}, (_, i) => <path key={i} opacity={.27 - .09 * i / 47}
      d={`M-10 ${535+i*2.4} C385 ${823-i*3.2} 467 ${483+i*6.4} 720 ${435+i*5.8} S1100 ${675+i*2.5} 1280 ${365+i*1.1} Q1370 ${147+i*3.8} 1460 ${80+i*4.6}`} />)}
  </svg>;
}

function Example() {
  const [paused, setPaused] = useState(false);
  return <figure className="call">
    <figcaption>
      <span className="example">Example call</span>
      <button type="button" className="motion-toggle" onClick={() => setPaused(!paused)}>
        {paused ? 'Resume animation' : 'Pause animation'}
      </button>
    </figcaption>
    <div className="audio" data-paused={paused}>
      <svg viewBox="0 0 388 66" aria-hidden>
        {Array.from({ length: 77 }, (_,i) => {
          const h = 2 + Math.abs(Math.sin(i * 8.2) * Math.cos(i * .117) * Math.sin(i * .043)) * 29;
          return <path key={i} style={{ animationDelay: `-${(i * 137) % 1200}ms` }} d={`M${i*5+4} ${33-h}v${h*2}`} />;
        })}
      </svg>
      <time dateTime="PT42S">00:42</time>
    </div>
    <div className="transcript"><strong>Transcript</strong><span><Globe2 size={15} aria-hidden /> English</span></div>
    <div className="utterance"><strong>You</strong>
      <p>They want <mark>₹2,500</mark> to confirm my job offer. Is that normal?</p></div>
    <div className="utterance agent"><strong>ScamBait AI</strong>
      <p>An upfront fee is a warning sign. Have you already paid?</p></div>
    <dl>{([[Scan, 'Pattern', 'Possible job scam'], [Wallet, 'Evidence', 'Fee request']] as const).map(([Icon, label, value]) =>
      <div key={label}><dt><Icon size={17} aria-hidden />{label}</dt><dd>{value}</dd></div>)}</dl>
  </figure>;
}

const faq = [
  ['What is ScamBait AI?', 'An AI agent that looks for warning signs in calls and messages. Its findings can help you decide what to check next.'],
  ['How do I call the AI agent?', 'When calling is available, choose Call the AI Agent and confirm the call in your phone app. On desktop, you can also copy the number under Channels.'],
  ['Can I send a suspicious message?', 'Yes, when SMS or Telegram is available. Remove sensitive details and tell the agent which words came from the original sender.'],
  ['Does it support Telegram?', 'Yes, in private text chats with the configured bot. The bot does not analyse files, photos, video or audio.'],
  ['Which languages are supported?', 'The agent is designed for English, Hindi and Hinglish. Speech recognition and interpretation can vary. Correct the agent if it misunderstands you.'],
  ['Do international calling charges apply?', 'They may. Check with your carrier before calling or texting, especially across borders.'],
  ['Does ScamBait AI record calls?', 'This application processes live audio for transcription and does not save audio recordings. Transcripts can be retained. The phone and AI providers also process call data.'],
  ['What information should I avoid sharing?', 'Leave out passwords, one-time codes, PINs, CVVs, banking logins, full card numbers and unnecessary personal details.'],
  ['Can the AI incorrectly classify a conversation?', 'Yes. It can miss a warning sign or flag an ordinary conversation. Check important claims independently through a trusted contact.'],
  ['How is my information handled?', 'Messages and transcripts may be analysed by AI providers. Authorised reviewers can inspect stored findings and reports. Read the Privacy Policy for details.'],
  ['Can I stop an investigation?', 'Tell the agent to stop, hang up, text STOP by SMS or use /stop in Telegram. Ending an interaction does not erase its existing records.'],
  ['What if I have already sent money?', 'Contact your bank or payment service immediately through its official app or a known number. Ask whether the transaction can be reversed. ScamBait AI cannot recover funds.'],
];

function Home() {
  return <>
    <div className="atmosphere">
      <Waves />
      <div className="wrap hero">
        <div className="headline">
          <h1>Think it’s a scam?<em>Talk to our AI.</em></h1>
          <p>Call or message ScamBait AI. Tell us what happened and get help spotting warning signs before you send money.</p>
        </div>
        <Example />
      </div>
    </div>
    <section className="wrap" id="process">
      <span className="kicker">How it works</span>
      <h2>From a suspicious message to a clear next step.</h2>
      <ol className="columns">
        <li><MessageSquareMore aria-hidden /><h3>Tell us what happened</h3><p>Call or text the AI agent. Leave out passwords, PINs and one-time codes.</p></li>
        <li><Network aria-hidden /><h3>Spot the warning signs</h3><p>The agent looks for pressure tactics and payment demands in your conversation.</p></li>
        <li><FileText aria-hidden /><h3>Review the evidence</h3><p>Authorised reviewers can trace findings in a report back to the original words.</p></li>
      </ol>
    </section>
    <section className="tint" id="channels"><div className="wrap">
      <span className="kicker">Channels</span><h2>Choose how to get in touch.</h2>
      <div className="columns">{keys.map(type => <ChannelDetails key={type} type={type} />)}</div>
    </div></section>
    <section className="wrap clues">
      <div><span className="kicker">What the AI looks for</span><h2>Look closer at the request.</h2>
        <p>ScamBait AI checks for signs of impersonation, demands for advance payment, suspicious links and requests for secret codes.</p>
        <p>Reviewers can compare repeated scripts or shared payment identifiers across cases. A match alone doesn’t establish who sent a message.</p>
      </div>
      <figure className="finding">
        <figcaption><Link2 aria-hidden size={19} />Example finding · Job offer</figcaption>
        <blockquote>“Pay <mark>₹2,500</mark> to confirm your employment.”</blockquote>
        <p><strong>Possible job scam</strong> · The sender makes an offer conditional on an upfront payment.</p>
        <p><Check aria-hidden size={18} />Verify the employer independently before paying.</p>
      </figure>
    </section>
    <section className="care"><div className="wrap">
      <h2>Keep sensitive details private.</h2>
      <p>Calls are transcribed. Messages, transcripts and findings can be stored for review. Never share passwords, PINs or one-time codes. AI can make mistakes.</p>
      <a href="/privacy">How your information is handled <ArrowUpRight aria-hidden size={16} /></a>
    </div></section>
    <section className="wrap questions" id="faq">
      <div><span className="kicker">FAQ</span><h2>Common questions</h2></div>
      <div>{faq.map(([q,a],i) => <details key={q}>
        <summary>{q} <ChevronDown size={20} aria-hidden /></summary>
        <p>{a}{i === 11 && <> <a href="https://consumer.ftc.gov/articles/what-do-if-you-were-scammed">Payment guidance from the FTC</a></>}</p>
      </details>)}</div>
    </section>
    <section className="closing tint"><div className="wrap">
      <h2>Unsure about a call or message?</h2>
      <p>Talk to the AI agent before taking the next step.</p>
    </div></section>
  </>;
}

function Information({path}: {path:string}) {
  if (path === '/contact') return <>
    <h1>Contact</h1><p>For product questions and feedback, visit the project maintainer’s GitHub profile and use a contact option listed there. Keep private information out of public discussions.</p>
    <a className="cta" href="https://github.com/diyaavirmani">diyaavirmani on GitHub <ArrowUpRight aria-hidden /></a>
    <h2>About a case</h2><p>Contact the organisation operating the service directly about access or deletion. Do not post transcripts, financial information or account identifiers on GitHub.</p>
  </>;
  if (path === '/privacy') return <>
    <h1>Privacy Policy</h1><p>Share only what is needed to understand the request. Avoid sending passwords, one-time codes, payment credentials and unnecessary personal information. Automatic masking can miss details.</p>
    <h2>Calls and messages</h2><p>Twilio handles phone calls and SMS. Telegram processes private bot messages. Calls are transcribed without saving a recording in this application. The service uses channel identifiers to route replies and keep conversations separate.</p>
    <h2>Analysis and review</h2><p>OpenAI and Cerebras can process conversation context on enabled installations. Audio is sent for speech processing. Authorised operators can inspect case records, review evidence, compare related investigations and export reports. This site uses no advertising or visitor analytics.</p>
    <h2>Retention and deletion</h2><p>The default retention setting is 90 days. Actual retention depends on the operator’s configuration and cleanup schedule. Exports and provider records can have separate lifetimes. Stopping a conversation does not delete records. Ask the service operator about access or deletion using a private channel.</p>
  </>;
  if (path === '/terms') return <>
    <h1>Terms of Use</h1><p>Use this service only for communications you have permission to share. Respect consent and requests to stop. Do not harass anyone or send private credentials.</p>
    <h2>Limits of the assessment</h2><p>AI findings can be incomplete or wrong. They cannot establish guilt, authenticate a bank, guarantee prevention or recover funds. Check important information independently.</p>
    <h2>Communication charges</h2><p>Carrier rates, international calling charges and SMS fees may apply. Delivery depends on availability and your provider.</p>
  </>;
  return <><span className="kicker">404</span><h1>Page not found</h1><p>This address doesn’t lead to a page in ScamBait AI.</p></>;
}

export function PublicSite({ path }: { path: string }) {
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id) document.getElementById(id)?.scrollIntoView();
  }, []);
  return <div className="site">
    <Header />
    <main id="content" tabIndex={-1}>{path === '/' ? <Home /> : <article className="wrap info">
      <Information path={path} />
      <div className="actions"><a className="cta" href="/">Return home</a><a className="outline-link" href="/dashboard"><LockKeyhole size={16} aria-hidden />Operator dashboard</a></div>
    </article>}</main>
    <footer><div className="wrap"><Brand /><p>AI assistance for suspicious calls and messages.</p>
      <nav aria-label="Footer">{[...navigation, ...links].map(([label, href]) => <a key={href} href={href}>{label}</a>)}</nav>
      <small>© {new Date().getFullYear()} ScamBait AI</small>
    </div></footer>
  </div>;
}
