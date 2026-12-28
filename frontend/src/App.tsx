import { createBrowserRouter, Link, Navigate, Outlet, RouterProvider, useLocation } from 'react-router'
import { Layout } from '@/components/Layout'
import { SessionProvider, useSession } from '@/lib/session'
import { Account } from '@/pages/Account'
import { NewTopic } from '@/pages/NewTopic'
import { Results } from '@/pages/Results'
import { RunPage } from '@/pages/RunPage'
import { Sample } from '@/pages/Sample'
import { Topics } from '@/pages/Topics'

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: '/', element: <Topics /> },
      { path: '/new', element: <NewTopic /> },
      { path: '/reports', element: <Navigate to="/" replace /> },
      { path: '/sample', element: <Sample /> },
      { path: '/results', element: <Results /> },
      { path: '/login', element: <Account key="login" mode="login" /> },
      { path: '/signup', element: <Account key="signup" mode="signup" /> },
      {
        element: <LoggedIn />,
        children: [
          { path: '/reports/:id', element: <RunPage /> },
        ],
      },
      { path: '*', element: <NotFound /> },
    ],
  },
])

export default function App() {
  return (
    <SessionProvider>
      <RouterProvider router={router} />
    </SessionProvider>
  )
}

/** Sends visitors to the login page and brings them back afterwards. */
function LoggedIn() {
  const { userId } = useSession()
  const { pathname } = useLocation()
  if (userId === undefined) return null
  if (userId === null) return <Navigate to="/login" replace state={{ from: pathname }} />
  return <Outlet />
}

function NotFound() {
  return (
    <div className="mx-auto max-w-6xl px-5 py-14 sm:px-8">
      <h1 className="mb-4 text-4xl">This page does not exist</h1>
      <Link className="underline underline-offset-4" to="/">
        Go to the start page
      </Link>
    </div>
  )
}
