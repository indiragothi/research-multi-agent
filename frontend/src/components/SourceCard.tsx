import { SourceName } from '@/components/Evidence'
import type { Source } from '@/lib/api'
import { plural } from '@/lib/progress'
import { kindOf } from '@/lib/source'

type Props = { source: Source; number?: number; claims: number }

/** One source in a box: who published it, the link, what kind it is and how much rests on it. */
export function SourceCard({ source, number, claims }: Props) {
  const { label, strength } = kindOf(source)
  return (
    <li className="flex gap-4 rounded-lg border bg-card p-5">
      <SourceNumber value={number} />
      <div className="min-w-0">
        <SourceName source={source} />
        <p className="mt-2 flex flex-wrap gap-x-4 text-sm text-muted-foreground">
          <span>{label}</span>
          <span>Strength: {strength}</span>
          <span>Used in {plural(claims, 'claim')}</span>
        </p>
      </div>
    </li>
  )
}

export function SourceNumber({ value }: { value?: number }) {
  return (
    <span className="inline-block h-fit rounded-[3px] bg-muted px-1.5 text-xs leading-5 font-bold text-primary">
      <span className="sr-only">Source </span>
      {value}
    </span>
  )
}
