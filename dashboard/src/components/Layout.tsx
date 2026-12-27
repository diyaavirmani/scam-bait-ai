import React, { useLayoutEffect, useRef, useState } from 'react';
import { Brand } from './Brand';
import type { SystemStatus } from '../lib/health';
import { LayoutDashboard, MessagesSquare, PhoneCall, ShieldAlert, Network, FolderArchive, Cpu, FlaskConical, ArrowUpRight, ChevronLeft, ChevronRight, Inbox, Info, AlertTriangle, AlertCircle } from 'lucide-react';

export const NAV = [
  { path: '/dashboard', label: 'Overview', icon: LayoutDashboard },
  { path: '/chats', label: 'Live Chats', icon: MessagesSquare },
  { path: '/calls', label: 'Calls', icon: PhoneCall },
  { path: '/intel', label: 'Intelligence', icon: ShieldAlert },
  { path: '/networks', label: 'Network Leads', icon: Network },
  { path: '/cases', label: 'Cases and Export', icon: FolderArchive },
  { path: '/system', label: 'System Status', icon: Cpu },
];

interface LayoutProps {
  children: React.ReactNode;
  path: string;
  navigate: (path: string) => void;
  connected: boolean;
  systemStatus: SystemStatus;
  banner?: React.ReactNode;
}

export function Layout({ children, path, navigate, systemStatus, connected, banner }: LayoutProps) {
  const active = useRef<HTMLButtonElement>(null);
  const main = useRef<HTMLElement>(null);
  const rail = useRef<HTMLElement>(null);
  const [edges, setEdges] = useState({ start: true, end: false });
  const measure = () => {
    const nav = rail.current;
    if (nav) setEdges({ start: nav.scrollLeft < 1, end: nav.scrollLeft + nav.clientWidth >= nav.scrollWidth - 1 });
  };
  useLayoutEffect(() => {
    const resize = new ResizeObserver(() => {
      const nav = rail.current;
      const item = active.current;
      if (nav && item && nav.scrollWidth > nav.clientWidth) {
        nav.scrollLeft = item.offsetLeft - (nav.clientWidth - item.offsetWidth) / 2;
      }
      measure();
    });
    resize.observe(rail.current!);
    return () => resize.disconnect();
  }, []);
  const previous = useRef(path);
  useLayoutEffect(() => {
    active.current?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    measure();
    if (previous.current === path) return;
    previous.current = path;
    // A deep link can already have placed focus on a specific transcript message.
    if (main.current?.contains(document.activeElement)) return;
    main.current?.scrollTo(0, 0);
    main.current?.querySelector('h1')?.focus({ preventScroll: true });
  }, [path]);
  const scrollNav = (direction: number) => {
    if (rail.current) rail.current.scrollBy({ left: direction * rail.current.clientWidth * 0.7 });
  };
  return (
    <div className="operator">
      <aside className="operator-nav flex flex-col min-w-0 lg:overflow-y-auto">
        <header className="flex items-center justify-between px-4 pt-3 lg:px-5 lg:py-6 lg:border-b border-slate-100">
          <Brand />
          <div className="lg:hidden"><a href="/playground" className="nav-item playground-link"><FlaskConical size={18} />Playground</a></div>
        </header>
        <div className="flex min-w-0 flex-col-reverse lg:flex-col lg:flex-1">
          <p className="hidden lg:block text-xs uppercase font-semibold tracking-widest text-slate-500 px-6 mt-4">Operator console</p>
          <div className="flex items-center lg:block">
            <button aria-label="Scroll navigation left" className="nav-scroll" disabled={edges.start} onClick={() => scrollNav(-1)}>
              <ChevronLeft size={17} />
            </button>
            <nav aria-label="Dashboard" ref={rail} onScroll={measure} className="relative flex gap-1 px-1 py-2 overflow-x-auto lg:overflow-visible lg:flex-col lg:p-3">
              {NAV.map(item => (
                <button key={item.path} ref={path === item.path ? active : undefined}
                  aria-current={path === item.path ? 'page' : undefined}
                  className="nav-item" onClick={() => navigate(item.path)}>
                  <item.icon size={18} aria-hidden="true" />{item.label}
                </button>
              ))}
            </nav>
            <button aria-label="Scroll navigation right" className="nav-scroll" disabled={edges.end} onClick={() => scrollNav(1)}>
              <ChevronRight size={17} />
            </button>
          </div>
          <div className="hidden lg:block border-t border-slate-100 mx-3 py-4">
            <a href="/playground" className="nav-item playground-link">
              <FlaskConical size={18} />Playground<ArrowUpRight className="ml-auto" size={16} />
            </a>
          </div>
        </div>
        <div className="px-4 lg:px-6 pb-2.5 lg:py-5 lg:border-t border-slate-100 flex gap-x-3 gap-y-2 flex-wrap lg:flex-col items-center justify-between lg:items-start text-xs">
          <div role="status" className={'inline-flex gap-2 items-center font-semibold rounded-full border px-3 py-1.5 ' + STATUS_TONE[systemStatus]}>
            <span className="w-2 h-2 rounded-full bg-current" />System {systemStatus}
          </div>
          <span className="text-slate-600">{connected ? 'Live updates on' : 'Reconnecting to stream'}</span>
        </div>
      </aside>
      <main ref={main} className="min-w-0 overflow-y-auto">
        <div className="max-w-[1440px] mx-auto p-4 sm:p-6 xl:p-8">{banner}{children}</div>
      </main>
    </div>
  );
}

