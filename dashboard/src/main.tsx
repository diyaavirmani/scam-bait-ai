import React from 'react'
import ReactDOM from 'react-dom/client'
import { Playground } from './playground/Playground'
import App from './App.tsx'
import './index.css'

// Public visitors never mount the operator store or subscribe to operator events.
const Page = window.location.pathname.replace(/\/+$/, '') === '/playground' ? Playground : App
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <Page />
  </React.StrictMode>,
)
