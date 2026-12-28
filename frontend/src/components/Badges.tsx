import type { Confidence, Strength } from '@/lib/source'

const GOOD = 'bg-good-soft text-good'
const MIDDLE = 'bg-warn-soft text-warn'
const WEAK = 'bg-bad-soft text-destructive'
const chip = 'inline-block rounded-full px-2.5 py-0.5 text-sm font-semibold whitespace-nowrap'

const CONFIDENCE = { high: GOOD, medium: MIDDLE, low: WEAK }
const STRENGTH = { strong: GOOD, medium: MIDDLE, basic: 'bg-muted text-muted-foreground' }

export function ConfidenceBadge({ value }: { value: Confidence }) {
  return <span className={`${chip} ${CONFIDENCE[value]} first-letter:uppercase`}>{value} confidence</span>
}

export function StrengthBadge({ value }: { value: Strength }) {
  return <span className={`${chip} ${STRENGTH[value]}`}>{value}</span>
}

const TAG = {
  normal: 'bg-chip text-primary',
  live: 'bg-warn-soft text-warn',
  off: 'bg-muted text-muted-foreground',
}

export function Tag({ children, tone }: { children: string; tone: keyof typeof TAG }) {
  return <span className={`${chip} ${TAG[tone]}`}>{children}</span>
}
