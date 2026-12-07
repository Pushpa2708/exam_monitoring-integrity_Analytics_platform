import { useEffect, useRef, useState } from 'react'
import { api, auth } from './api'
import { flow, media, snap, stopMedia } from './media'
import { go, useLoad } from './helpers'
import { Badge } from './ui'

const DEMO = [['priya', 'priya123', 'Student (Priya)'], ['aarav', 'aarav123', 'Student (Aarav)'], ['proctor', 'proctor123', 'Proctor (Dr. Rao)']]

export function Login({ onLogin }) {
  const [u, setU] = useState('')
  const [p, setP] = useState('')
  const [err, setErr] = useState('')
  const submit = async (e) => {
    e.preventDefault()
    try {
      const r = await api('/login', 'POST', { username: u, password: p })
      auth.save(r.token, r.user)
      onLogin(r.user)
    } catch (x) { setErr(x.message) }
  }
  return (
    <div className="narrow">
      <h1>ExamGuard</h1>
      <p className="mu">Online exam monitoring and integrity analytics.</p>
      <form className="card" onSubmit={submit}>
        <label className="f">Username</label>
        <input id="u" value={u} onChange={(e) => setU(e.target.value)} autoComplete="username" required />
        <label className="f">Password</label>
        <input id="p" type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete="current-password" required />
        <p><button className="btn p" type="submit">Sign in</button></p>
        <p className="bd sm" id="err">{err}</p>
      </form>
      <div className="card sm">
        <b>Demo accounts</b> (change these before real use)
        {DEMO.map(([user, pass, name]) => (
          <div className="row" key={user}>
            <span style={{ width: 150 }}>{name}</span><code>{user} / {pass}</code>
            <button className="btn" type="button" onClick={() => { setU(user); setP(pass) }}>Fill</button>
          </div>
        ))}
      </div>
    </div>
  )
}

export function Home({ user }) {
  const [data] = useLoad(() => api('/exams'), [])
  if (!data) return <p className="mu">Loading…</p>
  return (
    <>
      <h1>Welcome, {user.name}</h1>
      <p className="mu">Your exams</p>
      {data.exams.map((x) => {
        const a = x.my_attempt
        let action = <a className="btn p" href={`#rules-${x.id}`}>Start exam</a>
        if (a?.exam_status === 'READY') action = <a className="btn p" href={`#enroll-${a.session_id}`}>Continue setup</a>
        else if (a?.exam_status === 'IN_PROGRESS') action = <a className="btn p" href={`#exam-${a.session_id}`}>Resume exam</a>
        else if (a) action = <a className="btn" href={`#result-${a.session_id}`}>View result</a>
        return (
          <div className="card" key={x.id}>
            <h2>{x.title}</h2>
            <p className="mu">{x.question_count} questions · {x.duration_min} minutes · the test ends automatically at violation {x.max_violations}</p>
            {action}
          </div>
        )
      })}
      {!data.exams.length && <div className="card mu">No exams available.</div>}
    </>
  )
}

export function Rules({ arg: examId }) {
  const [data] = useLoad(() => api('/exams'), [])
  const [ok, setOk] = useState(false)
  const x = data?.exams.find((e) => e.id === examId)
  if (!x) return <p className="mu">Loading…</p>
  return (
    <>
      <h1>Rules and regulations</h1>
      <div className="card">
        <h2>{x.title}</h2>
        <ul>
          <li>You have <b>{x.duration_min} minutes</b>. The server keeps the time and submits automatically when it ends.</li>
          <li>Your camera {x.require_webcam ? 'must stay on' : 'may be used'}. Keep your face visible, look at the screen, and be alone.</li>
          <li>{x.require_fullscreen ? <>The exam runs in <b>full screen</b>. Leaving it is a violation.</> : 'Stay on the exam page.'}</li>
          <li>Switching tabs or windows is a violation. At <b>violation {x.max_violations}</b> your test is submitted automatically.</li>
          <li>Copy, paste, right-click and shortcut keys are blocked and recorded. Loud noise is recorded.</li>
          <li>Privacy: your camera image is analysed on the server and <b>never stored</b>. Only event records are kept. The reference face photo is deleted when the exam ends.</li>
          <li>A flag is not a verdict. A human proctor reviews every flag.</li>
        </ul>
        <label><input type="checkbox" id="ok" checked={ok} onChange={(e) => setOk(e.target.checked)} /> I have read the rules and I consent to camera, microphone and activity monitoring.</label>
        <p><button className="btn p" id="next" disabled={!ok} onClick={() => { flow.consent[examId] = true; go('check-' + examId) }}>Continue to system check</button></p>
      </div>
    </>
  )
}

