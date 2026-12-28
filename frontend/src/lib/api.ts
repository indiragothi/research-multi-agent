/** Talks to the FastAPI backend. The types match backend/app/api/schemas.py. */
import { readEvents, type ServerEvent } from './events'
import { supabase } from './supabase'

const API_URL = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/$/, '')
const SLOW_AFTER_MS = 4000

export type RunStatus =
  | 'planning'
  | 'awaiting_approval'
  | 'researching'
  | 'writing'
  | 'verifying'
  | 'done'
  | 'failed'

export type RunSummary = {
  id: string
  question: string
  status: RunStatus
  created_at: string
  finished_at: string | null
}

export type Citation = { source_id: string; quote: string; context: string }

export type Claim = {
  /** 0 is the short overall answer. */
  sub_question: number
  text: string
  status: 'supported' | 'partial' | 'not_supported' | 'unverified'
  reason: string | null
  removed: boolean
  citations: Citation[]
}

export type Source = {
  id: string
  url: string
  title: string
  type: string
  /** Known for research papers only. */
  authors?: string[]
  year?: number | null
}

export type Disagreement = {
  topic: string
  positions: { view: string; sources: { url: string; title: string; quote: string }[] }[]
}

export type Run = RunSummary & {
  title: string | null
  sub_questions: string[]
  claims: Claim[]
  sources: Source[]
  disagreements: Disagreement[]
  thin_evidence: number[]
  limits_hit: string[]
  duration_seconds: number | null
}

export type Me = { email: string; reports_left_today: number; daily_limit: number }

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** The free server sleeps when nobody uses it. Listeners hear when a request takes long. */
export const slowRequests = new EventTarget()
let slow = 0
export const isSlow = () => slow > 0
function countSlow(change: number) {
  slow += change
  slowRequests.dispatchEvent(new Event('change'))
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const { data } = await supabase.auth.getSession()
  const headers = new Headers(init.headers)
  if (data.session) headers.set('Authorization', `Bearer ${data.session.access_token}`)
  if (init.body) headers.set('Content-Type', 'application/json')

  let counted = false
  const timer = setTimeout(() => {
    counted = true
    countSlow(1)
  }, SLOW_AFTER_MS)
  let response: Response
  try {
    response = await fetch(API_URL + path, { ...init, headers })
  } catch (error) {
    if (init.signal?.aborted) throw error
    throw new ApiError(0, 'The server cannot be reached. Check your connection and try again.')
  } finally {
    clearTimeout(timer)
    if (counted) countSlow(-1)
  }
  if (response.ok) return response
  if (response.status === 401 && data.session) await supabase.auth.signOut({ scope: 'local' })
  const body: unknown = await response.json().catch(() => null)
  const detail = body && typeof body === 'object' && 'detail' in body ? body.detail : null
  throw new ApiError(
    response.status,
    typeof detail === 'string' ? detail : 'The server did not accept this. Check your input.',
  )
}

const read = async <T>(path: string, init?: RequestInit): Promise<T> =>
  (await send(path, init)).json() as Promise<T>
const post = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) })

export const api = {
  signUp: (email: string, password: string) => send('/auth/signup', post({ email, password })),
  me: () => read<Me>('/me'),
  runs: () => read<RunSummary[]>('/runs'),
  run: (id: string) => read<Run>(`/runs/${id}`),
  start: (question: string) => read<{ id: string }>('/runs', post({ question })),
  approve: (id: string, sub_questions: string[]) =>
    send(`/runs/${id}/approve`, post({ sub_questions })),
  remove: (id: string) => send(`/runs/${id}`, { method: 'DELETE' }),
  async *events(id: string, signal: AbortSignal): AsyncGenerator<ServerEvent> {
    const response = await send(`/runs/${id}/events`, { signal })
    if (response.body) yield* readEvents(response.body)
  },
}

export const messageOf = (error: unknown) =>
  error instanceof Error ? error.message : 'Something went wrong. Try again.'
