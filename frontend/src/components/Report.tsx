import { useMemo, useState } from 'react'
import { flushSync } from 'react-dom'
import { ClaimCard } from '@/components/ClaimCard'
import { SourceLink } from '@/components/Evidence'
import { Fold } from '@/components/Fold'
import { KeyFindings } from '@/components/KeyFindings'
import { BackLink, PageHead, pageWidth, SectionTitle } from '@/components/Page'
import { SourceCard } from '@/components/SourceCard'
import type { Run } from '@/lib/api'
import {
  keptClaims,
  mainWord,
  numberSources,
  shortAnswer,
  splitTopic,
  toGroups,
  uniqueSources,
} from '@/lib/report'
import { claimsFrom } from '@/lib/source'

export function Report({ run, children }: { run: Run; children?: React.ReactNode }) {
  const { topic, focus } = splitTopic(run.question)
  const kept = keptClaims(run)
  const refused = run.claims.filter((claim) => claim.removed)
  const checked = kept.filter((claim) => claim.status !== 'unverified').length
  const groups = toGroups(run)
  const pages = uniqueSources(run.sources)
  const numbers = numberSources(run.sources)
  const sources = useMemo(() => new Map(run.sources.map((item) => [item.id, item])), [run.sources])
  // Names of what is open: a letter for a group, "A1" for a claim.
  const [open, setOpen] = useState(() => new Set(['A']))

  function toggle(name: string) {
    const next = new Set(open)
    if (!next.delete(name)) next.add(name)
    setOpen(next)
  }

  function show(claim: string) {
    // The card must be on the page before we can scroll to it.
    flushSync(() => setOpen(new Set([...open, claim[0], claim])))
    document.getElementById(claim)?.scrollIntoView({ block: 'start' })
    document.getElementById(claim)?.querySelector('button')?.focus({ preventScroll: true })
  }

  return (
    <article className={`${pageWidth} pb-10`}>
      <BackLink />
      <PageHead label="Research report" title={topic} word={mainWord(topic)}>
        {focus && <p className="mt-3 max-w-[65ch] text-lg text-muted-foreground">Focus: {focus}</p>}
      </PageHead>
      <dl className="mt-8 flex flex-wrap gap-x-8 gap-y-3">
        <Fact value={checked} label={checked === 1 ? 'claim checked' : 'claims checked'} />
        <Fact value={pages.length} label={pages.length === 1 ? 'source cited' : 'sources cited'} />
        {refused.length > 0 && <Fact value={refused.length} label="refused by the checker" />}
        {run.duration_seconds !== null && (
          <Fact value={Math.round(run.duration_seconds)} label="seconds of research" />
        )}
      </dl>

      {run.limits_hit.length > 0 && (
        <p className="mt-8 rounded-lg bg-warn-soft px-5 py-3">
          This report stopped early, so parts may be missing. Reason: {run.limits_hit.join(', ')}.
        </p>
      )}
      {!kept.length && (
        <p className="mt-10 max-w-[65ch] text-lg">
          No source answered this question, so the report makes no claims. Try a more general
          question, or check the spelling of names.
        </p>
      )}

      {kept.length > 0 && (
        <>
          <KeyFindings
            answer={shortAnswer(run)}
            groups={groups}
            sources={sources}
            numbers={numbers}
            onOpen={show}
          />
          <SectionTitle>Research findings</SectionTitle>
          {groups.map((group) => (
            <Fold
              key={group.letter}
              letter={group.letter}
              title={group.heading}
              count={group.claims.length}
              open={open.has(group.letter)}
              onToggle={() => toggle(group.letter)}
            >
              {group.note && <p className="mb-3 text-warn">{group.note}</p>}
              <ul className="grid items-start gap-3 md:grid-cols-2">
                {group.claims.map((claim, index) => {
                  const id = `${group.letter}${index + 1}`
                  return (
                    <ClaimCard
                      key={id}
                      id={id}
                      number={index + 1}
                      claim={claim}
                      sources={sources}
                      open={open.has(id)}
                      onToggle={() => toggle(id)}
                    />
                  )
                })}
              </ul>
            </Fold>
          ))}
          <p className="mt-4 max-w-[80ch] text-sm text-muted-foreground">
            Confidence follows a fixed rule. High: two or more sites, one of them a strong source.
            Medium: two or more sites, or one source better than an ordinary website. Low: one
            ordinary website.
          </p>
        </>
      )}

      {run.disagreements.length > 0 && (
        <>
          <SectionTitle>Where sources disagree</SectionTitle>
          {run.disagreements.map((item) => (
            <div key={item.topic} className="mb-6 rounded-xl border bg-card p-6">
              <h3 className="mb-4 text-xl">{item.topic}</h3>
              <div className="grid gap-5 md:grid-cols-2">
                {item.positions.map((position) => (
                  <div key={position.view} className="rounded-lg bg-peach p-5">
                    <p className="font-semibold">{position.view}</p>
                    {position.sources.map((source, index) => (
                      <p key={index} className="mt-3 text-muted-foreground">
                        “{source.quote}” <SourceLink source={source} />
                      </p>
                    ))}
                  </div>
                ))}
              </div>
            </div>
          ))}
        </>
      )}

      {refused.length > 0 && (
        <>
          <SectionTitle>Checker</SectionTitle>
          <Fold
            title="What the checker refused"
            count={refused.length}
            open={open.has('refused')}
            onToggle={() => toggle('refused')}
          >
            <p className="mb-3 text-muted-foreground">
              The first draft said more than its sources. These sentences were corrected or left out.
            </p>
            <ul className="space-y-3">
              {refused.map((claim) => (
                <li key={claim.text} className="rounded-lg border border-destructive/30 bg-[#fff6f5] p-5">
                  <s className="decoration-destructive">{claim.text}</s>
                  <p className="mt-1 text-muted-foreground">{claim.reason}</p>
                </li>
              ))}
            </ul>
          </Fold>
        </>
      )}

      {pages.length > 0 && (
        <>
          <SectionTitle>Sources</SectionTitle>
          <Fold
            title="All cited sources"
            count={pages.length}
            open={open.has('sources')}
            onToggle={() => toggle('sources')}
          >
            <p className="mb-4 max-w-[80ch] text-sm text-muted-foreground">
              Strength describes the kind of source: strong for research papers, scientific
              publishers, universities and governments, medium for encyclopedias, basic for other
              websites. It does not mean that the source is right. Papers on arXiv may not be peer
              reviewed.
            </p>
            <ol className="space-y-3">
              {pages.map((source) => (
                <SourceCard
                  key={source.id}
                  source={source}
                  number={numbers.get(source.id)}
                  claims={claimsFrom(source.url, kept, run.sources)}
                />
              ))}
            </ol>
          </Fold>
        </>
      )}
      {children}
    </article>
  )
}

function Fact({ value, label }: { value: number; label: string }) {
  return (
    <div className="flex flex-row-reverse items-baseline gap-2">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-bold">{value}</dd>
    </div>
  )
}
