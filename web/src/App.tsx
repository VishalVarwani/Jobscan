import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, Suspense } from 'react'
import { BrowserRouter, Outlet, Route, Routes } from 'react-router-dom'
import { Shell } from './components/Shell'
import { Empty, Spinner } from './components/ui'
import { ApiError } from './lib/api'
import Auth from './pages/Auth'
import Discover from './pages/Discover'

const Copilot = lazy(() => import('./pages/Copilot'))
const Resume = lazy(() => import('./pages/Resume'))
const Tracker = lazy(() => import('./pages/Tracker'))
const Insights = lazy(() => import('./pages/Insights'))

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      // Retrying a 4xx never helps; retry transient failures once.
      retry: (failures, error) => !(error instanceof ApiError && error.status < 500) && failures < 1,
    },
  },
})

function Layout() {
  return (
    <Shell>
      <Suspense fallback={<div className="grid place-items-center py-32"><Spinner /></div>}>
        <Outlet />
      </Suspense>
    </Shell>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Auth mode="login" />} />
          <Route path="/signup" element={<Auth mode="signup" />} />
          <Route element={<Layout />}>
            <Route index element={<Discover />} />
            <Route path="copilot" element={<Copilot />} />
            <Route path="resume" element={<Resume />} />
            <Route path="tracker" element={<Tracker />} />
            <Route path="insights" element={<Insights />} />
            <Route path="*" element={<Empty title="Page not found">That address does not lead anywhere.</Empty>} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
