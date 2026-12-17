import { useEffect, useReducer, useState } from 'react'
import { apiEngine, type Lang } from './engine'
import { Azure, Scribe } from './media'
import { Call } from './session'

export function useVoiceCall() {
  const [, refresh] = useReducer((n) => n + 1, 0)
  const [call, setCall] = useState<Call>()
  useEffect(() => {
    const end = () => call?.stop()
    window.addEventListener('pagehide', end)
    return () => {
      window.removeEventListener('pagehide', end)
      end()
    }
  }, [call])
  return {
    call,
    start(lang: Lang, alias: string, live: boolean, agent: boolean, consent: boolean) {
      if (!consent) return
      call?.stop()
      const session = new Call(
        lang,
        alias,
        apiEngine(alias, agent),
        live ? new Scribe() : null,
        live ? new Azure() : null,
        refresh,
      )
      setCall(session)
      void session.start(consent)
    },
  }
}
