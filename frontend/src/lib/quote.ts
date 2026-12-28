/** Splits the text around a quote, so that the quote can be highlighted inside it. */
export function splitAtQuote(context: string, quote: string): [string, string, string] {
  const start = context.indexOf(quote)
  if (start === -1) return ['', quote, '']
  return [context.slice(0, start), quote, context.slice(start + quote.length)]
}

/** Removes the outer marks of table rows ("| a | b |") and lists ("- a") from web text. */
export function cleanEdges(text: string): string {
  return text.replace(/^\s*(\||[-*•](?=\s|$))\s*/, '').replace(/\s*\|\s*$/, '')
}

/** Page titles often end with the name of the site, which is shown anyway. */
export function shortTitle(title: string): string {
  return title.split(' | ')[0] || title
}

export function siteName(url: string): string {
  return URL.canParse(url) ? new URL(url).hostname.replace(/^www\./, '') : url
}

/** Source addresses come from the web. Only normal web links may become clickable. */
export function isWebLink(url: string): boolean {
  return /^https?:\/\//i.test(url)
}
