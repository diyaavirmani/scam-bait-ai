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

const ALIASES: Record<string, string> = { '/overview': '/', '/export': '/cases' };

function currentPath() {
  const p = window.location.pathname.replace(/\/+$/, '') || '/';
  const path = ALIASES[p] || p;
  return NAV.some((n) => n.path === path) ? path : '/';
}

export default function App() {
  const store = useStore();
  const [path, setPath] = useState(currentPath());
  const [selectedCase, setSelectedCase] = useState<string | null>(new URLSearchParams(window.location.search).get('case'));
  useEffect(() => {
    const onPop = () => setPath(currentPath());
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);
  const navigate = (p: string) => {
    window.history.pushState(null, '', p);
    setPath(p);
  };
  const openCase = (id: string) => {
    setSelectedCase(id);
    window.history.pushState(null, '', '/cases?case=' + id);
    setPath('/cases');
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
    <Layout path={path} navigate={navigate} connected={store.connected} banner={banner}>
      {path === '/' && <Overview store={store} />}
      {path === '/chats' && <LiveChats store={store} />}
      {path === '/calls' && <Calls store={store} />}
      {path === '/intel' && <Intelligence store={store} />}
      {path === '/networks' && <Networks store={store} openCase={openCase} />}
      {path === '/cases' && <Cases store={store} selected={selectedCase} select={setSelectedCase} />}
      {path === '/system' && <System store={store} />}
    </Layout>
  );
}
