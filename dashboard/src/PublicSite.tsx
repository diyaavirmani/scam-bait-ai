import { Practice } from './Practice';
import { channelLabels } from './lib/channels';
import { useEffect, useRef, useState } from 'react';
import {
  ArrowDown, ArrowUpRight, Check, ChevronDown, Copy, FileText, Globe2, Link2,
  LockKeyhole, Menu, MessageSquareMore, Phone, Scan, Send, Wallet, X,
} from 'lucide-react';
import { Brand } from './components/Brand';
import './site.css';

const navigation = [['How it works', '/#process'], ['Channels', '/#channels'], ['FAQ', '/#faq']];
const links = [['Contact', '/contact'], ['Privacy Policy', '/privacy'], ['Terms of Use', '/terms'], ['Operator dashboard', '/dashboard']];
const destinations = document.getElementById('root')!.dataset;
const channels = {
  voice: { icon: Phone, label: 'Call the AI Agent', title: 'Twilio Voice Calls', scheme: 'tel:',
    copy: 'Speak to the AI agent. Trial calls require a verified caller. International rates may apply.', unpublished: 'Calling unavailable' },
  telegram: { icon: Send, label: channelLabels.telegram, title: channelLabels.telegram, scheme: 'https://t.me/',
    copy: 'Send private text messages through Telegram, not carrier SMS. Leave out photos, documents and voice notes.', unpublished: 'Messaging unavailable' },
};
type Channel = keyof typeof channels;
const keys = Object.keys(channels) as Channel[];

function ChannelDetails({ type }: { type: Channel }) {
  const [feedback, setFeedback] = useState('');
  const { icon: Icon, title, copy, scheme, label, unpublished } = channels[type];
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
    </> : <strong className="off">{unpublished}</strong>}
  </div>;
}

function HeroActions() {
  return <div className="hero-actions">
    {keys.map(type => {
      const { icon: Icon, label, scheme } = channels[type];
      const value = destinations[type];
      const style = type === 'voice' ? 'cta' : 'outline-link';
      const name = <><Icon size={19} aria-hidden />{label}</>;
      return value ? <a key={type} className={style} href={scheme + value}>{name}</a> :
        <button key={type} className={style} disabled>{name}<small>Unavailable</small></button>;
    })}
  </div>;
}

