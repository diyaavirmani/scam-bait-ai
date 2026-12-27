import { lazy, StrictMode, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import { PublicSite } from './PublicSite';
import './index.css';

const Dashboard = lazy(() => import('./App'));
const Playground = lazy(() => import('./playground/Playground').then(m => ({ default: m.Playground })));
const path = window.location.pathname.replace(/\/+$/, '') || '/';
const operator = ['/dashboard', '/overview', '/chats', '/calls', '/intel', '/networks', '/cases', '/export', '/system'];

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Suspense fallback={<p role="status" className="p-8 text-center">Opening workspace…</p>}>
      {path === '/playground' ? <Playground /> : operator.includes(path) ? <Dashboard /> : <PublicSite path={path} />}
    </Suspense>
  </StrictMode>,
);
