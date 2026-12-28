/* oxlint-disable react/only-export-components */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { api, type Me } from './api'
import { supabase } from './supabase'

type Session = {
  /** undefined until we know whether someone is logged in. */
  userId: string | null | undefined
  me: Me | null
  refreshMe: () => void
}

const SessionContext = createContext<Session>({ userId: undefined, me: null, refreshMe: () => {} })
export const useSession = () => useContext(SessionContext)

export function SessionProvider({ children }: { children: ReactNode }) {
  const [userId, setUserId] = useState<string | null>()
  const [me, setMe] = useState<Me | null>(null)

  useEffect(() => {
    // Also called once at the start with the saved login.
    const { data } = supabase.auth.onAuthStateChange((_, session) => {
      setUserId(session?.user.id ?? null)
      if (!session) setMe(null)
    })
    return () => data.subscription.unsubscribe()
  }, [])

  const refreshMe = useCallback(() => {
    // The header can live without these numbers, so a failure is not shown.
    api.me().then(setMe, () => setMe(null))
  }, [])

  useEffect(() => {
    if (userId) refreshMe()
  }, [userId, refreshMe])

  const value = useMemo(() => ({ userId, me, refreshMe }), [userId, me, refreshMe])
  return <SessionContext value={value}>{children}</SessionContext>
}
