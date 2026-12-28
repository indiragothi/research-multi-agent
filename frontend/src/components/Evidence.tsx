import { ExternalLink } from 'lucide-react'
import { StrengthBadge } from '@/components/Badges'
import type { Citation, Claim, Source } from '@/lib/api'
import { cleanEdges, isWebLink, shortTitle, siteName, splitAtQuote } from '@/lib/quote'
import { kindOf, yearOf } from '@/lib/source'

const VERDICTS = {
  supported: { label: 'Supported', color: 'text-good' },
  partial: { label: 'Partly supported', color: 'text-warn' },
  not_supported: { label: 'Not supported', color: 'text-destructive' },
  unverified: { label: 'Not checked', color: 'text-warn' },
}

/** The source text of one claim, with the quote highlighted, and the checker's decision. */
export function Evidence({ claim, sources }: { claim: Claim; sources: Map<string, Source> }) {
  const verdict = VERDICTS[claim.status]
  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <h4 className="label">Where this comes from</h4>
        {claim.citations.map((citation, index) => (
          <Excerpt key={index} citation={citation} source={sources.get(citation.source_id)} />
        ))}
      </div>
      <div className="rounded-lg bg-muted px-5 py-4">
        <h4 className="label mb-1">What the checker says</h4>
        <p>
          <strong className={verdict.color}>{verdict.label}.</strong>{' '}
          {claim.status === 'unverified'
            ? 'The checker was not available for this claim. Read the quote before you rely on it.'
            : claim.reason}
        </p>
      </div>
    </div>
  )
}

function Excerpt({ citation, source }: { citation: Citation; source?: Source }) {
  const [before, quote, after] = splitAtQuote(citation.context, citation.quote)
  return (
    <figure className="rounded-lg border bg-card p-5">
      {source && (
        <figcaption className="mb-3 flex items-start justify-between gap-4">
          <SourceName source={source} />
          <StrengthBadge value={kindOf(source).strength} />
        </figcaption>
      )}
      <blockquote className="leading-relaxed wrap-anywhere whitespace-pre-line text-muted-foreground">
        {cleanEdges(before)}
        {cleanEdges(before) && ' '}
        <mark className="marked marked-now text-foreground">{cleanEdges(quote)}</mark>
        {cleanEdges(after) && ` ${cleanEdges(after)}`}
      </blockquote>
    </figure>
  )
}

/** Who published it, with the year if we know it, and the linked title below. */
export function SourceName({ source }: { source: Pick<Source, 'url' | 'title'> }) {
  const year = yearOf(source.url)
  return (
    <div className="min-w-0">
      <p className="font-semibold wrap-anywhere">
        {siteName(source.url)}
        {year && ` (${year})`}
      </p>
      <SourceLink source={source} />
    </div>
  )
}

export function SourceLink({ source }: { source: Pick<Source, 'url' | 'title'> }) {
  if (!isWebLink(source.url)) return shortTitle(source.title)
  return (
    <a
      className="rounded wrap-anywhere text-primary underline-offset-4 hover:underline"
      href={source.url}
      target="_blank"
      rel="noreferrer"
    >
      {shortTitle(source.title)}
      <ExternalLink aria-label="(opens in a new tab)" className="ml-1.5 inline size-3.5" />
    </a>
  )
}
