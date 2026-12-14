import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { api, getAccessToken, refreshAccessToken } from '../api/client.js'

const Ctx = createContext(null)
export const useProject = () => useContext(Ctx)

const KEY = 'ckmapper.project'

function readSaved() {
  try { return Number(localStorage.getItem(KEY)) || null } catch { return null }
}
function save(id) {
  try { localStorage.setItem(KEY, String(id)) } catch { /* storage unavailable: fine */ }
}

// Holds the selected project, its latest run, the live event feed (WebSocket) and the open decision dialog.
export function ProjectProvider({ children }) {
  const [projects, setProjects] = useState([])
  const [projectId, setProjectIdState] = useState(readSaved())
  const [run, setRun] = useState(null)
  const [events, setEvents] = useState([])
  const [dialogId, setDialogId] = useState(null)
  const [revertStep, setRevertStep] = useState(null) // step number whose revert dialog is open
  const [version, setVersion] = useState(0) // bumps when data changed (answers, steps) so pages refetch
  const [error, setError] = useState('')
  const dialogRef = useRef(null)
  dialogRef.current = dialogId

  const reloadProjects = useCallback(async () => {
    try {
      const list = await api('/projects')
      setProjects(list)
      setProjectIdState((cur) => (list.some((p) => p.id === cur) ? cur : list[0]?.id ?? null))
    } catch (e) { setError(e.message) }
  }, [])

  useEffect(() => { reloadProjects() }, [reloadProjects])

  const setProjectId = (id) => { setProjectIdState(id); save(id) }

  // latest run of the selected project
  useEffect(() => {
    setRun(null); setEvents([]); setDialogId(null)
    if (!projectId) return
    api(`/projects/${projectId}/run`).then(setRun).catch((e) => setError(e.message))
  }, [projectId])

  // live feed
  const runId = run?.id
  useEffect(() => {
    if (!runId) return undefined
    let ws, timer, closed = false
    const connect = async () => {
      await refreshAccessToken()
      if (closed) return
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      ws = new WebSocket(`${proto}://${location.host}/ws/runs/${runId}?token=${encodeURIComponent(getAccessToken() || '')}`)
      const connectedAt = Date.now()
      ws.onmessage = (m) => {
        const ev = JSON.parse(m.data)
        setEvents((prev) => (prev.some((x) => x.id === ev.id) ? prev : [...prev, ev].slice(-2000)))
        if (ev.kind === 'run_status') setRun((r) => (r && r.id === ev.run_id ? { ...r, status: ev.status } : r))
        if (ev.kind === 'step' || ev.kind === 'run_status') setVersion((v) => v + 1)
        if (ev.kind === 'question' && !dialogRef.current && Date.parse(ev.ts) > connectedAt - 3000) {
          // open only questions that are still unanswered (backlog replays old ones)
          api(`/questions/${ev.payload.question_id}`).then((q) => {
            if (q.status === 'open' && !dialogRef.current) setDialogId(q.id)
          }).catch(() => {})
        }
      }
      ws.onclose = () => { if (!closed) timer = setTimeout(connect, 2000) }
    }
    connect()
    return () => { closed = true; clearTimeout(timer); if (ws) { ws.onclose = null; ws.close() } }
  }, [runId])

  const act = async (fn) => {
    setError('')
    try { return await fn() } catch (e) { setError(e.message); return null }
  }
  const startRun = (useLlm = true) => act(async () => {
    const r = await api('/runs', { method: 'POST', body: { project_id: projectId, use_llm: useLlm } })
    setEvents([]); setRun(r); return r
  })
  const control = (verb) => act(async () => {
    const r = await api(`/runs/${run.id}/${verb}`, { method: 'POST' })
    if (r.id !== run.id) setEvents([])
    setRun(r); return r
  })
  // "Resume run": continue a paused run, or pick up what is left after a stop / waiting state; start fresh if none
  const resumeRun = () => (run && run.status !== 'completed' ? control('resume') : startRun())

  const value = {
    projects, projectId, setProjectId, reloadProjects, project: projects.find((p) => p.id === projectId) || null,
    run, events, version, error, setError,
    startRun, resumeRun, pauseRun: () => control('pause'), stopRun: () => control('stop'),
    dialogId, openQuestion: setDialogId, closeDialog: () => setDialogId(null),
    revertStep, openRevert: setRevertStep, closeRevert: () => setRevertStep(null),
    adoptRun: (r) => { setEvents([]); setRun(r) },
    bump: () => setVersion((v) => v + 1),
  }
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
