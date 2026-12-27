import { useEffect, useState } from 'react';
import { Layout, NAV, Notice } from './components/Layout';
import { useStore } from './lib/store';
import { Overview } from './pages/Overview';
import { LiveChats } from './pages/LiveChats';
import { Calls } from './pages/Calls';
import { Intelligence } from './pages/Intelligence';
import { Networks } from './pages/Networks';
import { Cases } from './pages/Cases';
import { System } from './pages/System';

const ALIASES: Record<string, string> = { '/overview': '/dashboard', '/export': '/cases' };

function currentPath(url: URL) {
  const p = url.pathname.replace(/\/+$/, '') || '/';
  const path = ALIASES[p] || p;
  return NAV.some((n) => n.path === path) ? path : '/dashboard';
}

export default function App() {
  const store = useStore();
  const [url, setUrl] = useState(() => new URL(window.location.href));
  const path = currentPath(url);
  // Search stays in memory. Never put a pasted evidence value in browser history.
  const [caseSearch, setCaseSearch] = useState('');
  useEffect(() => {
    const item = NAV.find(entry => entry.path === path);
    if (item) document.title = item.label + ' | ScamBait AI';
  }, [path]);
  useEffect(() => {
    const onPop = () => setUrl(new URL(window.location.href));
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);
  const navigate = (target: string, replace = false) => {
    const next = new URL(target, window.location.href);
    if (next.href === window.location.href) return;
    if (replace) window.history.replaceState(null, '', next);
    else window.history.pushState(null, '', next);
    setUrl(next);
  };
  const openCase = (id: string, message?: number, replace = false) => {
    const next = new URL('/cases', url);
    if (path === '/cases') {
      next.search = url.search;
      next.hash = url.hash;
    }
    next.searchParams.set('case', id);
    if (message != null) next.searchParams.set('message', String(message));
    else next.searchParams.delete('message');
    navigate(next.href, replace);
  };
  const filterCases = (changes: Record<string, string>) => {
    const next = new URL(url);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.searchParams.set(key, value);
      else next.searchParams.delete(key);
    }
    next.searchParams.delete('case');
    next.searchParams.delete('message');
    navigate(next.href);
  };
  const banner = (
    <>
      {store.health && store.health.dashboard_auth === false && (
        <Notice tone="warn">
          Demo mode: this dashboard has no access token, so anyone with the link can read it. Use synthetic
          conversations only. Set DASHBOARD_TOKEN before any real conversation reaches this server.
        </Notice>
      )}
      {store.loadError && (
        <Notice tone="error">
          Dashboard data could not be loaded ({store.loadError}). Figures and lists may be incomplete.{' '}
          <button onClick={store.retry} className="underline font-semibold">Retry</button>
        </Notice>
      )}
    </>
  );
  return (
    <Layout path={path} navigate={target => { if (target !== path) navigate(target); }} connected={store.connected} systemStatus={store.systemStatus} banner={banner}>
      {path === '/dashboard' && <Overview store={store} />}
      {path === '/chats' && <LiveChats store={store} />}
      {path === '/calls' && <Calls store={store} />}
      {path === '/intel' && <Intelligence store={store} />}
      {path === '/networks' && <Networks store={store} openCase={openCase} />}
      {path === '/cases' && <Cases store={store} params={url.searchParams} filter={filterCases}
        search={caseSearch} setSearch={setCaseSearch}
        selected={url.searchParams.get('case')} message={url.searchParams.get('message')} select={openCase} />}
      {path === '/system' && <System store={store} />}
    </Layout>
  );
}
