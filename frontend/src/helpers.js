import { useCallback, useEffect, useRef, useState } from 'react'

export const levelClass = (l) => ({ Low: 'ok', Medium: 'wa', High: 'bd' }[l] || '')
export const go = (hash) => { location.hash = hash }

// Loads data when the page opens (and again every `every` ms if given).
export function useLoad(loader, deps = [], every = 0) {
  const [state, setState] = useState({ data: null, error: '' })
  const ref = useRef(loader)
  ref.current = loader
  const load = useCallback(async () => {
    try { setState({ data: await ref.current(), error: '' }) }
    catch (e) { setState((s) => ({ ...s, error: e.message })) }
  }, [])
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, deps)
  useEffect(() => {
    if (!every) return undefined
    const id = setInterval(load, every)
    return () => clearInterval(id)
  }, [every, load])
  return [state.data, load, state.error]
}