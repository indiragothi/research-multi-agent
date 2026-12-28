import { Plus, X } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { FormError, inputStyle } from '@/components/Form'
import { Button } from '@/components/ui/button'
import { api, messageOf, type Run } from '@/lib/api'

const MOST = 5

export function PlanEditor({ run, onApproved }: {
  run: Run
  onApproved: (subQuestions: string[]) => void
}) {
  const nextKey = useRef(run.sub_questions.length)
  const [items, setItems] = useState(() => run.sub_questions.map((text, key) => ({ key, text })))
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(undefined)
    try {
      const approved = items.map((item) => item.text)
      await api.approve(run.id, approved)
      onApproved(approved)
    } catch (error) {
      setError(messageOf(error))
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="mt-9 max-w-3xl space-y-5 rounded-2xl border bg-card p-6 shadow-xs sm:p-8">
      <div>
        <h2 className="mb-1 text-2xl">Is this the right plan?</h2>
        <p className="text-muted-foreground">The agent will research these questions. Change, remove or add any of them.</p>
      </div>
      <ol className="space-y-3">
        {items.map((item, index) => (
          <li key={item.key} className="flex items-start gap-2">
            <textarea
              aria-label={`Question ${index + 1}`}
              className={`${inputStyle} field-sizing-content resize-none`}
              rows={1}
              minLength={5}
              maxLength={300}
              required
              value={item.text}
              onChange={(event) =>
                setItems(
                  items.map((other) =>
                    other === item ? { ...item, text: event.target.value } : other,
                  ),
                )
              }
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="mt-0.5 size-11"
              aria-label={`Remove question ${index + 1}`}
              disabled={items.length === 1}
              onClick={() => setItems(items.filter((other) => other !== item))}
            >
              <X />
            </Button>
          </li>
        ))}
      </ol>
      {items.length < MOST && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => setItems([...items, { key: nextKey.current++, text: '' }])}
        >
          <Plus /> Add a question
        </Button>
      )}
      <FormError message={error} />
      <Button type="submit" disabled={busy} className="flex">
        {busy ? 'Starting…' : 'Start the research'}
      </Button>
    </form>
  )
}
