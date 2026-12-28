import { ArrowLeft } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

export const pageWidth = 'mx-auto w-full max-w-6xl px-5 sm:px-8'

type HeadProps = { label: string; title: string; word: string; children?: ReactNode }

/** The top of a page: a small label, the title, and one large pale word behind them. */
export function PageHead({ label, title, word, children }: HeadProps) {
  return (
    <div className="@container relative isolate pt-12">
      <span
        aria-hidden
        className="pointer-events-none absolute top-0 -left-1 -z-10 font-sans leading-none font-extrabold tracking-tighter whitespace-nowrap text-[#f0ede6] uppercase select-none"
        // A long word gets smaller letters, so that it always fits.
        style={{ fontSize: `min(8.5rem, ${100 / (Math.max(word.length, 6) * 0.72)}cqw)` }}
      >
        {word}
      </span>
      <p className="label mb-1">{label}</p>
      <h1 className="max-w-[34ch] text-3xl leading-[1.15] text-balance wrap-anywhere sm:text-[2.6rem]">
        {title}
      </h1>
      {children}
    </div>
  )
}

export function BackLink() {
  return (
    <Link
      to="/"
      className="mt-8 inline-flex items-center gap-2 rounded text-muted-foreground hover:text-foreground"
    >
      <ArrowLeft aria-hidden className="size-4" /> All topics
    </Link>
  )
}

export function SectionTitle({ children }: { children: ReactNode }) {
  return <h2 className="mt-14 mb-5 text-2xl">{children}</h2>
}
