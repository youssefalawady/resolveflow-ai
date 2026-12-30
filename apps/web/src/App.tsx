import { useEffect, useState } from 'react'

import { direction, useLanguage } from './console/language'
import { Staff } from './console/Staff'
import { Store } from './console/Store'
import { VoiceLab } from './voice-lab/VoiceLab'

type Health = 'checking' | 'online' | 'offline'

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

function StaffPage() {
  return <Staff health={useHealth()} />
}

/** Two separate pages: the store for customers, and /staff for the company. */
export default function App() {
  const language = useLanguage()
  useEffect(() => {
    document.documentElement.lang = language
    document.documentElement.dir = window.location.pathname === '/voice-lab' ? 'ltr' : direction()
  }, [language])
  const path = window.location.pathname
  if (path === '/voice-lab') return <VoiceLab />
  if (path === '/staff' || path === '/cases') return <StaffPage />
  return <Store />
}