function TryIt() {
  const [expanded, setExpanded] = useState(false);
  const group = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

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
      Try it! <ArrowDown size={18} aria-hidden />
    </button>
    <div id="try-options" hidden={!expanded} role="group" aria-label="Contact options">
      {keys.map(type => {
        const call = type === 'voice';
        const Icon = call ? Phone : MessageSquareMore;
        const value = destinations[type];
        const hint = call ? 'Guided call' : 'Guided text chat';
        const content = <><Icon aria-hidden size={20} /><span>{call ? 'Call' : channels.telegram.label}
          <small>{value ? hint : channels[type].unpublished}</small></span></>;
        return value
          ? <a key={type} href={call ? '/try/call' : '/try/telegram'} onClick={() => setExpanded(false)}>{content}</a>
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
  return <figure className="call">
    <figcaption><span className="example">Example call · Fictional scenario</span></figcaption>
    <div className="audio">
      <svg viewBox="0 0 388 66" aria-hidden>
        {Array.from({ length: 77 }, (_,i) => {
          const h = 2 + Math.abs(Math.sin(i * 8.2) * Math.cos(i * .117) * Math.sin(i * .043)) * 29;
          return <path key={i} style={{ animationDelay: `-${(i * 137) % 1200}ms` }} d={`M${i*5+4} ${33-h}v${h*2}`} />;
        })}
      </svg>
      <time dateTime="PT42S">00:42</time>
    </div>
    <div className="transcript"><strong>Transcript</strong><span><Globe2 size={15} aria-hidden /> English</span></div>
    <div className="utterance"><strong>Suspected Caller</strong>
      <p>Congratulations, your application has been selected. There is a refundable registration fee of <mark>₹2,500</mark>.</p></div>
    <div className="utterance agent"><strong>AI Persona</strong>
      <p>Which company is this for? I haven’t received an offer letter yet.</p></div>
    <div className="utterance"><strong>Suspected Caller</strong>
      <p>Northbridge Careers. The confirmation will come from <mark>hiring@example.com</mark>.</p></div>
    <div className="utterance agent"><strong>AI Persona</strong>
      <p>Okay, what exactly does the registration fee cover?</p></div>
    <dl>{([[Scan, 'Pattern', 'Possible advance-fee job scam'],
      [Wallet, 'Amount detected', '₹2,500'], [Link2, 'Evidence', 'Payment demand and contact reference']] as const).map(([Icon, label, value]) =>
      <div key={label}><dt><Icon size={17} aria-hidden />{label}</dt><dd>{value}</dd></div>)}</dl>
  </figure>;
}

const faq = [
  ['What does ScamBait AI do?', 'It screens phone calls and private Telegram messages, organises evidence and prepares investigation reports for authorised reviewers.'],
  ['How does the detection agent work?', 'It considers the conversation so far, who made each request and signs of pressure. It can ask for clarification or offer guidance when someone reports a scam.'],
  ['What is a persona demonstration?', 'An authorised tester acts out a fictional scenario. After explicit consent, the AI can play a character if the detector finds a suspicious request. Use invented details only.'],
  ['How can I call the AI agent?', 'When available, select Call the AI Agent and confirm in your phone app. You can also copy the number under Channels. Trial access is limited to verified callers. International calling rates may apply.'],
  [`How can I use ${channelLabels.telegram}?`, `Choose ${channelLabels.telegram} and send /start in the bot’s private chat. This feature uses Telegram text messages. If you paste a message, say who sent it and leave out sensitive details.`],
  ['What evidence can be identified?', 'Examples include payment demands, claimed identities, suspicious links and volunteered contact details. A request for money does not prove a payment took place.'],
  ['Which languages are supported?', 'The agent is designed for English, Hindi and Hinglish. Speech recognition and interpretation can vary. Correct the agent if it misunderstands you.'],
  ['Do international calling charges apply?', 'They may. Check with your carrier before calling, especially across borders.'],
  ['Are calls recorded?', 'This application processes live audio for transcription and does not save audio recordings. Transcripts can be retained. The phone and AI providers also process call data.'],
  ['What information should I avoid sharing?', 'Leave out passwords, one-time codes, PINs, CVVs, banking logins, full card numbers and unnecessary personal details.'],
  ['Can the AI make mistakes?', 'Yes. It can miss a warning sign or flag an ordinary conversation. Check important claims independently through a trusted contact.'],
  ['How is personal information handled?', 'Messages and transcripts may be analysed by AI providers. Authorised reviewers can inspect stored findings and reports. Read the Privacy Policy for details.'],
  ['How can I stop a conversation?', 'Tell the agent to stop, hang up or use /stop in Telegram. Ending an interaction does not erase its existing records.'],
  ['What should I do if I have already lost money?', 'Contact your bank or payment service immediately through its official app or a known number. Ask whether the transaction can be reversed. ScamBait AI cannot recover funds.'],
];

function Home() {
  return <>
    <div className="atmosphere">
      <Waves />
      <div className="wrap hero">
        <div className="headline">
          <h1>Scammers talk.<em>Our AI listens.</em></h1>
          <p>ScamBait AI detects suspicious calls and messages, uses authorised AI personas to keep conversations going, and organises the evidence for investigation.</p>
          <HeroActions />
          {destinations.voice && <small className="call-note">Verified trial callers only. International calling rates may apply.</small>}
        </div>
        <Example />
      </div>
    </div>
    <section className="wrap" id="process">
      <span className="kicker">How it works</span>
      <h2>From a suspicious conversation to actionable evidence.</h2>
      <ol className="columns">
        <li><Scan aria-hidden /><h3>Detect the scam</h3><p>The detection agent examines incoming calls and messages for suspicious requests, impersonation and financial pressure.</p></li>
        <li><MessageSquareMore aria-hidden /><h3>Engage intelligently</h3><p>In authorised simulations, an AI persona responds naturally and keeps track of the conversation.</p></li>
        <li><Link2 aria-hidden /><h3>Extract the evidence</h3><p>The investigation agent identifies volunteered payment references, contact details and suspicious links.</p></li>
        <li><FileText aria-hidden /><h3>Build the investigation</h3><p>Reviewers verify findings, connect related conversations and export structured investigation reports.</p></li>
      </ol>
    </section>
    <section className="tint" id="channels"><div className="wrap">
      <span className="kicker">Channels</span><h2>Choose how to get in touch.</h2>
      <div className="columns">{keys.map(type => <ChannelDetails key={type} type={type} />)}</div>
    </div></section>
    <section className="wrap clues">
      <div><span className="kicker">What the AI looks for</span><h2>Look closer at the request.</h2>
        <p>The AI follows the conversation across turns in English, Hindi and Hinglish. It distinguishes a payment demand from someone reporting that demand.</p>
        <p>Reviewers use an investigation checklist to verify each finding against its source, compare repeated scripts and payment identifiers across cases, and export evidence as CSV or PDF.</p>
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
        <p>{a}{i === faq.length - 1 && <> <a href="https://consumer.ftc.gov/articles/what-do-if-you-were-scammed">Payment guidance from the FTC</a></>}</p>
      </details>)}</div>
    </section>
    <section className="closing tint"><div className="wrap">
      <h2>Want to see how an investigation works?</h2>
      <a className="outline-link" href="#channels">View channels <ArrowUpRight size={17} aria-hidden /></a>
    </div></section>
  </>;
}

function Information({path}: {path:string}) {
  if (path === '/contact') return <>
    <h1>Contact</h1><p>For product questions and feedback, visit the project maintainer’s GitHub profile and use a contact option listed there. Keep private information out of public discussions.</p>
    <a className="cta" href="https://github.com/diyaavirmani">diyaavirmani on GitHub <ArrowUpRight aria-hidden /></a>
    {destinations.contact && <p><a className="outline-link" href={'mailto:' + destinations.contact}>{destinations.contact}</a></p>}
    <h2>About a case</h2><p>Contact the organisation operating the service directly about access or deletion. Do not post transcripts, financial information or account identifiers on GitHub.</p>
  </>;
  if (path === '/privacy') return <>
    <h1>Privacy Policy</h1><p>Share only what is needed to understand the request. Avoid sending passwords, one-time codes, payment credentials and unnecessary personal information. Automatic masking can miss details.</p>
    <h2>Calls and messages</h2><p>Twilio handles phone calls. When you choose {channelLabels.telegram}, Telegram processes your messages in a private bot chat. Calls are transcribed without saving a recording in this application. The service uses channel identifiers to route replies and keep conversations separate.</p>
    <h2>Analysis and review</h2><p>OpenAI and Cerebras can process conversation context on enabled installations. Audio is sent for speech processing. Authorised operators can inspect case records, review evidence, compare related investigations and export reports. This site uses no advertising or visitor analytics.</p>
    <h2>Retention and deletion</h2><p>The deployment template sets a seven-day retention period. Actual retention depends on the operator’s configuration and cleanup schedule. Exports and provider records can have separate lifetimes. Stopping a conversation does not delete records. Ask the service operator about access or deletion using a private channel.</p>
  </>;
  if (path === '/terms') return <>
    <h1>Terms of Use</h1><p>Use this service only for communications you have permission to share. Respect consent and requests to stop. Do not harass anyone or send private credentials.</p>
    <h2>Limits of the assessment</h2><p>AI findings can be incomplete or wrong. They cannot establish guilt, authenticate a bank, guarantee prevention or recover funds. Check important information independently.</p>
    <h2>Communication charges</h2><p>International calling charges may apply. {channelLabels.telegram} uses an internet connection and may incur data charges. Delivery depends on availability and your provider.</p>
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
    <main id="content" tabIndex={-1}>{path === '/' ? <Home /> : path.startsWith('/try/') ? <Practice call={path === '/try/call'} /> : <article className="wrap info">
      <Information path={path} />
      <div className="actions"><a className="cta" href="/">Return home</a><a className="outline-link" href="/dashboard"><LockKeyhole size={16} aria-hidden />Operator dashboard</a></div>
    </article>}</main>
    <footer><div className="wrap"><Brand /><p>Investigation tools for suspicious calls and messages.</p>
      <nav aria-label="Footer">{[...navigation, ...links].map(([label, href]) => <a key={href} href={href}>{label}</a>)}</nav>
      <small>© {new Date().getFullYear()} ScamBait AI</small>
    </div></footer>
  </div>;
}
