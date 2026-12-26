import React from 'react';
import type { SystemStatus } from '../lib/health';
import { LayoutDashboard, MessagesSquare, PhoneCall, ShieldAlert, Network, FolderArchive, Cpu, FlaskConical } from 'lucide-react';

export const NAV = [
  { path: '/', label: 'Overview', icon: LayoutDashboard },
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

export const Layout = ({ children, path, navigate, systemStatus, banner }: LayoutProps) => (
  <div className="flex flex-col lg:flex-row h-screen bg-slate-50 overflow-hidden">
    <aside className="lg:w-64 bg-white border-r border-slate-200 flex flex-col z-10 shadow-sm shrink-0">
      <div className="hidden lg:flex p-6 border-b border-slate-100 items-center gap-3">
        <div className="w-8 h-8 bg-blue-600 rounded-lg flex items-center justify-center text-white">
          <ShieldAlert size={18} />
        </div>
        <h1 className="font-bold text-slate-800 tracking-tight">ScamBait AI</h1>
      </div>
      <nav className="flex flex-wrap gap-1 lg:block lg:flex-1 p-2 lg:p-4 lg:space-y-1">
        {NAV.map((item) => (
          <button
            key={item.path}
            onClick={() => navigate(item.path)}
            className={`lg:w-full flex items-center gap-1 lg:gap-3 px-2 lg:px-4 py-2 lg:py-3 rounded-lg text-xs lg:text-sm font-medium transition-colors ${
              path === item.path ? 'bg-blue-50 text-blue-700' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
            }`}
          >
            <item.icon size={18} />
            {item.label}
          </button>
        ))}
        <a href="/playground" className="flex items-center gap-1 lg:gap-3 px-2 lg:px-4 py-2 lg:py-3 rounded-lg text-xs lg:text-sm font-semibold text-blue-700 hover:bg-blue-50">
          <FlaskConical size={18} /> Playground
        </a>
      </nav>
      <div className="flex items-center justify-between px-3 py-2 lg:p-4 border-t border-slate-100">
        <span className="lg:hidden font-bold text-sm text-slate-800">ScamBait AI</span>
        <StatusPill status={systemStatus} />
      </div>
    </aside>
    <main className="flex-1 min-w-0 overflow-y-auto bg-slate-50 relative">
      <div className="max-w-7xl mx-auto p-3 lg:p-8">{banner}{children}</div>
    </main>
  </div>
);

const STATUS_TONE: Record<SystemStatus, string> = {
  Checking: 'bg-blue-50 text-blue-700 border-blue-200', Unknown: 'bg-slate-50 text-slate-700 border-slate-200',
  Operational: 'bg-green-50 text-green-700 border-green-200', Degraded: 'bg-yellow-50 text-yellow-800 border-yellow-200',
  Offline: 'bg-red-50 text-red-700 border-red-200',
};

const StatusPill = ({ status }: { status: SystemStatus }) => (
  <div role="status" className={`px-3 py-1.5 rounded-full text-xs font-semibold border inline-flex items-center gap-2 ${STATUS_TONE[status]}`}>
    <span className="w-2 h-2 rounded-full bg-current" />
    System {status}
  </div>
);

export const PageHeader = ({ title, subtitle }: { title: string; subtitle: string; connected: boolean }) => (
  <div className="flex justify-between items-center bg-white p-6 rounded-xl shadow-sm border border-slate-200 mb-6">
    <div>
      <h1 className="text-2xl font-bold text-slate-900 tracking-tight">{title}</h1>
      <p className="text-slate-500 text-sm mt-1">{subtitle}</p>
    </div>
  </div>
);

export const Panel = ({ title, right, children, className = '' }: { title?: string; right?: React.ReactNode; children: React.ReactNode; className?: string }) => (
  <div className={`min-w-0 bg-white rounded-xl shadow-sm border border-slate-200 p-4 sm:p-6 ${className}`}>
    {title && (
      <div className="flex flex-wrap gap-2 justify-between items-center mb-4">
        <h3 className="text-lg font-bold text-slate-800">{title}</h3>
        {right}
      </div>
    )}
    {children}
  </div>
);

export const Notice = ({ tone, children }: { tone: 'warn' | 'error' | 'info'; children: React.ReactNode }) => {
  const cls = tone === 'error' ? 'bg-red-50 border-red-200 text-red-800'
    : tone === 'warn' ? 'bg-yellow-50 border-yellow-200 text-yellow-900' : 'bg-slate-50 border-slate-200 text-slate-600';
  return <div className={`mb-4 px-4 py-3 rounded-lg border text-sm ${cls}`}>{children}</div>;
};

export const Empty = ({ text = 'Waiting for the first message' }: { text?: string }) => (
  <div className="flex flex-col items-center justify-center py-10 text-slate-400 gap-2">
    <div className="w-12 h-12 rounded-full bg-slate-100 flex items-center justify-center">
      <ShieldAlert className="text-slate-300" />
    </div>
    <span className="text-sm font-medium">{text}</span>
  </div>
);
