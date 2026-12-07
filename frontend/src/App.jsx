import { useEffect, useState } from 'react'
import { auth } from './api'
import { Analytics, Exams, Results, Session, Students } from './proctor'
import { Check, Enroll, Home, Login, Result, Rules } from './candidate'
import Exam from './Exam'
import { flow, stopMedia } from './media'
import { Toaster } from './ui'

const STUDENT = { home: Home, rules: Rules, check: Check, enroll: Enroll, exam: Exam, result: Result }
const PROCTOR = { results: Results, session: Session, students: Students, exams: Exams, analytics: Analytics }
const parse = () => { const [page, arg] = (location.hash.slice(1) || 'login').split(/-(.*)/); return { page, arg } }

export default function App() {
  const [route, setRoute] = useState(parse)
  const [user, setUser] = useState(auth.user)

  useEffect(() => {
    const onHash = () => setRoute(parse())
    const onLogout = () => { setUser(null); location.hash = 'login' }
    window.addEventListener('hashchange', onHash)
    window.addEventListener('eg-logout', onLogout)
    return () => { window.removeEventListener('hashchange', onHash); window.removeEventListener('eg-logout', onLogout) }
  }, [])

  const signIn = (u) => { setUser(u); location.hash = u.role === 'student' ? 'home' : 'results' }
  const signOut = (e) => {
    e.preventDefault()
    if (flow.examSid) return                        // the exam must be finished first
    auth.clear(); stopMedia(); setUser(null); location.hash = 'login'
  }

  let { page, arg } = route
  let Page = Login
  if (user) {
    const table = user.role === 'student' ? STUDENT : PROCTOR
    if (!table[page]) page = user.role === 'student' ? 'home' : 'results'
    if (flow.examSid && user.role === 'student') { page = 'exam'; arg = flow.examSid }   // cannot leave an exam in progress
    Page = table[page]
  }
  const links = !user ? [] : user.role === 'student' ? [['home', 'Home']] :
    [['results', 'Exam results'], ['students', 'Students'], ['exams', 'Exams'], ['analytics', 'Analytics']]
  return (
    <>
      <nav>
        <b>🛡️ ExamGuard</b>
        {links.map(([k, t]) => <a key={k} href={`#${k}`} className={k === page || (k === 'results' && page === 'session') ? 'on' : ''}>{t}</a>)}
        <span className="sp" />
        {user && <><span className="sm mu">{user.name} · {user.role}</span><a href="#login" id="out" onClick={signOut}>Sign out</a></>}
      </nav>
      <main><Page key={page + (arg || '')} arg={arg} user={user} onLogin={signIn} /></main>
      <Toaster />
    </>
  )
}