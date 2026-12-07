import { useEffect, useRef, useState } from 'react'
import { api, FACE_TEXT, fmtDur, toast } from './api'
import { flow, media, snap, stopMedia } from './media'

const ENDED_TEXT = {
  violation_limit: 'Your test was submitted automatically after repeated violations.',
  proctor: 'Your test was ended by a proctor.',
  time_up: 'Time is up. Your test was submitted.',
}

// The exam page. It shows questions and reports what the browser sees.
// The server decides: the time left, violations, auto-submit, scoring and face detection.
export default function Exam({ arg: sid }) {
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const [i, setI] = useState(0)
  const [answers, setAnswers] = useState({})
  const [left, setLeft] = useState(0)
  const [viol, setViol] = useState(0)
  const [face, setFace] = useState({ text: 'Checking…', cls: '' })
  const [banner, setBanner] = useState(null)
  const [fsOverlay, setFsOverlay] = useState(false)
  const rt = useRef({ ended: false, sim: null, busy: false, seen: 0, last: {}, hide: 0 })
  const video = useRef(null)

  // 1. Begin (or resume) the exam on the server, then get the camera and microphone.
  useEffect(() => {
    let alive = true
    ;(async () => {
      try {
        const p = await api(`/sessions/${sid}/begin`, 'POST')
        if (!alive) return
        if (p.settings.require_webcam && !media.cam) {
          try { media.cam = await navigator.mediaDevices.getUserMedia({ video: true }) } catch { /* recorded as a detection failure */ }
        }
        if (!media.mic) {
          try { media.mic = await navigator.mediaDevices.getUserMedia({ audio: true }) } catch { /* noise detection stays off */ }
        }
        flow.examSid = sid
        rt.current.seen = (p.messages || []).length
        setAnswers(p.answers || {}); setLeft(p.time_left_s); setViol(p.violations); setData(p)
      } catch (e) { if (alive) setErr(e.message) }
    })()
    return () => { alive = false }
  }, [sid])

  useEffect(() => { if (data && video.current && media.cam) video.current.srcObject = media.cam }, [data])

  // 2. Monitoring: browser events, camera frames, and a regular check with the server.
  useEffect(() => {
    if (!data) return undefined
    const R = rt.current
    R.ended = false
    const timers = []
    const ac = new AbortController()
    const on = (type, fn) => document.addEventListener(type, fn, { signal: ac.signal })
    const show = (text, info) => { setBanner({ text, info }); clearTimeout(R.bt); R.bt = setTimeout(() => setBanner(null), 7000) }

    const finish = (state) => {
      if (R.ended) return
      R.ended = true; ac.abort(); timers.forEach(clearInterval); clearTimeout(R.bt)
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
      stopMedia(); flow.examSid = null; flow.flash = ENDED_TEXT[state.end_reason] || ''
      location.hash = 'result-' + sid
    }
    R.finish = finish

    const poll = async () => {
      if (R.ended) return
      try {
        const s = await api(`/sessions/${sid}/state`)
        setLeft(s.time_left_s); setViol(s.violations)
        ;(s.messages || []).slice(R.seen).forEach((m) => show('Proctor: ' + m.text, true))
        R.seen = (s.messages || []).length
        if (s.ended) finish(s)
      } catch { /* a network hiccup: the next check will retry */ }
    }
    R.poll = poll

    const violate = async (type, detail, duration) => {
      if (R.ended) return
      const now = Date.now()
      if (R.last[type] && now - R.last[type] < 1500) return
      R.last[type] = now
      try {
        const r = await api(`/sessions/${sid}/violations`, 'POST', { type, detail, duration_seconds: duration })
        setViol(r.violations); show(r.message)
        if (r.ended) finish(await api(`/sessions/${sid}/state`))
      } catch (e) { if (e.status === 409) poll() }
    }

    const sendFrame = async () => {
      if (R.ended || R.busy) return
      R.busy = true
      try {
        const v = video.current
        if (media.cam && v && !v.videoWidth && !R.sim) return          // the camera is still starting
        let r
        if (media.cam && v && !R.sim) r = await api(`/sessions/${sid}/frames`, 'POST', { image: snap(v) })
        else {
          const state = R.sim || 'DETECTION_UNAVAILABLE'
          await api(`/sessions/${sid}/samples`, 'POST', { state, reason: R.sim ? 'demo_control' : 'camera_unavailable' })
          r = { state, faces: 1 }
        }
        const warn = r.head || r.faces > 1 || (r.similarity != null && r.similarity < 0.55)
        setFace({
          text: (FACE_TEXT[r.state] || r.state) + (r.reason ? ' (' + r.reason.replace('_', ' ') + ')' : '') + (r.head ? ' · head turned' : '') + (r.faces > 1 ? ' · ' + r.faces + ' faces' : ''),
          cls: r.state === 'FACE_PRESENT' && !warn ? 'ok' : r.state === 'FACE_ABSENT' ? 'bd' : 'wa',
        })
      } catch (e) { if (e.status === 409) poll() } finally { R.busy = false }
    }
    R.sendFrame = sendFrame

    on('visibilitychange', () => {
      if (document.hidden) R.hide = Date.now()
      else if (R.hide) { const d = (Date.now() - R.hide) / 1000; R.hide = 0; violate('TAB_SWITCH', 'Left the exam tab for ' + fmtDur(d), d) }
    })
    on('fullscreenchange', () => {
      const out = !document.fullscreenElement && data.settings.require_fullscreen
      setFsOverlay(out)
      if (out) violate('FULLSCREEN_EXIT', 'Left full-screen mode')
    })
    on('keydown', (e) => {
      const k = e.key.toLowerCase()
      const blocked = ((e.ctrlKey || e.metaKey) && ['c', 'v', 'x', 'a', 'p', 's', 'u', 'f', 'g'].includes(k)) ||
        (e.ctrlKey && e.shiftKey && ['i', 'j', 'c'].includes(k)) || ['f12', 'printscreen', 'f5'].includes(k)
      if (blocked) { e.preventDefault(); violate('PROHIBITED_KEY', (e.ctrlKey ? 'Ctrl+' : '') + (e.shiftKey ? 'Shift+' : '') + e.key) }
    })
    ;['copy', 'paste', 'cut', 'contextmenu'].forEach((t) => on(t, (e) => { e.preventDefault(); violate('COPY_PASTE', t) }))

    timers.push(setInterval(() => setLeft((l) => Math.max(0, l - 1)), 1000))
    timers.push(setInterval(sendFrame, 2000))
    timers.push(setInterval(poll, 3000))

    const AudioCtx = window.AudioContext || window.webkitAudioContext
    let audio = null
    if (media.mic && AudioCtx) {                         // loud noise for 3 seconds in a row is recorded
      audio = new AudioCtx()
      const analyser = audio.createAnalyser()
      const buf = new Float32Array(analyser.fftSize)
      audio.createMediaStreamSource(media.mic).connect(analyser)
      let since = 0, cool = 0
      timers.push(setInterval(() => {
        analyser.getFloatTimeDomainData(buf)
        const rms = Math.sqrt(buf.reduce((a, b) => a + b * b, 0) / buf.length), now = Date.now()
        if (rms > 0.15 && now > cool) {
          since = since || now
          if (now - since >= 3000) { violate('NOISE', 'Loud noise', (now - since) / 1000); since = 0; cool = now + 10000 }
        } else if (rms <= 0.15) since = 0
      }, 250))
    }
    return () => { ac.abort(); timers.forEach(clearInterval); clearTimeout(R.bt); if (audio) audio.close().catch(() => {}) }
  }, [data, sid])

  useEffect(() => { if (data && left === 0) rt.current.poll?.() }, [left, data])

  const pick = async (q, k) => {
    setAnswers((a) => ({ ...a, [q.id]: k }))
    try { await api(`/sessions/${sid}/answers`, 'PUT', { question_id: q.id, choice: k }) } catch (e) { toast(e.message) }
  }
  const submit = async () => {
    if (!confirm('Submit your exam now?')) return
    try { rt.current.finish(await api(`/sessions/${sid}/submit`, 'POST')) } catch (e) { toast(e.message) }
  }
  const simulate = (state) => { rt.current.sim = state; rt.current.sendFrame?.() }

  if (err) return <div className="card"><h2>Cannot start the exam</h2><p className="bd">{err}</p><a className="btn" href="#home">Back</a></div>
  if (!data) return <p className="mu">Starting the exam…</p>
  const q = data.questions[i]
  return (
    <>
      {banner && <div id="banner" className={banner.info ? 'info' : ''}>{banner.text}</div>}
      <div className="card row">
        <h3 style={{ margin: 0 }}>{data.settings.title}</h3><span className="badge ok">● Monitoring active</span>
        <span className="sp" />Time left <b id="tm" style={{ fontSize: 20 }}>{Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}</b>
      </div>
      <div className="ex">
        <div className="card" id="qa">
          <h3>Question {i + 1} of {data.questions.length}</h3>
          <p style={{ fontSize: 18 }}>{q.text}</p>
          {q.options.map((o, k) => <button key={k} className={`opt ${answers[q.id] === k ? 'sel' : ''}`} onClick={() => pick(q, k)}>{'ABCDEF'[k]}. {o}</button>)}
          <div className="row">
            <button className="btn" id="pr" disabled={i === 0} onClick={() => setI(i - 1)}>Previous</button>
            <button className="btn" id="nx" disabled={i >= data.questions.length - 1} onClick={() => setI(i + 1)}>Next</button>
            <span className="sp" /><button className="btn p" id="sub" onClick={submit}>Submit exam</button>
          </div>
          <div>{data.questions.map((x, n) => <span key={x.id} className={`nv ${answers[x.id] !== undefined ? 'done' : ''} ${n === i ? 'cur' : ''}`} onClick={() => setI(n)}>{n + 1}</span>)}</div>
        </div>
        <div>
          <div className="card">
            <h3>Camera</h3>
            {media.cam ? <video ref={video} autoPlay muted playsInline className="mirror" /> : <div className="ph">No camera. Recorded as a detection failure.</div>}
            <p className="sm">Status <span id="fc" className={`badge ${face.cls}`}>{face.text}</span></p>
            <p className="sm mu">Violations <b id="vc">{viol} of {data.max_violations}</b> · Microphone <b>{media.mic ? 'on' : 'off'}</b></p>
          </div>
          <details className="demo">
            <summary>Demo controls (for presentations)</summary>
            <p className="sm mu">Send a simulated detector result instead of the real camera.</p>
            <div className="row">
              <button className="btn" onClick={() => simulate('FACE_ABSENT')}>Move out of view</button>
              <button className="btn" onClick={() => simulate('FACE_PRESENT')}>Face visible</button>
              <button className="btn" onClick={() => simulate('DETECTION_UNAVAILABLE')}>Camera failure</button>
              <button className="btn" onClick={() => simulate(null)}>Use real camera</button>
            </div>
          </details>
        </div>
      </div>
      {fsOverlay && (
        <div id="fsov"><div><h2>Return to full screen</h2><p>Leaving full screen was recorded. Please continue in full screen.</p>
          <button className="btn p" onClick={() => document.documentElement.requestFullscreen().catch(() => {})}>Return to full screen</button></div></div>
      )}
    </>
  )
}