import { useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { FormError, inputStyle } from '@/components/Form'
import { BackLink } from '@/components/Page'
import { Button } from '@/components/ui/button'
import { api, messageOf } from '@/lib/api'
import { joinTopic } from '@/lib/report'
import { useSession } from '@/lib/session'

const EXAMPLES = [
  'Does RAG reduce hallucinations in large language models?',
  'When is fine-tuning a better choice than prompting?',
  'How do KV cache methods make LLM inference faster?',
]
/** Keeps what a visitor wrote while they log in. Gone when the tab is closed. */
const DRAFT = 'new-topic'

function firstValues(given: string | undefined): { topic: string; focus: string } {
  if (given) return { topic: given, focus: '' }
  try {
    const { topic, focus } = JSON.parse(sessionStorage.getItem(DRAFT) ?? '{}')
    return { topic: String(topic ?? ''), focus: String(focus ?? '') }
  } catch {
    return { topic: '', focus: '' }
  }
}

export function NewTopic() {
  const { userId, me, refreshMe } = useSession()
  const navigate = useNavigate()
  const location = useLocation()
  const [first] = useState(() => firstValues((location.state as { topic?: string } | null)?.topic))
  const [topic, setTopic] = useState(first.topic)
  const [focus, setFocus] = useState(first.focus)
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)
  const noneLeft = me?.reports_left_today === 0

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!userId) {
      sessionStorage.setItem(DRAFT, JSON.stringify({ topic, focus }))
      void navigate('/login', { state: { from: '/new' } })
      return
    }
    setBusy(true)
    setError(undefined)
    try {
      const { id } = await api.start(joinTopic(topic, focus))
      sessionStorage.removeItem(DRAFT)
      refreshMe()
      void navigate(`/reports/${id}`)
    } catch (error) {
      setError(messageOf(error))
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-2xl px-5 pb-12">
      <BackLink />
      <h1 className="mt-8 text-4xl">Submit a research topic</h1>
      <p className="mt-3 mb-9 text-lg text-muted-foreground">
        Ask an AI or machine learning question. The agent shows you its plan first, and the report is
        usually ready one to two minutes after you accept it.
      </p>
      <form onSubmit={submit} className="space-y-6">
        <label className="block">
          <span className="mb-1.5 block font-medium">Topic or question</span>
          <input
            name="topic"
            className={inputStyle}
            minLength={10}
            maxLength={200}
            required
            value={topic}
            placeholder={`For example: ${EXAMPLES[0]}`}
            onChange={(event) => setTopic(event.target.value)}
          />
        </label>
        <label className="block">
          <span className="mb-1.5 block font-medium">
            What should it focus on?{' '}
            <span className="font-normal text-muted-foreground">(optional)</span>
          </span>
          <textarea
            name="focus"
            className={inputStyle}
            rows={4}
            maxLength={280}
            value={focus}
            placeholder="For example: only studies with measured results, from 2024 or later"
            onChange={(event) => setFocus(event.target.value)}
          />
        </label>
        <FormError message={error} />
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <Button type="submit" disabled={busy || noneLeft}>
            {busy ? 'Starting…' : 'Submit topic'}
          </Button>
          <p className="text-muted-foreground">
            {noneLeft
              ? 'No reports are left for today. New ones are available after midnight, India time.'
              : userId === null
                ? 'You log in on the next page. Your text is kept.'
                : me && `${me.reports_left_today} of ${me.daily_limit} reports left today`}
          </p>
        </div>
      </form>
      <h2 className="label mt-12 mb-2">Or start with one of these</h2>
      <ul>
        {EXAMPLES.map((example) => (
          <li key={example}>
            <button
              type="button"
              className="cursor-pointer rounded py-1.5 text-left text-primary underline-offset-4 hover:underline"
              onClick={() => setTopic(example)}
            >
              {example}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
