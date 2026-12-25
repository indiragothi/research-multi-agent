import { useCallback, useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'

const API_URL = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/$/, '')

type Status = 'checking' | 'ok' | 'error'

const MESSAGES: Record<Status, string> = {
  checking: 'Checking backend… a sleeping server can take about a minute.',
  ok: 'Backend OK',
  error: 'Backend not reachable',
}

async function fetchStatus(): Promise<Status> {
  try {
    const response = await fetch(`${API_URL}/health`)
    return response.ok ? 'ok' : 'error'
  } catch {
    return 'error'
  }
}

export default function App() {
  const [status, setStatus] = useState<Status>('checking')

  useEffect(() => {
    void fetchStatus().then(setStatus)
  }, [])

  const retry = useCallback(() => {
    setStatus('checking')
    void fetchStatus().then(setStatus)
  }, [])

  return (
    <main className="mx-auto flex min-h-screen max-w-xl flex-col justify-center gap-4 p-6">
      <h1 className="text-3xl font-semibold">Research Agent</h1>
      <p className="text-muted-foreground">Research reports with verified citations.</p>
      <p role="status">{MESSAGES[status]}</p>
      <Button className="self-start" onClick={retry} disabled={status === 'checking'}>
        Check again
      </Button>
    </main>
  )
}
