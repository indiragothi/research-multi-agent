import type { Claim, Run, Source } from './api'

/** The claims about one sub-question. The letter names it, so a claim can be called "A2". */
export type Group = { letter: string; heading: string; claims: Claim[]; note?: string }

export const keptClaims = (run: Run) => run.claims.filter((claim) => !claim.removed)
export const shortAnswer = (run: Run) =>
  keptClaims(run).filter((claim) => claim.sub_question === 0)

export function toGroups(run: Run): Group[] {
  const kept = keptClaims(run)
  return run.sub_questions.map((heading, index) => {
    const claims = kept.filter((claim) => claim.sub_question === index + 1)
    let note: string | undefined
    if (!claims.length) note = 'Not enough evidence was found for this part.'
    else if (run.thin_evidence.includes(index + 1)) note = 'This part rests on little evidence.'
    return { letter: String.fromCharCode(65 + index), heading, claims, note }
  })
}

/** A page can be stored once for each sub-question that used it. Readers see it once. */
export function uniqueSources(sources: Source[]): Source[] {
  return sources.filter(
    (source, index) => sources.findIndex((other) => other.url === source.url) === index,
  )
}

/** One number for each web page, even if two sub-questions used the same page. */
export function numberSources(sources: Source[]): Map<string, number> {
  const urls = uniqueSources(sources).map((source) => source.url)
  return new Map(sources.map((source) => [source.id, urls.indexOf(source.url) + 1]))
}

const FOCUS = '\nFocus: '

/** The server stores one text, so the optional focus goes on a second line of the question. */
export function joinTopic(topic: string, focus: string): string {
  const title = topic.trim().replace(/\s+/g, ' ')
  return focus.trim() ? `${title}${FOCUS}${focus.trim()}` : title
}

export function splitTopic(question: string): { topic: string; focus?: string } {
  const at = question.indexOf(FOCUS)
  if (at === -1) return { topic: question }
  return { topic: question.slice(0, at), focus: question.slice(at + FOCUS.length) }
}

/** The longest word of the topic, for the large pale word behind the title. */
export function mainWord(topic: string): string {
  const words = topic.match(/[\p{L}\p{N}]+/gu) ?? []
  return words.reduce((best, word) => (word.length > best.length ? word : best), '')
}
