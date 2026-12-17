import { useEffect, useState } from 'react'

import { Conversation } from './console/Conversation'
import { Operations } from './console/Operations'
import { VoiceLab } from './voice-lab/VoiceLab'

type Health = 'checking' | 'online' | 'offline'

const PAGES = [
  { path: '/', label: 'Live demo' },
  { path: '/cases', label: 'Cases & agents' },
  { path: '/voice-lab', label: 'Voice lab' },
]

function useHealth(): Health {
  const [health, setHealth] = useState<Health>('checking')
  useEffect(() => {
    let alive = true
    const check = () =>
      fetch('/api/health/ready')
        .then((response) => alive && setHealth(response.ok ? 'online' : 'offline'))
        .catch(() => alive && setHealth('offline'))
    void check()
    const timer = setInterval(check, 10000)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [])
  return health
}

function LiveDemo() {
  const [caseId, setCaseId] = useState<string | null>(null)
  return (
    <div className="split">
      <Conversation onCase={setCaseId} />
      <Operations focus={caseId} live />
    </div>
  )
}

export default function App() {
  const [path, setPath] = useState(window.location.pathname)
  const health = useHealth()
  useEffect(() => {
    const back = () => setPath(window.location.pathname)
    window.addEventListener('popstate', back)
    return () => window.removeEventListener('popstate', back)
  }, [])
  const go = (next: string) => {
    window.history.pushState(null, '', next)
    setPath(next)
  }
  if (path === '/voice-lab') return <VoiceLab />
  return (
    <div className="console">
      <nav className="topbar" aria-label="Main">
        <strong className="brand">
          ResolveFlow <span>AI</span>
        </strong>
        {PAGES.map((page) => (
          <a
            key={page.path}
            href={page.path}
            className={path === page.path ? 'tab tab--on' : 'tab'}
            onClick={(event) => {
              if (page.path === '/voice-lab') return
              event.preventDefault()
              go(page.path)
            }}
          >
            {page.label}
          </a>
        ))}
        <span className={`health health--${health}`}>API {health}</span>
      </nav>
      {/* The live demo stays mounted, so switching pages keeps the conversation. */}
      <div className={path === '/cases' ? 'hidden' : undefined}>
        <LiveDemo />
      </div>
      {path === '/cases' && <Operations />}
    </div>
  )
}