export function Check({ arg: examId }) {
  const [data] = useLoad(() => api('/exams'), [])
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')
  const video = useRef(null)
  const exam = data?.exams.find((e) => e.id === examId)
  useEffect(() => { if (!flow.consent[examId]) go('rules-' + examId) }, [examId])

  const run = async () => {
    stopMedia()
    const r = { camera: false, mic: false, fullscreen: !!document.fullscreenEnabled, online: navigator.onLine }
    try { media.cam = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 } }); r.camera = true; video.current.srcObject = media.cam } catch { /* denied or missing */ }
    try { media.mic = await navigator.mediaDevices.getUserMedia({ audio: true }); r.mic = true } catch { /* denied or missing */ }
    setRes(r)
  }
  const next = async () => {
    try { const s = await api(`/exams/${examId}/prepare`, 'POST', { consent: true, checks: res }); go('enroll-' + s.session_id) }
    catch (e) { setErr(e.message) }
  }
  const line = (ok, text, needed) => <div className="step">{ok ? '✅' : needed ? '❌' : '⚠️'} {text}</div>
  const canGo = res && exam && (res.camera || !exam.require_webcam) && (res.fullscreen || !exam.require_fullscreen) && res.online
  return (
    <>
      <h1>System check</h1>
      <div className="g">
        <div className="card"><video ref={video} autoPlay muted playsInline className="mirror" /></div>
        <div className="card">
          {res ? (
            <div id="res">
              {line(res.camera, 'Camera', exam?.require_webcam)}
              {line(res.mic, 'Microphone (loud noise is not checked without it)', false)}
              {line(res.fullscreen, 'Full-screen supported', exam?.require_fullscreen)}
              {line(res.online, 'Internet connection', true)}
            </div>
          ) : <div className="mu">Press the button to test your camera, microphone and browser.</div>}
          <p><button className="btn p" id="run" onClick={run}>Run system check</button></p>
          <p><button className="btn p" id="next" disabled={!canGo} onClick={next}>Continue to face photo</button></p>
          <p className="bd sm">{err}</p>
          {res && !canGo && (
            <div id="syserr" className="card" style={{ borderColor: 'var(--bd)' }}>
              <h3 className="bd">System check failed</h3>
              <ul className="sm">
                {!res.camera && exam?.require_webcam && <li>Camera: click the camera icon in the address bar and choose Allow. Close other apps that use the camera, then run the check again.</li>}
                {!res.fullscreen && exam?.require_fullscreen && <li>Full screen is not supported by this browser. Use a recent Chrome or Edge on a computer.</li>}
                {!res.online && <li>No internet connection. Reconnect and run the check again.</li>}
              </ul>
            </div>
          )}
        </div>
      </div>
    </>
  )
}

