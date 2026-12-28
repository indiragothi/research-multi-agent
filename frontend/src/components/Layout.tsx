import { useSyncExternalStore } from 'react'
import { Link, NavLink, Outlet, ScrollRestoration, useNavigate } from 'react-router'
import { pageWidth } from '@/components/Page'
import { Button } from '@/components/ui/button'
import { isSlow, slowRequests } from '@/lib/api'
import { useSession } from '@/lib/session'
import { supabase } from '@/lib/supabase'

const REPO = 'https://github.com/indiragothi/research-multi-agent'
const linkStyle = 'rounded underline-offset-6 hover:underline aria-[current=page]:underline'

function listen(callback: () => void) {
  slowRequests.addEventListener('change', callback)
  return () => slowRequests.removeEventListener('change', callback)
}

export function Layout() {
  const slow = useSyncExternalStore(listen, isSlow)
  return (
    <div className="flex min-h-dvh flex-col">
      <Header />
      <p className="border-b bg-peach px-5 py-1.5 text-center text-sm text-muted-foreground">
        Reports are written by AI. The checker compares claims with their sources, but a source can be
        wrong.
      </p>
      {slow && (
        <p role="status" className="bg-marker px-5 py-2 text-center">
          The server is waking up. This can take about a minute.
        </p>
      )}
      <main className="flex-1">
        <Outlet />
      </main>
      <footer className="mt-10 border-t bg-muted">
        <div className={`${pageWidth} flex flex-wrap gap-x-8 gap-y-2 py-8`}>
          <p className="mr-auto font-heading text-lg">Research Agent</p>
          <Link className={linkStyle} to="/sample">
            Example report
          </Link>
          <Link className={linkStyle} to="/results">
            Test results
          </Link>
          <a className={linkStyle} href={REPO}>
            Source code
          </a>
        </div>
      </footer>
      <ScrollRestoration />
    </div>
  )
}

function Header() {
  const { userId, me } = useSession()
  const navigate = useNavigate()

  async function logOut() {
    await supabase.auth.signOut({ scope: 'local' })
    void navigate('/')
  }

  return (
    <header className="border-b bg-card">
      <div className={`${pageWidth} flex flex-wrap items-center gap-x-6 gap-y-2 py-3`}>
        <Link to="/" className="mr-auto flex items-center gap-3 rounded text-lg font-semibold">
          <img src="/favicon.svg" alt="" className="size-9" />
          Research Agent
        </Link>
        {userId && me && (
          <span className="text-sm text-muted-foreground max-md:hidden">
            {me.reports_left_today} of {me.daily_limit} reports left today
          </span>
        )}
        {userId ? (
          <button type="button" className={`${linkStyle} cursor-pointer`} onClick={logOut}>
            Log out
          </button>
        ) : (
          <NavLink className={linkStyle} to="/login">
            Log in
          </NavLink>
        )}
        <Button asChild size="sm" className="max-sm:hidden">
          <Link to="/new">New research</Link>
        </Button>
      </div>
    </header>
  )
}
