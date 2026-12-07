import { useState } from 'react'
import { api, FACE_TEXT, LABEL, fmtDur, fmtTime, toast } from './api'
import { levelClass, useLoad } from './helpers'
import { Badge, StatusBadge } from './ui'

export function Results() {
  const [data] = useLoad(() => api('/proctor/sessions'), [], 3000)
  if (!data) return <p className="mu">Loading…</p>
  const sessions = data.sessions
  const done = sessions.filter((s) => s.score !== null)
  const kpis = [
    ['Sessions', sessions.length],
    ['Live now', sessions.filter((s) => s.exam_status === 'IN_PROGRESS').length],
    ['Need review', sessions.filter((s) => s.risk.needs_review && !s.review).length],
    ['Average score', done.length ? Math.round(done.reduce((a, s) => a + (s.score / s.total) * 100, 0) / done.length) + '%' : '–'],
  ]
  return (
    <>
      <h1>Exam results</h1>
      <div className="g">{kpis.map(([t, v]) => <div className="card" key={t}><div className="kpi">{v}</div>{t}</div>)}</div>
      <div className="card scroll">
        {sessions.length ? (
          <table>
            <thead><tr><th>Student</th><th>Status</th><th>Score</th><th>Trust score</th><th>Violations</th><th>Priority</th><th>Outcome</th><th>Review</th><th /></tr></thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.session_id}>
                  <td>{s.student}<br /><span className="sm mu">{s.exam}</span></td>
                  <td><StatusBadge s={s} />{s.exam_status === 'IN_PROGRESS' && <><br /><span className="sm mu">{FACE_TEXT[s.face_state] || '–'} · {fmtDur(s.time_left_s)} left</span></>}</td>
                  <td>{s.score ?? '–'}{s.total ? ' / ' + s.total : ''}</td>
                  <td><b>{s.risk.trust_score}%</b></td>
                  <td>{s.violations}{s.max_violations ? ' / ' + s.max_violations : ''}</td>
                  <td><Badge cls={levelClass(s.risk.level)}>{s.risk.level}</Badge></td>
                  <td>{s.outcome ? <><Badge cls={s.outcome.result === 'PASS' ? 'ok' : 'bd'}>{s.outcome.result === 'PASS' ? 'Pass' : 'Fail'}</Badge>{s.outcome.integrity === 'NEEDS_REVIEW' && <> <Badge cls="wa">Needs review</Badge></>}</> : '–'}</td>
                  <td className="sm">{s.review || 'Pending'}</td>
                  <td><a className="btn" href={`#session-${s.session_id}`}>Details</a></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <span className="mu">No sessions yet.</span>}
      </div>
      <p className="sm mu">Trust score = 100 minus the marks from violations. It is a lead for a human reviewer, not proof of cheating. This list refreshes every 3 seconds.</p>
    </>
  )
}