export function Enroll({ arg: sid }) {
  const [st] = useLoad(() => api(`/sessions/${sid}/state`), [sid])
  const [msg, setMsg] = useState(null)
  const [captured, setCaptured] = useState(false)
  const [photo, setPhoto] = useState('')
  const video = useRef(null)
  const ready = captured || !!st?.enrolled
  const shown = msg || (st?.enrolled ? { text: 'A face photo is already saved. You can start.', cls: 'ok' } : { text: '', cls: '' })

  useEffect(() => {
    if (!st) return
    if (st.exam_status === 'IN_PROGRESS') go('exam-' + sid)
    else if (st.exam_status !== 'READY') go('result-' + sid)
  }, [st, sid])

  useEffect(() => {
    let on = true
    ;(async () => {
      if (!media.cam) {
        try { media.cam = await navigator.mediaDevices.getUserMedia({ video: true }) }
        catch { setMsg({ text: 'The camera is not available. Go back and run the system check again.', cls: 'bd' }) }
      }
      if (on && video.current && media.cam) video.current.srcObject = media.cam
    })()
    return () => { on = false }
  }, [])
  useEffect(() => { if (!photo && video.current && media.cam) video.current.srcObject = media.cam }, [photo])

  const capture = async () => {
    try {
      const image = snap(video.current)
      await api(`/sessions/${sid}/enroll`, 'POST', { image })
      setMsg({ text: 'Face captured. Is this you? Confirm to start, or retake the photo.', cls: 'ok' }); setCaptured(true); setPhoto(image)
    } catch (e) { setMsg({ text: e.message, cls: 'bd' }) }
  }
  const retake = () => { setPhoto(''); setCaptured(false); setMsg(null) }
  const start = async () => {
    try { await document.documentElement.requestFullscreen() } catch { /* the server decides if full screen is required */ }
    go('exam-' + sid)
  }
  return (
    <>
      <h1>Face photo</h1>
      <div className="g">
        <div className="card">
          {photo ? <img id="preview" src={photo} alt="Your captured face" className="mirror" style={{ width: '100%', borderRadius: 10 }} />
            : <video ref={video} autoPlay muted playsInline className="mirror" />}
        </div>
        <div className="card">
          <p>Look straight at the camera in good light. Only you should be visible. This photo is used to check that the same person continues the exam, and it is deleted when the exam ends.</p>
          <p>
            <button className="btn" id="cap" onClick={capture} disabled={!!photo}>Capture photo</button>{' '}
            {photo && <button className="btn" id="retake" onClick={retake}>Retake</button>}
          </p>
          <p id="msg" className={`sm ${shown.cls}`}>{shown.text}</p>
          <p><button className="btn p" id="start" disabled={!ready} onClick={start}>{photo ? 'Confirm and start exam (full screen)' : 'Start exam (full screen)'}</button></p>
        </div>
      </div>
    </>
  )
}

export function Result({ arg: sid }) {
  const [r] = useLoad(() => api(`/sessions/${sid}/result`), [sid])
  const [flash] = useState(() => { const f = flow.flash; flow.flash = ''; return f })
  if (!r) return <p className="mu">Loading…</p>
  const o = r.outcome || {}
  return (
    <>
      <h1>Exam finished</h1>
      {flash && <div className="card bd"><b>{flash}</b></div>}
      <div className="card">
        <div className={'verdict ' + (o.result === 'PASS' ? 'ok' : 'bd')} id="verdict">{o.result === 'PASS' ? 'PASS' : 'FAIL'}</div>
        <div className="kpi">{r.score} / {r.total}</div>
        <p>
          {o.integrity === 'NEEDS_REVIEW' && <Badge cls="wa">Session will be reviewed by a proctor</Badge>}
        </p>
        <p className="mu sm">Your session activity was recorded for review. A flag is not a verdict.</p>
        <a className="btn p" href="#home">Back to home</a>
      </div>
      <div className="card">
        <h3>Answer review</h3>
        {r.review.map((q, i) => (
          <p key={i}><b>{i + 1}. {q.question}</b><br />
            <span className={q.correct ? 'ok' : 'bd'}>Your answer: {q.your_answer ?? 'not answered'}</span>
            {!q.correct && <> · Correct: {q.correct_answer}</>}
          </p>
        ))}
      </div>
    </>
  )
}