import { ChevronRight } from 'lucide-react'
import type { ReactNode } from 'react'

type Props = {
  letter?: string
  title: string
  count: number
  open: boolean
  onToggle: () => void
  children: ReactNode
}

/** A heading with a line and a number. It opens and closes the part below it. */
export function Fold({ letter, title, count, open, onToggle, children }: Props) {
  return (
    <section>
      <h3>
        <button
          type="button"
          aria-expanded={open}
          onClick={onToggle}
          className="group flex w-full cursor-pointer items-center gap-3 rounded py-3 text-left text-primary"
        >
          <ChevronRight
            aria-hidden
            className={`size-5 shrink-0 text-muted-foreground transition-transform ${open ? 'rotate-90' : ''}`}
          />
          {letter && <span className="font-sans font-bold">{letter}</span>}
          <span className="text-lg leading-snug group-hover:underline group-hover:underline-offset-4">
            {title}
          </span>
          <span aria-hidden className="h-px min-w-6 flex-1 bg-border" />
          <span className="font-sans text-sm text-muted-foreground">{count}</span>
        </button>
      </h3>
      {open && <div className="animate-[appear_0.25s] pt-1 pb-5 sm:pl-8">{children}</div>}
    </section>
  )
}
