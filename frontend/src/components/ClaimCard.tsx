import { BookOpen, ChevronDown } from 'lucide-react'
import { ConfidenceBadge } from '@/components/Badges'
import { Evidence } from '@/components/Evidence'
import type { Claim, Source } from '@/lib/api'
import { confidenceOf } from '@/lib/source'

const EDGE = { high: 'border-l-good', medium: 'border-l-warn', low: 'border-l-destructive' }

type Props = {
  id: string
  number: number
  claim: Claim
  sources: Map<string, Source>
  open: boolean
  onToggle: () => void
}

/** One claim. When it opens, it takes the full width and shows the exact words behind it. */
export function ClaimCard({ id, number, claim, sources, open, onToggle }: Props) {
  const confidence = confidenceOf(claim, sources)
  const pages = new Set(claim.citations.map((item) => sources.get(item.source_id)?.url)).size
  return (
    <li
      id={id}
      className={`scroll-mt-6 rounded-xl border border-l-[5px] bg-card shadow-xs ${EDGE[confidence]} ${open ? 'md:col-span-2' : ''}`}
    >
      <button
        type="button"
        aria-expanded={open}
        onClick={onToggle}
        className="group w-full cursor-pointer rounded-xl p-5 text-left"
      >
        <span className="flex items-center gap-2.5">
          <span className="text-sm font-semibold text-muted-foreground">{number}.</span>
          <ConfidenceBadge value={confidence} />
          <span className="flex items-center gap-1.5 text-sm text-muted-foreground">
            <BookOpen aria-hidden className="size-4" />
            {pages}
            <span className="sr-only">{pages === 1 ? 'source' : 'sources'}</span>
          </span>
          <ChevronDown
            aria-hidden
            className={`ml-auto size-5 text-muted-foreground transition-transform ${open ? 'rotate-180' : ''}`}
          />
        </span>
        <span className="mt-2.5 block leading-snug font-semibold">
          <span className={open ? 'marked marked-now' : 'decoration-marker decoration-3 underline-offset-4 group-hover:underline'}>
            {claim.text}
          </span>
        </span>
      </button>
      {open && (
        <div className="mx-5 border-t pt-5 pb-6">
          <Evidence claim={claim} sources={sources} />
        </div>
      )}
    </li>
  )
}
