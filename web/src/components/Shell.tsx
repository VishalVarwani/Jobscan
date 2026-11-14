import { useQueryClient } from '@tanstack/react-query'
import { BarChart3, FileText, KanbanSquare, LogOut, MessagesSquare, Moon, Search, Sun } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, NavLink, useNavigate } from 'react-router-dom'
import { api } from '../lib/api'
import { useMe, useMeta, useTheme } from '../lib/hooks'

const NAV = [
  { to: '/', label: 'Discover', icon: Search, end: true },
  { to: '/copilot', label: 'Copilot', icon: MessagesSquare },
  { to: '/resume', label: 'Résumé', icon: FileText },
  { to: '/tracker', label: 'Tracker', icon: KanbanSquare },
  { to: '/insights', label: 'Insights', icon: BarChart3 },
]

export function Wordmark() {
  return (
    <Link to="/" className="flex items-center gap-2" aria-label="JobMate home">
      <span className="grid size-8 place-items-center rounded-[9px] bg-[#16140f] font-serif text-[21px] leading-none text-accent">
        J
      </span>
      <span className="font-serif text-[23px] leading-none tracking-tight">
        JobMate<span className="text-muted">.</span>
      </span>
    </Link>
  )
}

function ModeBadge() {
  const meta = useMeta()
  if (!meta.data) return null
  const { ai_enabled, chat_model, embedding_model } = meta.data
  return (
    <div className="rounded-xl border border-line bg-surface p-3 text-[12px] leading-snug">
      <div className="flex items-center gap-1.5 font-semibold">
        <span className={`size-1.5 rounded-full ${ai_enabled ? 'bg-good' : 'bg-warn'}`} />
        {ai_enabled ? 'AI online' : 'Offline mode'}
      </div>
      <p className="mt-1 font-mono text-[10.5px] break-all text-muted">
        {ai_enabled ? `${chat_model} · ${embedding_model}` : 'local embedder · rule-based parsing'}
      </p>
      {!ai_enabled && <p className="mt-1.5 text-muted">Set OPENAI_API_KEY to switch on the models.</p>}
    </div>
  )
}

export function Shell({ children }: { children: ReactNode }) {
  const me = useMe()
  const [theme, toggleTheme] = useTheme()
  const client = useQueryClient()
  const navigate = useNavigate()

  const logout = async () => {
    await api.logout()
    client.clear()
    navigate('/')
  }

  return (
    <div className="min-h-dvh lg:pl-[232px]">
      {/* Desktop rail */}
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-[232px] flex-col border-r border-line bg-paper px-4 py-5 lg:flex">
        <Wordmark />
        <nav className="mt-8 flex flex-col gap-0.5" aria-label="Main">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                `flex h-9 items-center gap-2.5 rounded-[9px] px-2.5 text-[14px] transition-colors ${
                  isActive ? 'bg-ink font-semibold text-paper' : 'text-ink-2 hover:bg-sunken hover:text-ink'
                }`
              }
            >
              <Icon className="size-4" strokeWidth={2} />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="mt-auto flex flex-col gap-3">
          <ModeBadge />
          <div className="flex items-center gap-2">
            {me.data ? (
              <>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[13px] font-semibold">{me.data.name}</p>
                  <p className="truncate text-[11.5px] text-muted">{me.data.email}</p>
                </div>
                <button className="btn btn-ghost btn-sm px-1.5!" onClick={logout} title="Sign out">
                  <LogOut className="size-4" />
                </button>
              </>
            ) : (
              <Link to="/login" className="btn btn-primary flex-1">
                Sign in
              </Link>
            )}
            <button
              className="btn btn-ghost btn-sm px-1.5!"
              onClick={toggleTheme}
              title={theme === 'dark' ? 'Switch to light' : 'Switch to dark'}
            >
              {theme === 'dark' ? <Sun className="size-4" /> : <Moon className="size-4" />}
            </button>
          </div>
        </div>
      </aside>

      {/* Mobile top bar */}
      <header className="sticky top-0 z-30 flex h-13 items-center justify-between border-b border-line bg-paper/90 px-4 backdrop-blur lg:hidden">
        <Wordmark />
        <div className="flex items-center gap-1">
          <button className="btn btn-ghost btn-sm px-1.5!" onClick={toggleTheme} title="Toggle theme">
            {theme === 'dark' ? <Sun className="size-4" /> : <Moon className="size-4" />}
          </button>
          {me.data ? (
            <button className="btn btn-ghost btn-sm px-1.5!" onClick={logout} title="Sign out">
              <LogOut className="size-4" />
            </button>
          ) : (
            <Link to="/login" className="btn btn-primary btn-sm">
              Sign in
            </Link>
          )}
        </div>
      </header>

      <main className="pb-20 lg:pb-0">{children}</main>

      {/* Mobile tab bar */}
      <nav
        className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-paper/95 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:hidden"
        aria-label="Main"
      >
        {NAV.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              `flex h-14 flex-col items-center justify-center gap-0.5 text-[10.5px] ${isActive ? 'font-semibold text-ink' : 'text-muted'}`
            }
          >
            {({ isActive }) => (
              <>
                <span className={`grid h-6 w-10 place-items-center rounded-full ${isActive ? 'bg-accent text-accent-ink' : ''}`}>
                  <Icon className="size-4" />
                </span>
                {label}
              </>
            )}
          </NavLink>
        ))}
      </nav>
    </div>
  )
}
