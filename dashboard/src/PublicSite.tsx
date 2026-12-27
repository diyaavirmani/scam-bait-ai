import { useEffect, useRef, useState } from 'react';
import {
  ArrowRight, ArrowUpRight, Check, ChevronRight, HelpCircle, FileText, FlaskConical,
  Link2, Menu, MessageSquare, PhoneCall, Send, UserRound, X,
} from 'lucide-react';
import { Brand } from './components/Brand';
import './site.css';

const navigation = [['How it works', '/#process'], ['Features', '/#features'], ['Channels', '/#channels']];
const links = [['Contact', '/contact'], ['Privacy', '/privacy'], ['Terms', '/terms']];
const channels = [
  [PhoneCall, 'Twilio Voice', 'Incoming calls'], [MessageSquare, 'Twilio SMS', 'Text conversations'],
  [Send, 'Telegram', 'Text only'], [FlaskConical, 'Playground', 'Synthetic scenarios'],
] as const;
const steps = [
  ['Receive', 'A call or message starts a case.'], ['Understand', 'Assess intent in context.'],
  ['Investigate', 'Track what the messages support.'], ['Connect', 'Find shared clues across cases.'],
  ['Review', 'Check and correct each source.'], ['Report', 'Export the findings as PDF or JSON.'],
];
const scenarios = [
  ['kyc', 'Account verification'], ['recruitment', 'A job offer'], ['assistance', 'A worried sender'],
  ['verification', 'A message to check'],
];

function Header() {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLButtonElement>(null);
  return <header className="site-head" onKeyDown={e => {
    if (e.key === 'Escape' && open) { setOpen(false); menu.current?.focus(); }
  }} onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}>
    <div className="wrap">
      <Brand />
      <button className="menu" ref={menu} onClick={() => setOpen(!open)} aria-controls="site-nav"
        aria-label="Navigation menu" aria-expanded={open}>{open ? <X /> : <Menu />}</button>
      <nav id="site-nav" aria-label="Main" data-open={open}>
        {navigation.map(([label, href]) => <a key={href} href={href} onClick={() => setOpen(false)}>{label}</a>)}
      </nav>
      <a className="cta" href="/playground">Try playground <ArrowUpRight /></a>
    </div>
  </header>;
}

function Example() {
  return <figure className="sample">
    <figcaption><MessageSquare size={19} />A job offer <span>Example case</span></figcaption>
    <div className="sample-body">
      <div className="flex items-start gap-3">
        <UserRound className="avatar" size={36} />
        <div className="min-w-0">
          <b>Sender</b> <small>Message 4</small>
          <blockquote>Send a refundable registration fee of <mark>₹499.99</mark> before I can release your offer letter.</blockquote>
        </div>
      </div>
      <div className="reading">
        <span>Participant intent</span><strong>Suspected fraud attempt</strong>
      </div>
      <h3>Investigation checklist</h3>
      <div className="finding"><Check />Requested action <b>Pay a fee</b></div>
      <div className="finding"><Check />Financial demand <b>₹499.99</b></div>
      <div className="source"><Link2 size={17} />Source · Message 4 <span>Awaiting review</span></div>
    </div>
  </figure>;
}

