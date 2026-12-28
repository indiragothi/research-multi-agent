import { useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation } from 'react-router'
import { FormError, inputStyle } from '@/components/Form'
import { Button } from '@/components/ui/button'
import { api, messageOf } from '@/lib/api'
import { useSession } from '@/lib/session'
import { supabase } from '@/lib/supabase'

export function Account({ mode }: { mode: 'login' | 'signup' }) {
  const { userId } = useSession()
  const location = useLocation()
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)
  const isSignup = mode === 'signup'

  if (userId) return <Navigate to={(location.state as { from?: string })?.from ?? '/'} replace />

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const email = String(form.get('email')).trim()
    const password = String(form.get('password'))
    setBusy(true)
    setError(undefined)
    try {
      if (isSignup) await api.signUp(email, password)
      const { error } = await supabase.auth.signInWithPassword({ email, password })
      if (error?.code === 'invalid_credentials') throw new Error('Wrong email or password.')
      if (error) throw new Error('Login did not work. Try again in a moment.')
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-md px-5 py-14">
      <h1 className="mb-2 text-4xl">{isSignup ? 'Create an account' : 'Log in'}</h1>
      <p className="mb-8">
        {isSignup ? 'You can make 3 reports a day. ' : ''}
        <Link
          className="underline underline-offset-4"
          state={location.state}
          to={isSignup ? '/login' : '/signup'}
        >
          {isSignup ? 'I already have an account' : 'I need an account'}
        </Link>
      </p>
      <form onSubmit={submit} className="space-y-5">
        <label className="block">
          <span className="mb-1 block font-semibold">Email</span>
          <input
            className={inputStyle}
            name="email"
            type="email"
            autoComplete="email"
            maxLength={254}
            required
          />
        </label>
        <label className="block">
          <span className="mb-1 block font-semibold">Password</span>
          <input
            className={inputStyle}
            name="password"
            type="password"
            autoComplete={isSignup ? 'new-password' : 'current-password'}
            minLength={isSignup ? 8 : undefined}
            maxLength={72}
            required
          />
          {isSignup && (
            <span className="mt-1 block text-muted-foreground">
              At least 8 characters. It cannot be reset by email yet, so keep it safe.
            </span>
          )}
        </label>
        <FormError message={error} />
        <Button type="submit" disabled={busy} className="w-full">
          {isSignup ? 'Create account' : 'Log in'}
        </Button>
      </form>
    </div>
  )
}
