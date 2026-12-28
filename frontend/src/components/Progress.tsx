import { Check } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, ApiError } from '@/lib/api'
import {
  clock,
  countQuotes,
  plural,
  STAGES,
  toLines,
  toQuestions,
  toSteps,
  type Line,
  type News,
  type QuestionView,
  type State,
  type StepId,
  type StepView,
} from '@/lib/progress'

const RETRY_MS = 3000
/** Long enough to see the last tick before the report opens. */
const FINISH_MS = 1300
const ENDED = ['done', 'failed', 'awaiting_approval', 'deleted']
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

type Props = { runId: string; subQuestions: string[]; start: StepId; onEnd: () => void }

/** Shows live what the agent is doing. Calls onEnd when the run stops or waits for the user. */
export function Progress({ runId, subQuestions, start, onEnd }: Props) {
  const { news, now } = useNews(runId, onEnd)
  const steps = toSteps(news, start)
  const current = steps.findLast((step) => step.state !== 'waiting') ?? steps[0]
  const began = news[0]?.at ?? now
  const latest = news.at(-1)

  return (
    <div className="mt-9">
      <div className="rounded-2xl border bg-card p-6 shadow-xs sm:p-8">
        <div className="flex items-baseline justify-between gap-4">
          <h2 className="label">What the agent is doing</h2>
          <span className="text-2xl font-bold tabular-nums">
            <span className="sr-only">Time so far: </span>
            {clock(now - began)}
          </span>
        </div>
        <ol className="mt-5 flex">
          {steps.map((step) => (
            <Step key={step.id} step={step} now={now} />
          ))}
        </ol>
      </div>

      <div className="mt-8 space-y-7">
        {steps
          .filter((step) => step.state !== 'waiting')
          .map((step) => (
            <section key={step.id} className="animate-[appear_0.4s]">
              <h2 className="mb-3 flex items-center gap-4 text-xl text-primary">
                {step.title}
                <span aria-hidden className="h-px flex-1 bg-border" />
                <Summary step={step} news={news} questions={subQuestions.length} />
              </h2>
              <Lines lines={toLines(step.news, step.state === 'done')} began={began} />
              {step.id === 'research' && (
                <ul className="mt-3 grid items-start gap-3 md:grid-cols-2">
                  {toQuestions(news, subQuestions, step.state === 'done').map((question, index) => (
                    <Question
                      key={index}
                      question={question}
                      began={began}
                      // Closed when done, so that the current step stays on the screen.
                      open={step.state === 'working'}
                    />
                  ))}
                </ul>
              )}
            </section>
          ))}
      </div>
      <p className="mt-9 text-muted-foreground">
        You can close this page. The report will be in your list on the start page.
      </p>
      {/* Screen readers hear one short message, not the whole list again. */}
      <p role="status" className="sr-only">
        {current.title}: {latest?.message}
      </p>
    </div>
  )
}

/** One station on the line from Plan to Report. */
function Step({ step, now }: { step: StepView; now: number }) {
  const { state, startedAt, endedAt } = step
  const end = state === 'done' ? endedAt : now
  const seconds = startedAt !== undefined && end !== undefined && step.id !== 'report'
  return (
    <li className="group flex-1 last:flex-none">
      <div className="flex items-center">
        <Sign state={state} />
        <span className="mx-2 h-1 flex-1 overflow-hidden rounded-full bg-muted group-last:hidden">
          <span
            className={`block h-full rounded-full transition-[width] duration-700 ${
              state === 'done'
                ? 'w-full bg-good'
                : state === 'working'
                  ? 'w-full animate-[flow_1.4s_linear_infinite] bg-[linear-gradient(90deg,transparent_30%,var(--primary)_50%,transparent_70%)] bg-size-[200%_100%]'
                  : 'w-0'
            }`}
          />
        </span>
      </div>
      <p className={`mt-2 font-medium max-sm:text-xs ${state === 'waiting' ? 'text-muted-foreground' : ''}`}>
        {step.title}
      </p>
      <p className="h-5 text-sm text-muted-foreground tabular-nums">
        {seconds && `${Math.max(0, Math.round(end - startedAt))} s`}
      </p>
    </li>
  )
}

function Sign({ state }: { state: State }) {
  if (state === 'done') {
    return (
      <span className="flex size-8 shrink-0 max-sm:size-7 animate-[pop_0.4s_cubic-bezier(0.3,1.6,0.5,1)] items-center justify-center rounded-full bg-good text-white">
        <Check aria-label="Done" strokeWidth={3} className="size-4.5" />
      </span>
    )
  }
  if (state === 'working') {
    return (
      <span
        role="img"
        aria-label="Working"
        className="relative flex size-8 shrink-0 items-center justify-center rounded-full border-3 border-chip"
      >
        <span className="absolute -inset-[3px] animate-spin rounded-full border-3 border-transparent border-t-primary" />
        <span className="size-2.5 rounded-full bg-primary" />
      </span>
    )
  }
  return (
    <span
      role="img"
      aria-label="Not started"
      className="size-8 shrink-0 rounded-full border-3 border-muted"
    />
  )
}

