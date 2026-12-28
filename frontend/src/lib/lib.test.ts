import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readEvents } from './events.ts'
import { joinTopic, mainWord, numberSources, splitTopic } from './report.ts'
import { claimsFrom, confidenceOf, creditOf, kindOf } from './source.ts'
import { clock, countQuotes, toLines, toQuestions, toSteps, type News } from './progress.ts'
import { cleanEdges, isWebLink, shortTitle, splitAtQuote } from './quote.ts'

test('events are read correctly when they arrive in pieces', async () => {
  const text =
    'event: progress\ndata: {"message": "Zwölf"}\n\n: waiting\n\nevent: end\ndata: {"status": "done"}\n\n'
  const bytes = new TextEncoder().encode(text)
  const stream = new ReadableStream<Uint8Array<ArrayBuffer>>({
    start(controller) {
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]))
      controller.close()
    },
  })
  const events = []
  for await (const event of readEvents(stream)) events.push(event)
  assert.deepEqual(events, [
    { name: 'progress', data: { message: 'Zwölf' } },
    { name: 'end', data: { status: 'done' } },
  ])
})

test('a quote is found inside its context', () => {
  assert.deepEqual(splitAtQuote('One. Two. Three.', 'Two.'), ['One. ', 'Two.', ' Three.'])
  assert.deepEqual(splitAtQuote('Other text', 'Two.'), ['', 'Two.', ''])
})

test('source text and links are made safe to show', () => {
  assert.equal(cleanEdges('| a | b |'), 'a | b')
  assert.equal(cleanEdges('- '), '')
  assert.equal(cleanEdges('-5% change'), '-5% change')
  assert.equal(shortTitle('Page | Site | Site'), 'Page')
  assert.equal(isWebLink('https://example.com'), true)
  assert.equal(isWebLink('javascript:alert(1)'), false)
})

test('steps and questions follow the news', () => {
  const news: News[] = [
    { step: 'research', message: 'Searching', question: 1, stage: 'search', at: 100 },
    { step: 'research', message: 'Searching', question: 2, stage: 'search', at: 100 },
    { step: 'research', message: 'Found 3 quotes', question: 1, done: true, quotes: 3, at: 110 },
    { step: 'research', message: 'Reading a.com', question: 2, stage: 'read', at: 112 },
  ]
  const states = (items: News[]) => toSteps(items, 'plan').map((step) => step.state)
  assert.deepEqual(states([]), ['working', 'waiting', 'waiting', 'waiting', 'waiting'])
  // The plan was made before this list began, so it counts as done.
  assert.deepEqual(states(news), ['done', 'working', 'waiting', 'waiting', 'waiting'])
  const questions = toQuestions(news, ['A?', 'B?', 'C?'], false)
  assert.deepEqual(
    questions.map((item) => [item.state, item.stage]),
    [
      ['done', 5],
      ['working', 1],
      ['waiting', -1],
    ],
  )
  assert.equal(countQuotes(news), 3)

  const later: News[] = [...news, { step: 'write', message: 'Writing', at: 120 }]
  const research = toSteps(later, 'plan')[1]
  assert.deepEqual([research.state, research.startedAt, research.endedAt], ['done', 100, 120])
  const end: News[] = [...later, { step: 'report', message: 'Ready', at: 130 }]
  assert.deepEqual(new Set(states(end)), new Set(['done']))
})

test('time is shown as minutes and seconds', () => {
  assert.equal(clock(74.9), '1:14')
  assert.equal(clock(-2), '0:00')
})

test('strength of a source follows from its kind', () => {
  const strength = (url: string, type = 'web') => kindOf({ url, type }).strength
  assert.equal(strength('https://arxiv.org/abs/2406.16008v2', 'arxiv'), 'strong')
  assert.equal(strength('https://www.cambridge.org/core/article'), 'strong')
  assert.equal(strength('https://chicagounbound.uchicago.edu/x'), 'strong')
  assert.equal(strength('https://en.wikipedia.org/?curid=1', 'wikipedia'), 'medium')
  // Names that only look like a trusted site stay basic.
  assert.equal(strength('https://notarxiv.org/abs/1'), 'basic')
  assert.equal(strength('https://arxiv.org.example.com/abs/1'), 'basic')
  assert.equal(strength('https://harvard.edu.example.com/'), 'basic')
})