export function Session({ arg: sid }) {
  const [t, reload] = useLoad(() => api(`/sessions/${sid}/timeline`), [sid], 3000)
  const [warnText, setWarn] = useState('')
  const [reason, setReason] = useState('')
  const [decision, setDecision] = useState('No issue found')
  const [note, setNote] = useState('')
  const act = async (fn) => { try { await fn(); await reload() } catch (e) { toast(e.message) } }
  if (!t) return <p className="mu">Loading…</p>
  const s = t.session, r = s.risk
  return (
    <>
      <a className="btn" href="#results">← Results</a>
      <div className="card" style={{ marginTop: 12 }}>
        <h1>{s.student} <StatusBadge s={s} /></h1>
        <p className="mu">{s.exam} · started {fmtTime(s.started_at)}</p>
        <div className="g">
          <div><div className={`trust ${levelClass(r.level)}`}>{r.trust_score}%</div>Trust score ({r.marks} marks) <Badge cls={levelClass(r.level)}>{r.level} priority</Badge></div>
          <div>
            <div className="kpi">{s.score ?? '–'}{s.total ? ' / ' + s.total : ''}</div>Score{' '}
            {s.outcome && <Badge cls={s.outcome.result === 'PASS' ? 'ok' : 'bd'}>{s.outcome.result === 'PASS' ? 'Pass' : 'Fail'}</Badge>}
            {s.end_reason && <><br /><span className="sm mu">Ended: {s.end_reason.replace('_', ' ')}</span></>}
          </div>
          <div className="sm">
            <b>Camera and detection errors</b> (kept separate from confirmed absence)<br />
            {t.detection_errors.length ? t.detection_errors.map((e) => <div key={e.event_id}><Badge cls="wa">UNCERTAIN</Badge> {fmtTime(e.event_timestamp)} for {fmtDur(e.duration_seconds)} {(e.details || {}).reason}</div>) : <span className="mu">None recorded.</span>}
          </div>
        </div>
      </div>
      <div className="card scroll">
        <h3>Violation and evidence records</h3>
        {t.all_events.length ? (
          <table>
            <thead><tr><th>Time</th><th>Record</th><th>Duration</th><th>Marks</th><th>Status</th><th>Detail</th></tr></thead>
            <tbody>
              {t.all_events.map((e) => (
                <tr key={e.event_id}>
                  <td>{fmtTime(e.event_timestamp)}</td><td>{LABEL[e.event_type] || e.event_type}</td><td>{fmtDur(e.duration_seconds)}</td><td>{e.marks || '–'}</td>
                  <td>{e.status ? <Badge cls={e.status === 'UNCERTAIN' ? 'wa' : ''}>{e.status}</Badge> : '–'}</td>
                  <td className="sm">{String((e.details || {}).detail || (e.details || {}).message || (e.details || {}).reason || (e.details || {}).faces || '')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <span className="mu">No records yet.</span>}
      </div>
      <div className="g">
        {s.exam_status === 'IN_PROGRESS' && (
          <div className="card">
            <h3>Live actions</h3>
            <label className="f">Send a warning to the candidate</label>
            <input id="wm" value={warnText} maxLength={200} placeholder="Please face the camera" onChange={(e) => setWarn(e.target.value)} />
            <p><button className="btn" id="wb" onClick={() => act(async () => { await api(`/sessions/${sid}/warn`, 'POST', { message: warnText }); setWarn(''); toast('Warning sent') })}>Send warning</button></p>
            <label className="f">End the exam (terminate)</label>
            <input id="tr" value={reason} maxLength={200} placeholder="Reason" onChange={(e) => setReason(e.target.value)} />
            <p><button className="btn d" id="tb" onClick={() => act(async () => { if (confirm("End this candidate's exam now?")) await api(`/sessions/${sid}/terminate`, 'POST', { reason }) })}>Terminate exam</button></p>
          </div>
        )}
        <div className="card">
          <h3>Human review</h3>
          <p className="sm mu">Decide after reading the whole timeline. Every decision is written to the audit trail.</p>
          <select id="dec" value={decision} onChange={(e) => setDecision(e.target.value)}>
            <option>No issue found</option><option>Needs follow-up</option><option>Technical problem</option>
          </select>
          <label className="f">Note (optional)</label>
          <textarea id="note" rows={2} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
          <p><button className="btn p" id="rb" onClick={() => act(async () => { await api(`/sessions/${sid}/review`, 'POST', { decision, note }); setNote(''); toast('Decision saved') })}>Save decision</button></p>
        </div>
      </div>
      <div className="card" id="sd-audit">
        <h3>Audit trail</h3>
        {t.audit.length ? t.audit.map((a, n) => <p className="sm" key={n}>{new Date(a.at).toLocaleString()} · {a.actor} · <b>{a.action}</b> {a.detail}</p>) : <p className="sm mu">Nothing yet.</p>}
      </div>
    </>
  )
}

const EMPTY = { id: '', username: '', name: '', password: '' }
export function Students() {
  const [data, reload] = useLoad(() => api('/students'), [])
  const [form, setForm] = useState(EMPTY)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })
  const save = async () => {
    try {
      if (form.id) await api('/students/' + form.id, 'PUT', { name: form.name, password: form.password })
      else await api('/students', 'POST', { username: form.username, name: form.name, password: form.password })
      toast('Saved'); setForm(EMPTY); reload()
    } catch (e) { toast(e.message) }
  }
  const remove = async (s) => {
    if (!confirm('Delete this student?')) return
    try { await api('/students/' + s.id, 'DELETE'); toast('Student deleted'); reload() } catch (e) { toast(e.message) }
  }
  return (
    <>
      <h1>Students</h1>
      <div className="g">
        <div className="card scroll" id="list">
          <table>
            <thead><tr><th>Name</th><th>Username</th><th>Attempts</th><th /></tr></thead>
            <tbody>
              {(data?.students || []).map((s) => (
                <tr key={s.id}><td>{s.name}</td><td>{s.username}</td><td>{s.attempts}</td>
                  <td><button className="btn" onClick={() => setForm({ id: s.id, username: s.username, name: s.name, password: '' })}>Edit</button>{' '}
                    <button className="btn d" onClick={() => remove(s)}>Delete</button></td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card">
          <h3>{form.id ? 'Edit ' + form.name : 'Add a student'}</h3>
          <label className="f">Username (letters, numbers, underscore)</label>
          <input id="su" value={form.username} disabled={!!form.id} onChange={set('username')} />
          <label className="f">Full name</label>
          <input id="sn" value={form.name} onChange={set('name')} />
          <label className="f">Password (min 6 characters; leave empty to keep when editing)</label>
          <input id="sp" type="password" value={form.password} autoComplete="new-password" onChange={set('password')} />
          <p><button className="btn p" id="save" onClick={save}>Save</button> <button className="btn" onClick={() => setForm(EMPTY)}>Clear</button></p>
        </div>
      </div>
    </>
  )
}

function ExamCard({ exam, onSaved }) {
  const [v, setV] = useState({ duration_min: exam.duration_min, max_violations: exam.max_violations, absence_threshold_s: exam.absence_threshold_s, require_webcam: exam.require_webcam, require_fullscreen: exam.require_fullscreen })
  const num = (k) => (e) => setV({ ...v, [k]: Number(e.target.value) })
  const chk = (k) => (e) => setV({ ...v, [k]: e.target.checked })
  const save = async () => { try { await api('/exams/' + exam.id, 'PATCH', v); toast('Settings saved'); onSaved() } catch (e) { toast(e.message) } }
  return (
    <div className="card">
      <h2>{exam.title} <span className="sm mu">{exam.question_count} questions</span></h2>
      <div className="g">
        <div><label className="f">Duration (minutes)</label><input type="number" min="1" max="240" value={v.duration_min} onChange={num('duration_min')} /></div>
        <div><label className="f">Violations that end the test</label><input type="number" min="1" max="10" value={v.max_violations} onChange={num('max_violations')} /></div>
        <div><label className="f">Face absence threshold (seconds)</label><input type="number" min="1" max="60" value={v.absence_threshold_s} onChange={num('absence_threshold_s')} /></div>
      </div>
      <div className="row">
        <label><input type="checkbox" checked={v.require_webcam} onChange={chk('require_webcam')} /> Camera required</label>
        <label><input type="checkbox" checked={v.require_fullscreen} onChange={chk('require_fullscreen')} /> Full screen required</label>
        <button className="btn p" onClick={save}>Save settings</button>
      </div>
    </div>
  )
}

const blankQuestion = () => ({ text: '', options: ['', '', '', ''], correct_index: 0 })
export function Exams() {
  const [data, reload] = useLoad(() => api('/exams'), [])
  const [title, setTitle] = useState('')
  const [qs, setQs] = useState([blankQuestion()])
  const edit = (n, patch) => setQs(qs.map((q, k) => (k === n ? { ...q, ...patch } : q)))
  const create = async () => {
    const questions = qs.map((q) => ({ ...q, options: q.options.filter(Boolean) }))
    try { await api('/exams', 'POST', { title, questions }); toast('Exam created'); setTitle(''); setQs([blankQuestion()]); reload() } catch (e) { toast(e.message) }
  }
  return (
    <>
      <h1>Exams</h1>
      {(data?.exams || []).map((x) => <ExamCard key={x.id + x.duration_min + x.max_violations} exam={x} onSaved={reload} />)}
      <div className="card">
        <h2>Create an exam</h2>
        <label className="f">Title</label><input value={title} onChange={(e) => setTitle(e.target.value)} />
        {qs.map((q, n) => (
          <div className="card" key={n}>
            <label className="f">Question {n + 1}</label><input value={q.text} onChange={(e) => edit(n, { text: e.target.value })} />
            {q.options.map((o, k) => (
              <div key={k}><label className="f">Option {'ABCD'[k]}</label>
                <input value={o} onChange={(e) => edit(n, { options: q.options.map((x, j) => (j === k ? e.target.value : x)) })} /></div>
            ))}
            <label className="f">Correct option</label>
            <select value={q.correct_index} onChange={(e) => edit(n, { correct_index: Number(e.target.value) })}>
              {['A', 'B', 'C', 'D'].map((l, k) => <option key={l} value={k}>{l}</option>)}
            </select>
          </div>
        ))}
        <p><button className="btn" onClick={() => setQs([...qs, blankQuestion()])}>Add question</button> <button className="btn p" onClick={create}>Create exam</button></p>
      </div>
    </>
  )
}

export function Analytics() {
  const [a] = useLoad(() => api('/analytics'), [])
  if (!a) return <p className="mu">Loading…</p>
  const bars = (o) => {
    const max = Math.max(1, ...Object.values(o))
    const rows = Object.entries(o)
    return rows.length ? rows.map(([k, v]) => <div className="barrow" key={k}><span className="sm">{LABEL[k] || k}</span><div className="bar" style={{ width: (v / max) * 55 + '%' }} /><b>{v}</b></div>) : <span className="mu">No data yet</span>
  }
  return (
    <>
      <h1>Analytics</h1>
      <div className="g">
        <div className="card"><div className="kpi">{a.sessions}</div>Sessions</div>
        <div className="card"><div className="kpi">{a.live}</div>Live now</div>
        <div className="card"><div className="kpi">{a.average_score_percent ?? '–'}{a.average_score_percent != null ? '%' : ''}</div>Average score</div>
      </div>
      <div className="g">
        <div className="card"><h3>Records by type</h3>{bars(a.events_by_type)}</div>
        <div className="card"><h3>Sessions by review priority</h3>{bars(a.sessions_by_priority)}</div>
      </div>
      <p className="sm mu">Detection limits: face detection uses OpenCV cascades. Poor light, camera angle and glasses can cause false alarms or missed detections, so every flag needs a human decision.</p>
    </>
  )
}