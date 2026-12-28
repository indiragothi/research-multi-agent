import { ArrowRight } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { SectionTitle } from '@/components/Page'
import { api, type RunSummary } from '@/lib/api'
import { splitTopic } from '@/lib/report'

const MOST = 3

/** The user's latest other reports, below a report. */
export function RelatedReports({ current }: { current: string }) {
  const [runs, setRuns] = useState<RunSummary[]>([])
  useEffect(() => {
    // The report is complete without this list, so a failure is not shown.
    api.runs().then(setRuns, () => {})
  }, [])

  const others = runs.filter((run) => run.id !== current && run.status === 'done').slice(0, MOST)
  if (!others.length) return null
  return (
    <>
      <SectionTitle>Your other research</SectionTitle>
      <ul className="space-y-3">
        {others.map((run) => (
          <li key={run.id}>
            <Link
              to={`/reports/${run.id}`}
              className="flex items-center justify-between gap-4 rounded-xl border bg-card p-5 font-semibold shadow-xs hover:border-primary"
            >
              {splitTopic(run.question).topic}
              <ArrowRight aria-hidden className="size-4 shrink-0 text-primary" />
            </Link>
          </li>
        ))}
      </ul>
    </>
  )
}