const STATUS_TONE: Record<SystemStatus, string> = {
  'Local demo': 'text-green-800 bg-green-50 border-green-200', Checking: 'text-slate-700 bg-slate-50', Unknown: 'text-slate-700 bg-slate-50', Operational: 'text-green-800 bg-green-50 border-green-200',
  Degraded: 'text-amber-800 bg-amber-50', Offline: 'text-rose-800 bg-rose-50',
};

export const PageHeader = ({ title, subtitle, action }: {
  title: string; subtitle: string; connected: boolean; action?: React.ReactNode;
}) => (
  <header className="flex flex-wrap gap-3 justify-between items-center mb-5 surface p-4 sm:p-6">
    <div className="flex-1 basis-72">
      <h1 className="text-2xl leading-tight font-bold tracking-tight" tabIndex={-1}>{title}</h1>
      <p className="text-slate-600 text-sm mt-1.5 max-w-3xl">{subtitle}</p>
    </div>
    {action}
  </header>
);

export const Panel = ({ id, title, right, children, className = '' }: {
  id?: string; title?: string; right?: React.ReactNode; children: React.ReactNode; className?: string;
}) => (
  <section id={id} className={`surface p-4 xl:p-5 ${className}`}>
    {title && (
      <div className="flex flex-wrap gap-2 justify-between items-center mb-4">
        <h2 tabIndex={id ? -1 : undefined} className="text-base font-bold tracking-tight">{title}</h2>
        {right}
      </div>
    )}
    {children}
  </section>
);

export const Notice = ({ tone, children }: { tone: 'warn' | 'error' | 'info'; children: React.ReactNode }) => {
  const [Icon, cls] = ({
    error: [AlertCircle, 'bg-red-50 border-red-200 text-red-900'],
    warn: [AlertTriangle, 'bg-amber-50 border-amber-200 text-amber-950'],
    info: [Info, 'bg-slate-100 border-slate-300 text-slate-700'],
  } as const)[tone];
  return (
    <div role={tone === 'error' ? 'alert' : undefined} className={`flex gap-2.5 mb-4 px-3 py-2.5 rounded-lg border text-sm ${cls}`}>
      <Icon aria-hidden="true" size={17} className="shrink-0 mt-0.5" /><div>{children}</div>
    </div>
  );
};

export const Empty = ({ text = 'Waiting for the first message', hint }: { text?: string; hint?: string }) => (
  <div className="flex flex-col items-center justify-center py-7 text-center gap-1.5">
    <Inbox className="text-slate-500 mb-1" size={24} aria-hidden="true" />
    <span className="text-sm font-semibold text-slate-700">{text}</span>
    {hint && <span className="text-[13px] text-slate-600 max-w-sm">{hint}</span>}
  </div>
);
