import { useMutation, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { Wordmark } from '../components/Shell'
import { ErrorNote, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { useMe } from '../lib/hooks'

export default function Auth({ mode }: { mode: 'login' | 'signup' }) {
  const me = useMe()
  const client = useQueryClient()
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const signup = mode === 'signup'

  const submit = useMutation({
    mutationFn: () => (signup ? api.signup({ name, email, password }) : api.login({ email, password })),
    onSuccess: async (user) => {
      client.setQueryData(['me'], user)
      await client.invalidateQueries()
      navigate(user.has_resume ? '/' : '/resume')
    },
  })

  if (me.data) return <Navigate to="/" replace />

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    submit.mutate()
  }

  return (
    <div className="grid min-h-dvh lg:grid-cols-2">
      <div className="flex flex-col px-6 py-8 sm:px-12">
        <Wordmark />
        <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-10">
          <h1 className="display text-[40px]">{signup ? 'Create your account' : 'Welcome back'}</h1>
          <p className="mt-2 text-[14.5px] text-ink-2">
            {signup
              ? 'Save jobs, upload a résumé and get matches scored against your experience.'
              : 'Sign in to your tracker, résumé and copilot.'}
          </p>

          <form onSubmit={onSubmit} className="mt-7 space-y-3.5">
            {signup && (
              <label className="block text-[13px] font-medium">
                Name
                <input className="input mt-1" value={name} onChange={(event) => setName(event.target.value)} autoComplete="name" maxLength={120} />
              </label>
            )}
            <label className="block text-[13px] font-medium">
              Email
              <input className="input mt-1" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="email" />
            </label>
            <label className="block text-[13px] font-medium">
              Password
              <input
                className="input mt-1"
                type="password"
                required
                minLength={signup ? 8 : 1}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete={signup ? 'new-password' : 'current-password'}
              />
              {signup && <span className="mt-1 block text-[12px] font-normal text-muted">At least 8 characters.</span>}
            </label>
            {submit.isError && <ErrorNote error={submit.error} />}
            <button className="btn btn-primary h-11! w-full text-[14.5px]!" disabled={submit.isPending}>
              {submit.isPending && <Spinner />}
              {signup ? 'Create account' : 'Sign in'}
            </button>
          </form>

          <p className="mt-5 text-[13.5px] text-ink-2">
            {signup ? 'Already have an account? ' : 'New here? '}
            <Link to={signup ? '/login' : '/signup'} className="font-semibold text-ink underline underline-offset-2">
              {signup ? 'Sign in' : 'Create an account'}
            </Link>
          </p>
          <p className="mt-2 text-[13.5px] text-ink-2">
            <Link to="/" className="underline underline-offset-2">
              Keep browsing without an account
            </Link>
          </p>
        </div>
      </div>

      <aside className="hidden flex-col justify-between bg-ink p-12 text-paper lg:flex">
        <p className="eyebrow text-paper/60!">How it works</p>
        <ol className="space-y-9">
          {[
            ['Describe it', 'Type the job you want the way you would say it. The engine turns it into a semantic query plus filters.'],
            ['See why', 'Every result shows the passage that matched and where each retriever ranked it.'],
            ['Go deeper', 'Fit analysis, a tailored cover letter and interview prep, all grounded in your résumé.'],
          ].map(([title, body], index) => (
            <li key={title} className="flex gap-5">
              <span className="font-serif text-[44px] leading-none text-accent">{index + 1}</span>
              <span>
                <span className="block font-serif text-[27px] leading-tight">{title}</span>
                <span className="mt-1 block max-w-sm text-[14.5px] text-paper/70">{body}</span>
              </span>
            </li>
          ))}
        </ol>
        <p className="text-[12.5px] text-paper/50">Passwords are hashed with Argon2id. Sessions use httpOnly cookies.</p>
      </aside>
    </div>
  )
}
