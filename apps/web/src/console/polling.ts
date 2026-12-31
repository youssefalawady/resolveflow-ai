import { useEffect, useState } from 'react'

import { locale, t } from './language'

const POLL_MS = 1500

/** Load now and again every moment: the latest value, and why the last load failed. */
export function usePolling<T>(load: () => Promise<T>, deps: unknown[]): [T | null, string | null] {
  const [value, setValue] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    const tick = () =>
      load()
        .then((next) => {
          if (alive) {
            setValue(next)
            setError(null)
          }
        })
        .catch((e: Error) => alive && setError(e.message))
    void tick()
    const timer = setInterval(tick, POLL_MS)
    return () => {
      alive = false
      clearInterval(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  return [value, error]
}

export function since(iso: string): string {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000))
  if (seconds < 60) return t(`${seconds}s ago`, `من ${seconds} ثانية`)
  if (seconds < 3600) {
    const minutes = Math.round(seconds / 60)
    return t(`${minutes}m ago`, `من ${minutes} دقيقة`)
  }
  return new Date(iso).toLocaleString(locale(), { dateStyle: 'medium', timeStyle: 'short' })
}