function Home() {
  return <>
    <section className="hero wrap">
      <div className="headline">
        <h1>Turn suspicious conversations into <em>clear evidence.</em></h1>
        <p>ScamBait AI connects the details across calls and messages. See what was requested, who needs help and which claims still need review.</p>
        <div className="actions">
          <a className="cta" href="/playground">Try the playground <ArrowRight /></a>
          <a className="outline-link" href="#process">See how it works</a>
        </div>
        <small>Explore a fictional case. No real calls or messages.</small>
      </div>
      <div className="showcase"><Example /></div>
    </section>
    <section className="channel-band" id="channels" aria-label="Supported channels">
      <div className="wrap">
        {channels.map(([Icon, name, text]) => <div key={name}><Icon /><div><b>{name}</b><small>{text}</small></div></div>)}
      </div>
      <p>Live channels require separate configuration. The playground runs in isolation.</p>
    </section>
    <section id="process" className="wrap block-section">
      <p className="kicker">How it works</p>
      <h2>From the first message to a report</h2>
      <ol>{steps.map(([title, text], i) => <li key={title}><span>0{i+1}</span><h3>{title}</h3>{text}</li>)}</ol>
    </section>
    <section id="features" className="wrap block-section">
      <p className="kicker">Inside the investigation</p>
      <h2>One request, two very different meanings</h2>
      <div className="contrast">
        <article><strong>“Pay a registration fee to get the job.”</strong>
          <h3>Check the request</h3><p>The checklist can flag an advance fee and link the amount to its source. A demand alone does not establish a payment.</p></article>
        <article><strong>“They asked me for a fee. ये असली है क्या?”</strong>
          <h3>Help the person asking</h3><p>Reported speech can shift the response to verification guidance. Try English, Hindi or Hinglish and watch how context changes the advice.</p></article>
      </div>
      <div className="follow">
        <div><h3>Check a connection</h3><p>A shared payment handle or similar script can link cases for review. A match alone cannot establish a common identity.</p>
          <h3>Keep a traceable record</h3><p>Open the original message to confirm, reject or correct extracted details. Changes can update related cases and the next report version.</p></div>
        <figure className="excerpt">
          <figcaption><FileText size={20} />Example report excerpt</figcaption>
          <dl>{[['Source', 'Job offer · Message 4'], ['Amount requested', '₹499.99'], ['Payment made', 'Unknown'], ['Evidence status', 'Extracted, awaiting review']].map(
            ([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>
        </figure>
      </div>
    </section>
    <section className="wrap block-section">
      <div className="try">
        <div><h2>See an investigation unfold.</h2><p>Choose a fictional conversation to explore step by step.</p></div>
        <div>{scenarios.map(([key, name]) =>
          <a key={key} href={'/playground?scenario=' + key}>{name}<ChevronRight size={18} /></a>)}</div>
      </div>
      <div className="responsible"><HelpCircle className="shrink-0" /><p><b>Use the findings as a starting point.</b> Automated assessments can be wrong. Only enter fictional or redacted text. ScamBait AI does not verify accounts, recover money or file complaints. <a href="/privacy">Privacy details</a></p></div>
    </section>
  </>;
}

function Information({ path }: { path: string }) {
  if (path === '/contact') return <>
    <h1>Contact the project</h1><p>For questions about ScamBait AI or feedback on the playground, see the maintainer’s public profile for available contact options.</p>
    <a className="cta" href="https://github.com/diyaavirmani">diyaavirmani on GitHub <ArrowUpRight /></a>
    <h2>Keep personal details private</h2><p>Do not post real messages, account numbers, passwords or payment details. For a technical issue, describe the page and steps using a fictional example.</p>
  </>;
  if (path === '/privacy') return <>
    <h1>Privacy</h1><p>Use fictional examples in the playground. Redaction can miss details. Never enter credentials, payment secrets or personal records.</p>
    <h2>What the service uses</h2><p>The server processes messages, extracted observations, review decisions and reports. The playground uses an essential session cookie and keeps a case reference in your tab to resume after refresh. This website uses no advertising or visitor analytics.</p>
    <h2>Who can see the information</h2><p>Playground sessions are isolated from operator cases and cannot send calls or messages. Offline simulation uses local rules and scripted responses. On provider-enabled installations, redacted context can go to Cerebras or OpenAI. Operators can inspect and review cases received through configured channels.</p>
    <h2>Retention and deletion</h2><p>Playground sessions expire after one hour by default. Reset clears access and initiates session cleanup. Restarting an in-memory demo clears its data. Persistent installations use separate retention settings and cleanup procedures. Downloaded reports stay on your device.</p>
  </>;
  if (path === '/terms') return <>
    <h1>Terms of use</h1><p>Use the playground for fictional investigations. Only process communications you are authorised to handle and respect consent and requests to stop.</p>
    <h2>Review before relying on results</h2><p>Classification, links between cases and suggested actions can be incomplete or incorrect. Check the sources before acting. This project cannot establish guilt, authenticate a bank, or guarantee prevention or recovery of a loss.</p>
    <h2>Responsible use</h2><p>Do not submit secrets, contact people identified in a report without authority, or use the service to harass anyone. Keep exported material private. Installation operators are responsible for access, retention and applicable local requirements.</p>
  </>;
  return <><p className="kicker">404</p><h1>Page not found</h1><p>This address doesn’t lead to a page in ScamBait AI.</p></>;
}

export function PublicSite({ path }: { path: string }) {
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id) document.getElementById(id)?.scrollIntoView();
  }, []);
  return <div className="site">
    <Header />
    <main>{path === '/' ? <Home /> : <article className="wrap info">
      <Information path={path} />
      <div className="actions"><a className="outline-link" href="/">Return home</a><a className="cta" href="/playground">Open playground</a></div>
    </article>}</main>
    <footer><div className="wrap"><Brand /><nav aria-label="Footer">{[['Home', '/'], ['Playground', '/playground'], ...navigation.slice(1,2), ...links].map(
      ([label, href]) => <a key={href} href={href}>{label}</a>)}</nav></div></footer>
  </div>;
}
