import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { FormError, inputStyle } from '@/components/Form'
import { PageHead, pageWidth } from '@/components/Page'
import { Topic } from '@/components/Topic'
import { Button } from '@/components/ui/button'
import sampleData from '@/data/sample.json'
import { api, messageOf, type Run, type RunSummary } from '@/lib/api'
import { useSession } from '@/lib/session'

const sample = sampleData as Run
const PAGE = 8
const REFRESH_MS = 5000
const FILTERS = ['All', 'Finished', 'In progress'] as const
type Filter = (typeof FILTERS)[number]

const isLive = (run: RunSummary) => run.status !== 'done' && run.status !== 'failed'
const fits = (run: RunSummary, filter: Filter) =>
  filter === 'All' || (filter === 'In progress' ? isLive(run) : run.status === 'done')

export function Topics() {
  const { userId } = useSession()
  // The key drops the list of one user before another one logs in.
  return <TopicList key={userId ?? 'visitor'} userId={userId} />
}

/** The start page: search in old reports, or go to the form for a new one. */
function TopicList({ userId }: { userId: string | null | undefined }) {
  const { runs, details, error, remove } = useReports(Boolean(userId))
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<Filter>('All')
  const [shown, setShown] = useState(PAGE)

  const all: RunSummary[] = [...(runs ?? []), sample]
  const words = search.toLowerCase().split(/\s+/).filter(Boolean)
  const found = all.filter((run) => {
    const claims = run === sample ? sample.claims : (details.get(run.id)?.claims ?? [])
    const text = [run.question, ...claims.map((claim) => claim.text)].join(' ').toLowerCase()
    return words.every((word) => text.includes(word))
  })
  const list = found.filter((run) => fits(run, filter))
  const loading = userId === undefined || (userId && !runs && !error)

  return (
    <div className={`${pageWidth} pb-10`}>
      <div className="grid items-end gap-8 lg:grid-cols-[minmax(0,1fr)_17rem]">
        <PageHead label="Research agent" title="Evidence-backed research" word="Research">
          <p className="mt-3 text-lg text-muted-foreground">
            Don’t see your topic?{' '}
            <Link to="/new" className="rounded text-primary underline underline-offset-4">
              Submit a research request
            </Link>
          </p>
        </PageHead>
        <aside className="rounded-xl border bg-card p-5 text-sm lg:mt-10">
          <h2 className="label mb-1.5">How a report is made</h2>
          <p className="text-muted-foreground">
            The agent reads research papers, websites and Wikipedia and copies exact quotes. A second AI model
            then checks every claim against its quote.
          </p>
          <Link
            to="/results"
            className="mt-3 inline-block rounded font-medium text-primary underline-offset-4 hover:underline"
          >
            See the test results
          </Link>
        </aside>
      </div>

      <input
        type="search"
        aria-label="Search your reports"
        placeholder="Search topics or keywords in your reports…"
        className={`${inputStyle} mt-9`}
        value={search}
        onChange={(event) => setSearch(event.target.value)}
      />
      <div className="mt-3 flex flex-wrap gap-2">
        {FILTERS.map((name) => (
          <Button
            key={name}
            size="sm"
            variant={filter === name ? 'default' : 'outline'}
            aria-pressed={filter === name}
            onClick={() => setFilter(name)}
          >
            {name} ({found.filter((run) => fits(run, name)).length})
          </Button>
        ))}
      </div>

      <div className="mt-7 flex items-center gap-4">
        <h2 className="text-xl text-primary">{userId ? 'Your research' : 'Research'}</h2>
        <span aria-hidden className="h-px flex-1 bg-border" />
        <span className="text-sm text-muted-foreground">{list.length}</span>
      </div>
      <FormError message={error} />
      {loading && <p className="py-6 text-muted-foreground">Loading your reports…</p>}
      <ul>
        {list.slice(0, shown).map((run) =>
          run === sample ? (
            <Topic key="sample" run={sample} detail={sample} link="/sample" tag="Example" />
          ) : (
            <Topic
              key={run.id}
              run={run}
              detail={details.get(run.id)}
              link={`/reports/${run.id}`}
              onDelete={() => remove(run.id)}
            />
          ),
        )}
      </ul>
      {list.length > shown && (
        <Button variant="outline" className="mt-6" onClick={() => setShown(shown + PAGE)}>
          Show more
        </Button>
      )}
      {!list.length && !loading && (
        <div className="py-8">
          <p className="mb-4 text-lg">
            {words.length ? 'No report matches your search.' : 'There is nothing here at the moment.'}
          </p>
          <Button asChild>
            <Link to="/new" state={{ topic: search.trim() }}>
              {words.length ? 'Research this topic' : 'Submit a research request'}
            </Link>
          </Button>
        </div>
      )}
    </div>
  )
}

/** The user's reports. Running ones are asked for again until they are finished. */
function useReports(loggedIn: boolean) {
  const [runs, setRuns] = useState<RunSummary[]>()
  const [details, setDetails] = useState<Map<string, Run>>(new Map())
  const [error, setError] = useState<string>()
  const failed = useRef(new Set<string>())
  const live = runs?.some(isLive) ?? false

  useEffect(() => {
    if (!loggedIn) return
    let stopped = false
    const load = () =>
      api.runs().then(
        (loaded) => {
          if (stopped) return
          setRuns(loaded)
          setError(undefined)
        },
        (error: unknown) => !stopped && setError(messageOf(error)),
      )
    if (!live) void load()
    const timer = live ? setInterval(load, REFRESH_MS) : undefined
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [loggedIn, live])

  // The list has only the questions. The findings come from the reports, one after another.
  useEffect(() => {
    const next = runs?.find(
      (run) => run.status === 'done' && !details.has(run.id) && !failed.current.has(run.id),
    )
    if (!next) return
    let stopped = false
    api.run(next.id).then(
      (run) => !stopped && setDetails((current) => new Map(current).set(run.id, run)),
      // The title is enough if one report cannot be loaded.
      () => {
        failed.current.add(next.id)
        if (!stopped) setDetails((current) => new Map(current))
      },
    )
    return () => {
      stopped = true
    }
  }, [runs, details])

  async function remove(id: string) {
    try {
      await api.remove(id)
      setRuns((current) => current?.filter((run) => run.id !== id))
    } catch (error) {
      setError(messageOf(error))
    }
  }

  return { runs, details, error, remove }
}
