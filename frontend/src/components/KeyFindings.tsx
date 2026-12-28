import { useState } from 'react'
import { Evidence } from '@/components/Evidence'
import { SourceNumber } from '@/components/SourceCard'
import type { Claim, Source } from '@/lib/api'
import type { Group } from '@/lib/report'

type Props = {
  answer: Claim[]
  groups: Group[]
  sources: Map<string, Source>
  numbers: Map<string, number>
  /** Opens a claim further down, for example "A1". */
  onOpen: (id: string) => void
}

/** The short answer as text, then the first finding of every sub-question. */
export function KeyFindings({ answer, groups, sources, numbers, onOpen }: Props) {
  const [chosen, setChosen] = useState<Claim>()
  const findings = groups.filter((group) => group.claims.length)
  // Four in rows of three would leave one alone.
  const columns = findings.length % 3 === 1 || findings.length === 2 ? '' : 'lg:grid-cols-3'

  function choose(claim: Claim) {
    setChosen(claim === chosen ? undefined : claim)
  }

  return (
    <section className="mt-10 rounded-2xl border bg-card p-6 shadow-xs sm:p-10">
      <h2 className="label mb-4">Key findings</h2>
      {answer.length > 0 && (
        <p className="text-lg leading-loose">
          {answer.map((claim, index) => {
            const cited = new Set(claim.citations.map((item) => numbers.get(item.source_id)))
            return (
              <span key={index}>
                {/* A real button cannot break across lines like the rest of the text. */}
                <span
                  role="button"
                  tabIndex={0}
                  aria-expanded={claim === chosen}
                  onClick={() => choose(claim)}
                  onKeyDown={(event) => {
                    if (event.key !== 'Enter' && event.key !== ' ') return
                    event.preventDefault()
                    choose(claim)
                  }}
                  className={`cursor-pointer ${
                    claim === chosen
                      ? 'marked marked-now'
                      : 'decoration-marker decoration-3 underline-offset-4 hover:underline'
                  }`}
                >
                  {claim.text}
                </span>{' '}
                {[...cited].map((number) => (
                  <span key={number} className="mr-1">
                    <SourceNumber value={number} />
                  </span>
                ))}
              </span>
            )
          })}
        </p>
      )}
      {chosen && (
        <div key={chosen.text} className="mt-5 animate-[appear_0.25s] rounded-xl bg-background p-4 sm:p-6">
          <Evidence claim={chosen} sources={sources} />
        </div>
      )}
      <p className="my-6 border-l-2 pl-4 text-sm text-muted-foreground">
        Select any sentence to see the exact words that support it. The checker compares claims with
        their sources. It cannot tell whether a source is right.
      </p>
      <ul className={`grid gap-x-9 gap-y-7 md:grid-cols-2 ${columns}`}>
        {findings.map((group) => (
          <li key={group.letter}>
            <h3 className="mb-1.5 font-sans text-base leading-snug font-semibold tracking-normal">
              {group.heading}
            </h3>
            <p className="text-muted-foreground">
              {group.claims[0].text}{' '}
              <button
                type="button"
                aria-label={`Open claim ${group.letter}1`}
                onClick={() => onOpen(`${group.letter}1`)}
                className="cursor-pointer rounded-[3px] bg-muted px-1.5 text-xs leading-5 font-bold text-primary hover:bg-chip"
              >
                {group.letter}1
              </button>
            </p>
          </li>
        ))}
      </ul>
    </section>
  )
}
