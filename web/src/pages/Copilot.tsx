import { useQueryClient } from '@tanstack/react-query'
import { ArrowUp, Check, FileSearch, Search, Square, UserRound, Wrench } from 'lucide-react'
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { JobDrawer } from '../components/JobDrawer'
import { Monogram, RichText, Spinner } from '../components/ui'
import { ApiError, type JobCard, streamEvents } from '../lib/api'
import { useJobParam, useMe, useMeta, useResume } from '../lib/hooks'

interface ToolCall {
  id: string
  name: string
  args: Record<string, unknown>
  status: 'running' | 'done'
  summary?: string
}

interface Turn {
  role: 'user' | 'assistant'
  content: string
  tools: ToolCall[]
  jobs: Record<string, JobCard>
  streaming?: boolean
  error?: string
}

type CopilotEvent =
  | ({ type: 'tool' } & ToolCall)
  | { type: 'job'; job: JobCard }
  | { type: 'delta'; text: string }
  | { type: 'done'; mode: string }
  | { type: 'error'; message: string }

const STARTERS = [
  'Find remote data engineering roles that fit my résumé and tell me which to apply to first',
  'Which skills am I missing for senior ML engineer jobs?',
  'Compare the top three backend roles in Berlin that do not need German',
  'What should I say when asked why I want to move from analytics to engineering?',
]

const TOOL_ICON = { search_jobs: Search, get_job: FileSearch, get_profile: UserRound, analyze_fit: FileSearch, track_job: Check }
const TOOL_LABEL: Record<string, string> = {
  search_jobs: 'Searching the index',
  get_job: 'Reading the posting',
  get_profile: 'Reading your résumé',
  analyze_fit: 'Analysing fit',
  track_job: 'Updating your tracker',
}

const STORAGE = 'jobmate-copilot'

function loadTurns(): Turn[] {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORAGE) ?? '[]') as Turn[]
    return saved.map((turn) => ({ ...turn, streaming: false }))
  } catch {
    return []
  }
}

