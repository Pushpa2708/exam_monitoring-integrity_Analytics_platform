import { useEffect, useState } from 'react'

export const Badge = ({ children, cls = '' }) => <span className={`badge ${cls}`}>{children}</span>

export function StatusBadge({ s }) {
  if (s.exam_status === 'IN_PROGRESS') {
    const stopped = s.monitoring_status === 'INTERRUPTED'
    return <Badge cls={stopped ? 'bd' : 'ok'}>{stopped ? 'Interrupted' : '● Live'}</Badge>
  }
  const text = { READY: 'Preparing', SUBMITTED: 'Submitted', AUTO_SUBMITTED: 'Auto-submitted', TERMINATED: 'Terminated' }[s.exam_status] || s.exam_status
  return <Badge cls={s.exam_status === 'TERMINATED' ? 'bd' : ''}>{text}</Badge>
}

export function Toaster() {
  const [items, setItems] = useState([])
  useEffect(() => {
    const onToast = (e) => {
      const id = Math.random()
      setItems((x) => [...x, { id, text: e.detail }])
      setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), 4500)
    }
    window.addEventListener('eg-toast', onToast)
    return () => window.removeEventListener('eg-toast', onToast)
  }, [])
  return <div id="toast">{items.map((i) => <div key={i.id}>{i.text}</div>)}</div>
}