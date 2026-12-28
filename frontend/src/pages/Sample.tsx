import { Report } from '@/components/Report'
import sample from '@/data/sample.json'
import type { Run } from '@/lib/api'

export function Sample() {
  return <Report run={sample as Run} />
}