export default function Copilot() {
  const [turns, setTurns] = useState<Turn[]>(loadTurns)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const abort = useRef<AbortController | null>(null)
  const bottom = useRef<HTMLDivElement>(null)
  const textarea = useRef<HTMLTextAreaElement>(null)
  const [, openJob] = useJobParam()
  const meta = useMeta()
  const me = useMe()
  const resume = useResume()
  const client = useQueryClient()

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'end' })
    if (!busy) {
      try {
        sessionStorage.setItem(STORAGE, JSON.stringify(turns.slice(-20)))
      } catch {
        /* storage full or unavailable */
      }
    }
  }, [turns, busy])
  useEffect(() => () => abort.current?.abort(), [])

  const patchLast = (change: (turn: Turn) => Turn) =>
    setTurns((current) => current.map((turn, index) => (index === current.length - 1 ? change(turn) : turn)))

  const send = async (text: string) => {
    const content = text.trim()
    if (!content || busy) return
    const history = [...turns, { role: 'user' as const, content, tools: [], jobs: {} }]
    setTurns([...history, { role: 'assistant', content: '', tools: [], jobs: {}, streaming: true }])
    setDraft('')
    setBusy(true)
    const controller = new AbortController()
    abort.current = controller
    try {
      await streamEvents<CopilotEvent>(
        '/copilot/chat',
        { messages: history.filter((turn) => turn.content).map(({ role, content: body }) => ({ role, content: body })).slice(-16) },
        (event) => {
          if (event.type === 'delta') patchLast((turn) => ({ ...turn, content: turn.content + event.text }))
          else if (event.type === 'job') patchLast((turn) => ({ ...turn, jobs: { ...turn.jobs, [event.job.id]: event.job } }))
          else if (event.type === 'tool') {
            const { type: _type, ...call } = event
            patchLast((turn) => ({
              ...turn,
              tools: turn.tools.some((tool) => tool.id === call.id)
                ? turn.tools.map((tool) => (tool.id === call.id ? call : tool))
                : [...turn.tools, call],
            }))
            if (call.name === 'track_job' && call.status === 'done') void client.invalidateQueries({ queryKey: ['applications'] })
          } else if (event.type === 'error') patchLast((turn) => ({ ...turn, error: event.message }))
        },
        controller.signal,
      )
    } catch (caught) {
      if (!controller.signal.aborted) {
        const message = caught instanceof ApiError ? caught.message : 'The connection dropped. Please try again.'
        patchLast((turn) => ({ ...turn, error: message }))
      }
    } finally {
      patchLast((turn) => ({ ...turn, streaming: false }))
      setBusy(false)
      textarea.current?.focus()
    }
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    void send(draft)
  }
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void send(draft)
    }
  }
  const reset = () => {
    abort.current?.abort()
    setTurns([])
    sessionStorage.removeItem(STORAGE)
  }

  return (
    <div className="mx-auto flex h-[calc(100dvh-6.75rem)] max-w-3xl flex-col px-4 sm:px-6 lg:h-dvh">
      <div className="flex-1 overflow-y-auto pt-8 pb-4">
        {turns.length === 0 ? (
          <div className="rise pt-6 sm:pt-14">
            <p className="eyebrow mb-3">Copilot</p>
            <h1 className="display text-[40px] text-balance sm:text-[52px]">
              Ask it anything about <span className="mark">your search.</span>
            </h1>
            <p className="mt-4 max-w-xl text-[15.5px] text-ink-2">
              The copilot searches the live index, reads postings and your résumé, and answers with citations you can
              open. It only talks about jobs it actually retrieved.
            </p>
            {me.data && !resume.isPending && !resume.data && (
              <p className="mt-4 rounded-xl bg-sunken px-3.5 py-2.5 text-[13.5px] text-ink-2">
                <Link to="/resume" className="font-semibold underline underline-offset-2">Upload your résumé</Link> and the
                copilot can rank roles against your actual experience.
              </p>
            )}
            <div className="mt-8 grid gap-2 sm:grid-cols-2">
              {STARTERS.map((starter) => (
                <button
                  key={starter}
                  onClick={() => void send(starter)}
                  className="rounded-xl border border-line bg-surface p-3.5 text-left text-[14px] text-ink-2 transition-colors hover:border-ink hover:text-ink"
                >
                  {starter}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="space-y-7">
            {turns.map((turn, index) =>
              turn.role === 'user' ? (
                <div key={index} className="flex justify-end">
                  <p className="max-w-[85%] rounded-2xl rounded-br-md bg-ink px-4 py-2.5 text-[15px] whitespace-pre-wrap text-paper">
                    {turn.content}
                  </p>
                </div>
              ) : (
                <AssistantTurn key={index} turn={turn} onOpen={openJob} />
              ),
            )}
          </div>
        )}
        <div ref={bottom} />
      </div>

      <form onSubmit={onSubmit} className="pb-4">
        <div className="flex items-end gap-2 rounded-2xl border border-line-strong bg-surface p-2 pl-4 focus-within:border-ink focus-within:shadow-card">
          <textarea
            ref={textarea}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKeyDown}
            rows={1}
            maxLength={4000}
            placeholder="Ask about roles, your fit, or how to position yourself…"
            aria-label="Message the copilot"
            className="max-h-40 min-h-9 flex-1 resize-none bg-transparent py-1.5 text-[15px] outline-none [field-sizing:content] placeholder:text-muted"
          />
          {busy ? (
            <button type="button" className="btn btn-primary size-9 p-0!" onClick={() => abort.current?.abort()} aria-label="Stop">
              <Square className="size-3.5 fill-current" />
            </button>
          ) : (
            <button type="submit" className="btn btn-primary size-9 p-0!" disabled={!draft.trim()} aria-label="Send">
              <ArrowUp className="size-4" />
            </button>
          )}
        </div>
        <p className="mt-2 flex justify-between gap-3 text-[11.5px] text-muted">
          <span>
            {meta.data?.ai_enabled
              ? `${meta.data.chat_model} with tools over ${meta.data.jobs.toLocaleString()} postings`
              : 'Offline mode: retrieval-only answers. Add an OpenAI key for reasoning.'}
          </span>
          {turns.length > 0 && (
            <button type="button" className="underline underline-offset-2 hover:text-ink" onClick={reset}>
              New conversation
            </button>
          )}
        </p>
      </form>
      <JobDrawer />
    </div>
  )
}

function AssistantTurn({ turn, onOpen }: { turn: Turn; onOpen: (id: string) => void }) {
  // Number citations in order of first appearance, like footnotes.
  const order: string[] = []
  for (const match of turn.content.matchAll(/\[job:([a-f0-9]{6,16})\]/g)) {
    if (turn.jobs[match[1]] && !order.includes(match[1])) order.push(match[1])
  }
  const cited = order.map((id) => turn.jobs[id])
  const waiting = turn.streaming && !turn.content

  return (
    <div className="rise">
      {turn.tools.length > 0 && (
        <ul className="mb-3 space-y-1">
          {turn.tools.map((tool) => {
            const Icon = TOOL_ICON[tool.name as keyof typeof TOOL_ICON] ?? Wrench
            return (
              <li key={tool.id} className="flex items-center gap-2 font-mono text-[11.5px] text-muted">
                {tool.status === 'running' ? <Spinner className="size-3.5!" /> : <Icon className="size-3.5" />}
                <span className="text-ink-2">{TOOL_LABEL[tool.name] ?? tool.name}</span>
                {tool.args.query ? <span className="truncate">“{String(tool.args.query)}”</span> : null}
                {tool.status === 'done' && tool.summary && <span className="shrink-0">→ {tool.summary}</span>}
              </li>
            )
          })}
        </ul>
      )}

      {waiting && turn.tools.length === 0 && (
        <p className="flex items-center gap-2 text-[14px] text-muted">
          <Spinner /> Thinking…
        </p>
      )}

      {turn.content && (
        <RichText
          text={turn.content}
          className={`text-[15.5px] leading-relaxed [&_p]:text-ink! [&_ul]:text-ink! ${turn.streaming ? 'caret' : ''}`}
          renderCitation={(id, key) => {
            const number = order.indexOf(id) + 1
            if (!number) return null
            return (
              <button
                key={key}
                onClick={() => onOpen(id)}
                title={`${turn.jobs[id].title} · ${turn.jobs[id].company}`}
                className="mx-0.5 inline-grid h-[18px] min-w-[18px] -translate-y-px place-items-center rounded-[5px] bg-accent px-1 align-middle font-mono text-[10.5px] font-semibold text-accent-ink hover:outline hover:outline-ink"
              >
                {number}
              </button>
            )
          }}
        />
      )}

      {turn.error && <p className="mt-2 rounded-xl bg-bad-bg px-3.5 py-2.5 text-[13.5px] text-bad">{turn.error}</p>}

      {!turn.streaming && cited.length > 0 && (
        <div className="mt-4">
          <p className="eyebrow mb-2">Sources</p>
          <ul className="grid gap-2 sm:grid-cols-2">
            {cited.map((job, index) => (
              <li key={job.id}>
                <button
                  onClick={() => onOpen(job.id)}
                  className="flex w-full items-center gap-2.5 rounded-xl border border-line bg-surface p-2.5 text-left hover:border-ink"
                >
                  <span className="grid size-[18px] shrink-0 place-items-center rounded-[5px] bg-accent font-mono text-[10.5px] font-semibold text-accent-ink">
                    {index + 1}
                  </span>
                  <Monogram job={job} size={28} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13.5px] font-semibold">{job.title}</span>
                    <span className="block truncate text-[12px] text-muted">
                      {job.company}
                      {job.match && ` · ${job.match.score}% match`}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