test('a source is named by its authors or its website', () => {
  const url = 'https://arxiv.org/abs/2406.16008v2'
  assert.equal(creditOf({ url }), 'arxiv.org (2024)')
  assert.equal(creditOf({ url, authors: ['A', 'B'], year: 2025 }), 'A, B (2025)')
  const many = ['A', 'B', 'C', 'D', 'E']
  assert.equal(creditOf({ url, authors: many, year: null }), 'A, B, C and 2 others (2024)')
  assert.equal(creditOf({ url: 'https://www.example.com/2406.16008' }), 'example.com')
})

test('a page that was stored twice counts each claim once', () => {
  const source = (id: string, url: string) => ({ id, url, title: '', type: 'web' })
  const claim = (...ids: string[]) =>
    ({ citations: ids.map((source_id) => ({ source_id })) }) as Parameters<typeof claimsFrom>[1][0]
  const sources = [source('1', 'a'), source('2', 'a'), source('3', 'b')]
  assert.equal(claimsFrom('a', [claim('1', '2'), claim('2'), claim('3')], sources), 2)
})

test('news becomes lines with a bold word and details', () => {
  const news: News[] = [
    { step: 'research', message: 'Reading a.com, b.com', at: 1 },
    { step: 'research', message: 'Turning 15 of 58 chunks into embeddings', at: 2 },
    { step: 'check', message: '2 claims say more than their sources, rewriting them', at: 3 },
  ]
  assert.deepEqual(
    toLines(news, false).map(({ label, detail, state }) => [label, detail, state]),
    [
      ['Reading', 'a.com, b.com', 'done'],
      ['Embedding', '15 of 58 chunks', 'done'],
      ['2 claims', 'say more than their sources, rewriting them', 'working'],
    ],
  )
  assert.equal(toLines(news, true)[2].state, 'done')
})

test('confidence follows from the number and the kind of sources', () => {
  const urls: Record<string, string> = {
    paper: 'https://arxiv.org/abs/2406.16008',
    blog: 'https://blog.com/1',
    same: 'https://www.blog.com/2',
    other: 'https://other.com',
  }
  const sources = new Map(
    Object.entries(urls).map(([id, url]) => [id, { id, url, title: '', type: 'web' }]),
  )
  const of = (status: string, ...ids: string[]) =>
    confidenceOf(
      { status, citations: ids.map((source_id) => ({ source_id })) } as Parameters<
        typeof confidenceOf
      >[0],
      sources,
    )
  assert.equal(of('supported', 'paper', 'blog'), 'high')
  assert.equal(of('supported', 'paper'), 'medium')
  assert.equal(of('supported', 'blog', 'other'), 'medium')
  // Two pages of one site are not independent.
  assert.equal(of('supported', 'blog', 'same'), 'low')
  assert.equal(of('unverified', 'paper', 'blog'), 'low')
})

test('the focus is stored with the topic and shown apart from it', () => {
  assert.deepEqual(splitTopic(joinTopic(' What is\nRAG? ', ' only studies ')), {
    topic: 'What is RAG?',
    focus: 'only studies',
  })
  assert.deepEqual(splitTopic(joinTopic('What is RAG?', ' ')), { topic: 'What is RAG?' })
  assert.equal(mainWord('Does RAG reduce hallucinations?'), 'hallucinations')
})

test('one page keeps one number', () => {
  const source = (id: string, url: string) => ({ id, url, title: '', type: 'web' })
  const numbers = numberSources([source('1', 'a'), source('2', 'b'), source('3', 'a')])
  assert.deepEqual([...numbers.values()], [1, 2, 1])
})
