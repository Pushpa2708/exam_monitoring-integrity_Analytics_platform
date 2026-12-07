// Talks to the Flask backend. The token lives in sessionStorage, so closing the tab signs you out.
let token = sessionStorage.getItem('eg_token')

export const auth = {
  get token() { return token },
  get user() { try { return JSON.parse(sessionStorage.getItem('eg_user')) } catch { return null } },
  save(t, user) { token = t; sessionStorage.setItem('eg_token', t); sessionStorage.setItem('eg_user', JSON.stringify(user)) },
  clear() { token = null; sessionStorage.clear() },
}

export async function api(path, method = 'GET', body) {
  const res = await fetch('/api' + path, {
    method,
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  let data = {}
  try { data = await res.json() } catch { /* empty body */ }
  if (res.status === 401 && token) { auth.clear(); window.dispatchEvent(new Event('eg-logout')) }
  if (!res.ok) throw Object.assign(new Error(data.error || 'Error ' + res.status), { status: res.status })
  return data
}

export const toast = (message) => window.dispatchEvent(new CustomEvent('eg-toast', { detail: message }))
export const fmtTime = (iso) => iso ? new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '–'
export const fmtDur = (s) => !s ? '–' : s >= 60 ? Math.floor(s / 60) + 'm ' + Math.round(s % 60) + 's' : Math.round(s * 10) / 10 + 's'

export const LABEL = {
  TAB_SWITCH: 'Left the exam tab', FULLSCREEN_EXIT: 'Left full-screen mode', COPY_PASTE: 'Copy, paste or right-click blocked',
  PROHIBITED_KEY: 'Prohibited key pressed', NOISE: 'Loud noise', FACE_ABSENT: 'Face not visible', FACE_PRESENT: 'Face visible',
  HEAD_TURN: 'Head turned sideways', MULTIPLE_FACES: 'More than one face', FACE_MISMATCH: 'Face may not match enrolled photo',
  DETECTION_UNAVAILABLE: 'Camera or detector problem', MONITORING_STARTED: 'Monitoring started', MONITORING_STOPPED: 'Monitoring stopped',
  MONITORING_INTERRUPTED: 'Monitoring interrupted', EXAM_SUBMITTED: 'Exam ended', PROCTOR_WARNING: 'Warning from proctor', PHONE_DETECTED: 'Phone detected', EXAM_TERMINATED: 'Terminated by proctor',
}
export const FACE_TEXT = { FACE_PRESENT: 'Face visible', FACE_ABSENT: 'Face not visible', DETECTION_UNAVAILABLE: 'Camera or detector problem' }