type SummaryProps = { step: StepView; news: News[]; questions: number }

function Summary({ step, news, questions }: SummaryProps) {
  if (step.state !== 'done') return null
  const quotes = countQuotes(news)
  const text =
    step.id === 'plan'
      ? plural(questions, 'question')
      : step.id === 'research' && quotes
        ? plural(quotes, 'quote')
        : ''
  return <span className="font-sans text-sm text-muted-foreground">{text}</span>
}

/** The list of actions: a tick for each one that is done and a turning ring for the current one. */
function Lines({ lines, began }: { lines: Line[]; began: number }) {
  return (
    <ul className="space-y-1.5">
      {lines.map((line, index) => (
        <li key={index} className="flex animate-[appear_0.4s] items-start gap-2.5">
          {line.state === 'done' ? (
            <Check aria-label="Done" className="mt-1 size-4 shrink-0 text-good" />
          ) : (
            <span
              role="img"
              aria-label="Working"
              className="mt-1 size-4 shrink-0 animate-spin rounded-full border-2 border-chip border-t-primary"
            />
          )}
          <span className="min-w-0 flex-1 wrap-anywhere">
            <span className={`mr-1.5 font-medium ${line.state === 'working' ? 'working-text' : ''}`}>
              {line.label}
            </span>
            <span className="text-muted-foreground">{line.detail}</span>
          </span>
          <span className="mt-0.5 text-sm text-muted-foreground tabular-nums">
            {clock(line.at - began)}
          </span>
        </li>
      ))}
    </ul>
  )
}

type QuestionProps = { question: QuestionView; began: number; open: boolean }

function Question({ question, began, open }: QuestionProps) {
  const { state, stage, lines } = question
  const last = lines.at(-1)
  return (
    <li
      className={`rounded-xl border border-l-[5px] bg-card p-5 shadow-xs transition-colors duration-500 ${
        state === 'done' ? 'border-l-good' : state === 'working' ? 'border-l-primary' : ''
      }`}
    >
      <h3 className="font-sans text-base leading-snug font-semibold tracking-normal">
        {question.text}
      </h3>
      {!open ? (
        <p className="mt-1.5 flex items-center gap-2 text-muted-foreground">
          <Check aria-hidden className="size-4 text-good" />
          {last ? `${last.label} ${last.detail}` : 'Done'}
        </p>
      ) : (
        <>
          <div aria-hidden className="my-3 grid grid-cols-5 gap-1">
            {STAGES.map((name, index) => (
              <span key={name} className="text-xs">
                <span className="mb-1 block h-1.5 overflow-hidden rounded-full bg-muted">
                  <span
                    className={`block h-full rounded-full transition-[width] duration-500 ${
                      index < stage
                        ? 'w-full bg-good'
                        : index === stage
                          ? 'w-full animate-[flow_1.1s_linear_infinite] bg-[linear-gradient(90deg,var(--primary)_35%,#a9c6ce_50%,var(--primary)_65%)] bg-size-[200%_100%]'
                          : 'w-0'
                    }`}
                  />
                </span>
                <span className={`capitalize ${index > stage ? 'text-muted-foreground' : 'font-medium'}`}>
                  {name}
                </span>
              </span>
            ))}
          </div>
          {lines.length ? (
            <Lines lines={lines} began={began} />
          ) : (
            <p className="text-muted-foreground">Waiting to start</p>
          )}
        </>
      )}
    </li>
  )
}

/** Follows the run on the server. Also gives the server's time, which moves every second. */
function useNews(runId: string, onEnd: () => void) {
  const [news, setNews] = useState<News[]>([])
  const [now, setNow] = useState(() => Date.now() / 1000)
  const ahead = useRef(0)
  const end = useRef(onEnd)
  useEffect(() => {
    end.current = onEnd
  })

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000 + ahead.current), 1000)
    return () => clearInterval(timer)
  }, [])

  useEffect(() => {
    const stop = new AbortController()

    async function follow() {
      while (!stop.signal.aborted) {
        try {
          // The server sends all messages again after a reconnect.
          const received: News[] = []
          for await (const { name, data } of api.events(runId, stop.signal)) {
            if (name === 'clock') {
              const server = (data as { now: number }).now
              ahead.current = server - Date.now() / 1000
              setNow(server)
            } else if (name === 'progress') {
              received.push(data as News)
              setNews([...received])
            } else if (ENDED.includes((data as { status: string }).status)) {
              if (received.at(-1)?.step === 'report') await wait(FINISH_MS)
              if (!stop.signal.aborted) end.current()
              return
            }
          }
        } catch (error) {
          // A lost connection is tried again. A refusal by the server is final.
          const status = error instanceof ApiError ? error.status : 0
          if (!stop.signal.aborted && status >= 400 && status < 500) {
            end.current()
            return
          }
        }
        await wait(RETRY_MS)
      }
    }

    void follow()
    return () => stop.abort()
  }, [runId])

  return { news, now }
}
