import type { Claim, Source } from './api'
import { siteName } from './quote.ts'

export type Strength = 'strong' | 'medium' | 'basic'
export type SourceKind = { label: string; strength: Strength }

const JOURNALS =
  /(^|\.)(nature|science|cambridge|springer|sciencedirect|ieee|acm|aclanthology|openreview|neurips|pnas|jmlr)\.(com|org|cc)$/
const PUBLIC_BODIES = /\.(edu|gov|ac\.[a-z]{2}|gov\.[a-z]{2})$/

/**
 * Says what kind of source this is. The strength comes only from the kind, by a fixed rule.
 * It does not say that the source is right, and no model guesses it.
 */
export function kindOf(source: Pick<Source, 'url' | 'type'>): SourceKind {
  const site = siteName(source.url)
  if (source.type === 'arxiv' || /(^|\.)arxiv\.org$/.test(site)) {
    return { label: 'Research paper', strength: 'strong' }
  }
  if (JOURNALS.test(site)) return { label: 'Scientific publisher', strength: 'strong' }
  if (PUBLIC_BODIES.test(site)) return { label: 'University or government', strength: 'strong' }
  if (source.type === 'wikipedia') return { label: 'Encyclopedia', strength: 'medium' }
  return { label: 'Website', strength: 'basic' }
}

/** The authors and year of a paper, or the name of the website: "Liu, Lin and 5 others (2024)". */
export function creditOf({ url, authors = [], year }: Pick<Source, 'url' | 'authors' | 'year'>) {
  // arXiv addresses begin with the year and month: 2406.16008 is from June 2024.
  const fromUrl = /arxiv\.org\/(?:abs|html|pdf)\/(\d{2})\d{2}\.\d{4,5}/.exec(url)?.[1]
  const when = year ?? (fromUrl && `20${fromUrl}`)
  const rest = authors.length - 3
  const names =
    rest > 1 ? `${authors.slice(0, 3).join(', ')} and ${rest} others` : authors.join(', ')
  return (names || siteName(url)) + (when ? ` (${when})` : '')
}

/** How many claims in the report rest on this page. One page can be stored more than once. */
export function claimsFrom(url: string, claims: Claim[], sources: Source[]): number {
  const ids = new Set(sources.filter((source) => source.url === url).map((source) => source.id))
  return claims.filter((claim) => claim.citations.some((item) => ids.has(item.source_id))).length
}

export type Confidence = 'high' | 'medium' | 'low'

/**
 * How well a claim is backed, by a fixed rule on its sources. No model guesses it.
 * high: two or more sites, one of them strong. medium: two or more sites, or one that is better
 * than an ordinary website. low: one ordinary website, or a claim that was not checked.
 */
export function confidenceOf(claim: Claim, sources: Map<string, Source>): Confidence {
  if (claim.status === 'unverified') return 'low'
  const used = claim.citations.flatMap((item) => sources.get(item.source_id) ?? [])
  const several = new Set(used.map((source) => siteName(source.url))).size > 1
  const strengths = used.map((source) => kindOf(source).strength)
  if (several && strengths.includes('strong')) return 'high'
  if (several || strengths.some((strength) => strength !== 'basic')) return 'medium'
  return 'low'
}

export const CONFIDENCES: Confidence[] = ['high', 'medium', 'low']
