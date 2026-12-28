import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { BackLink, PageHead, pageWidth } from '@/components/Page'
import { PlanEditor } from '@/components/PlanEditor'
import { Progress } from '@/components/Progress'
import { RelatedReports } from '@/components/RelatedReports'
import { Report } from '@/components/Report'
import { Button } from '@/components/ui/button'
import { api, messageOf, type Run } from '@/lib/api'
import { mainWord, splitTopic } from '@/lib/report'
import { useSession } from '@/lib/session'

const LABELS: Partial<Record<Run['status'], string>> = {
  awaiting_approval: 'Research plan',
  failed: 'Research not finished',
}

export function RunPage() {
  const { id = '' } = useParams()
  // The key gives every report its own fresh page.
  return <LoadedRun key={id} id={id} />
}

function LoadedRun({ id }: { id: string }) {
  const { refreshMe } = useSession()
  const [run, setRun] = useState<Run>()
  const [error, setError] = useState<string>()

  const load = useCallback(() => {
    api.run(id).then(
      (loaded) => {
        setRun(loaded)
        setError(undefined)
        // A failed report is given back, so the number in the header changes.
        if (loaded.status === 'failed') refreshMe()
      },
      (error: unknown) => setError(messageOf(error)),
    )
  }, [id, refreshMe])
  useEffect(load, [load])

  if (error) {
    return (
      <div className={pageWidth}>
        <BackLink />
        <p role="alert" className="mt-8 mb-5 text-lg">
          {error}
        </p>
        <Button variant="outline" onClick={load}>
          Try again
        </Button>
      </div>
    )
  }
  if (!run) return <p className={`${pageWidth} py-12`}>Loading the report…</p>
  if (run.status === 'done') {
    return (
      <Report run={run}>
        <RelatedReports current={id} />
      </Report>
    )
  }
  const { topic, focus } = splitTopic(run.question)

  return (
    <div className={`${pageWidth} pb-10`}>
      <BackLink />
      <PageHead label={LABELS[run.status] ?? 'Research in progress'} title={topic} word={mainWord(topic)}>
        {focus && <p className="mt-3 max-w-[65ch] text-lg text-muted-foreground">Focus: {focus}</p>}
      </PageHead>
      {run.status === 'awaiting_approval' ? (
        <PlanEditor
          run={run}
          onApproved={(sub_questions) => setRun({ ...run, sub_questions, status: 'researching' })}
        />
      ) : run.status === 'failed' ? (
        <div className="mt-9 max-w-[60ch]">
          <p className="mb-5 text-lg">
            This report could not be finished. It does not count towards your daily limit. The free
            AI models may be busy, so try again in a few minutes.
          </p>
          <Button asChild>
            <Link to="/new" state={{ topic }}>
              Ask again
            </Link>
          </Button>
        </div>
      ) : (
        <Progress
          key={run.status === 'planning' ? 'plan' : 'research'}
          runId={id}
          subQuestions={run.sub_questions}
          start={run.status === 'planning' ? 'plan' : 'research'}
          onEnd={load}
        />
      )}
    </div>
  )
}
