import { ArrowRight } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { Tag } from '@/components/Badges'
import { Button } from '@/components/ui/button'
import type { Run, RunSummary } from '@/lib/api'
import { keptClaims, shortAnswer, splitTopic, uniqueSources } from '@/lib/report'
import { CONFIDENCES, confidenceOf } from '@/lib/source'

const STATUS = {
  planning: 'Planning',
  awaiting_approval: 'Plan ready',
  researching: 'In progress',
  writing: 'In progress',
  verifying: 'In progress',
  done: 'Research',
  failed: 'Not finished',
}
const COLORS = { high: 'text-good', medium: 'text-warn', low: 'text-destructive' }
const formatDate = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' })

type Props = {
  run: RunSummary
  /** The full report. Missing while it loads or if the research is not finished. */
  detail?: Run
  link: string
  tag?: string
  onDelete?: () => void
}

/** One report in the list on the start page. */
export function Topic({ run, detail, link, tag, onDelete }: Props) {
  const { topic, focus } = splitTopic(run.question)
  const live = run.status !== 'done' && run.status !== 'failed'
  const linkText =
    run.status === 'awaiting_approval'
      ? 'Check the plan'
      : live
        ? 'Follow the research'
        : run.status === 'done'
          ? 'View report'
          : 'Try again'
  return (
    <li className="animate-[appear_0.4s] border-b py-7">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-2">
        <Tag tone={live ? 'live' : run.status === 'failed' ? 'off' : 'normal'}>{tag ?? STATUS[run.status]}</Tag>
        <h3 className="min-w-0 flex-1 basis-60 font-sans text-lg leading-snug font-semibold">
          <Link to={link} className="rounded wrap-anywhere underline-offset-4 hover:underline">
            {topic}
          </Link>
        </h3>
      </div>
      <div className="mt-2 sm:pl-13">
        {focus && <p className="mb-1 text-sm text-muted-foreground">Focus: {focus}</p>}
        {detail && <Summary run={detail} />}
        <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
          <span className="text-muted-foreground">{formatDate.format(new Date(run.created_at))}</span>
          {onDelete && <DeleteButton topic={topic} onDelete={onDelete} />}
          <Link
            to={link}
            aria-label={`${linkText}: ${topic}`}
            className="ml-auto inline-flex items-center gap-1.5 rounded font-medium text-primary underline-offset-4 hover:underline"
          >
            {linkText} <ArrowRight aria-hidden className="size-4" />
          </Link>
        </div>
      </div>
    </li>
  )
}

function Summary({ run }: { run: Run }) {
  const kept = keptClaims(run)
  const sources = new Map(run.sources.map((source) => [source.id, source]))
  const confidences = kept.map((claim) => confidenceOf(claim, sources))
  const examples = kept.filter((claim) => claim.sub_question > 0).slice(0, 2)
  if (!kept.length) {
    return <p className="text-muted-foreground">No source answered this question.</p>
  }
  return (
    <>
      <p className="max-w-[90ch] text-muted-foreground">{shortAnswer(run)[0]?.text}</p>
      <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-foreground">
        <span>
          <b className="text-foreground">{kept.length}</b> {kept.length === 1 ? 'claim' : 'claims'}
        </span>
        <span className="sm:border-l sm:pl-4">
          <b className="text-foreground">{uniqueSources(run.sources).length}</b> sources
        </span>
        <span className="sm:border-l sm:pl-4">
          Confidence:{' '}
          {CONFIDENCES.map((level, index) => (
            <span key={level}>
              {index > 0 && ' / '}
              <span className={COLORS[level]}>
                {confidences.filter((item) => item === level).length} {level}
              </span>
            </span>
          ))}
        </span>
      </p>
      {examples.length > 0 && (
        <>
          <h4 className="label mt-4 mb-1.5 text-muted-foreground">Example findings</h4>
          <ul className="list-['-_'] space-y-1 pl-3 text-sm text-muted-foreground">
            {examples.map((claim) => (
              <li key={claim.text}>{claim.text}</li>
            ))}
          </ul>
        </>
      )}
    </>
  )
}

function DeleteButton({ topic, onDelete }: { topic: string; onDelete: () => void }) {
  const [asking, setAsking] = useState(false)
  if (!asking) {
    return (
      <button
        type="button"
        aria-label={`Delete: ${topic}`}
        onClick={() => setAsking(true)}
        className="cursor-pointer rounded text-muted-foreground underline-offset-4 hover:text-destructive hover:underline"
      >
        Delete
      </button>
    )
  }
  return (
    <span className="flex items-center gap-2">
      Delete this for good?
      <Button size="sm" variant="destructive" onClick={onDelete}>
        Delete
      </Button>
      <Button size="sm" variant="outline" autoFocus onClick={() => setAsking(false)}>
        Keep
      </Button>
    </span>
  )
}
