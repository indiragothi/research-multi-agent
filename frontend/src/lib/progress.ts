/** Turns the agent's news into what the progress screen shows. */

export const STEPS = [
  { id: 'plan', title: 'Plan' },
  { id: 'research', title: 'Research' },
  { id: 'write', title: 'Write' },
  { id: 'check', title: 'Check' },
  { id: 'report', title: 'Report' },
] as const
export const STAGES = ['search', 'read', 'chunk', 'embed', 'quote'] as const

export type StepId = (typeof STEPS)[number]['id']
export type State = 'waiting' | 'working' | 'done'

/** The same as Progress in backend/app/agent/progress.py. */
export type News = {
  step: StepId
  message: string
  question?: number
  stage?: (typeof STAGES)[number]
  done?: boolean
  quotes?: number
  at: number
}

export type StepView = {
  id: StepId
  title: string
  state: State
  /** Missing if the beginning is not known, for example after a server restart. */
  startedAt?: number
  endedAt?: number
  news: News[]
}

export function toSteps(news: News[], start: StepId): StepView[] {
  const order = STEPS.map((step) => step.id)
  const reached = order.indexOf(news.at(-1)?.step ?? start)
  const finished = news.at(-1)?.step === 'report'
  return STEPS.map(({ id, title }, index) => {
    const own = news.filter((item) => item.step === id)
    return {
      id,
      title,
      // A step is over when a later one has begun, even if its own news was lost.
      state: index < reached || finished ? 'done' : index === reached ? 'working' : 'waiting',
      startedAt: own[0]?.at,
      endedAt: news.find((item) => order.indexOf(item.step) > index)?.at,
      news: own.filter((item) => !item.question),
    }
  })
}

/** One line of the live list: a bold word for the action, then the details. */
export type Line = { label: string; detail: string; at: number; state: State }

export function toLines(news: News[], over: boolean): Line[] {
  return news.map((item, index) => ({
    ...splitMessage(item),
    at: item.at,
    // The agent reports a line when it begins, so the next line means that this one is done.
    state: over || item.done || index < news.length - 1 ? 'done' : 'working',
  }))
}

function splitMessage({ step, message }: News): { label: string; detail: string } {
  const embedding = /^Turning (.+) into embeddings$/.exec(message)
  if (embedding) return { label: 'Embedding', detail: embedding[1] }
  const counted = /^(\d+ \w+) (.+)$/.exec(message)
  if (counted) return { label: counted[1], detail: counted[2] }
  const [first, ...rest] = message.split(' ')
  if (/^(\w+ing|Split|Found)$/.test(first)) return { label: first, detail: rest.join(' ') }
  return { label: STEPS.find(({ id }) => id === step)?.title ?? '', detail: message }
}

export type QuestionView = { text: string; stage: number; state: State; lines: Line[] }

/** The questions are researched at the same time, so each one has its own list. */
export function toQuestions(news: News[], texts: string[], over: boolean): QuestionView[] {
  return texts.map((text, index) => {
    const own = news.filter((item) => item.question === index + 1)
    const latest = own.at(-1)
    const state = over || latest?.done ? 'done' : latest ? 'working' : 'waiting'
    const stage = latest?.stage ? STAGES.indexOf(latest.stage) : latest ? 0 : -1
    return { text, state, stage: state === 'done' ? STAGES.length : stage, lines: toLines(own, over) }
  })
}

export function countQuotes(news: News[]): number {
  return news.reduce((sum, item) => sum + (item.quotes ?? 0), 0)
}

export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds))
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}

export function plural(number: number, word: string): string {
  return `${number} ${word}${number === 1 ? '' : 's'}`
}
