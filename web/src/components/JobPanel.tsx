import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowUpRight, Check, Copy, RefreshCw, Sparkles, TriangleAlert, X } from 'lucide-react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, type FitReport, type InterviewQuestion, type JobDetail, streamEvents } from '../lib/api'
import { label, salary, timeAgo } from '../lib/format'
import { useMe, useResume } from '../lib/hooks'
import { ErrorNote, MatchRing, Monogram, RichText, Spinner, TrackButton } from './ui'

type Tab = 'overview' | 'fit' | 'letter' | 'interview'
const TABS: [Tab, string][] = [
  ['overview', 'Overview'],
  ['fit', 'Fit analysis'],
  ['letter', 'Cover letter'],
  ['interview', 'Interview prep'],
]

export function JobPanel({
  jobId,
  onClose,
  onOpen,
}: {
  jobId: string
  onClose?: () => void
  onOpen: (id: string) => void
}) {
  // Callers render <JobPanel key={jobId}>, so tab and scroll position reset per posting.
  const [tab, setTab] = useState<Tab>('overview')
  const job = useQuery({ queryKey: ['job', jobId], queryFn: () => api.job(jobId) })

  if (job.isPending) return <PanelSkeleton onClose={onClose} />
  if (job.isError) {
    return (
      <div className="p-6">
        <ErrorNote error={job.error} retry={() => void job.refetch()} />
      </div>
    )
  }
  const data = job.data
  const pay = salary(data)

  return (
    <div className="h-full overflow-y-auto">
      <div className="sticky top-0 z-10 border-b border-line bg-surface/95 px-5 pt-5 backdrop-blur sm:px-7">
        <div className="flex items-start gap-3.5">
          <Monogram job={data} size={48} />
          <div className="min-w-0 flex-1">
            <h2 className="display text-[27px] text-balance sm:text-[31px]">{data.title}</h2>
            <p className="mt-1.5 text-[14px] text-ink-2">
              <span className="font-semibold text-ink">{data.company}</span>
              {data.location && ` · ${data.location}`}
            </p>
          </div>
          {onClose && (
            <button className="btn btn-ghost btn-sm -mt-1 -mr-2 px-1.5!" onClick={onClose} aria-label="Close">
              <X className="size-4.5" />
            </button>
          )}
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <a href={data.url} target="_blank" rel="noopener noreferrer" className="btn btn-primary">
            Apply on {label(data.source) === 'Sample data' ? 'site' : sourceHost(data.url)}
            <ArrowUpRight className="size-4" />
          </a>
          <TrackButton job={data} />
          {data.match && (
            <span className="ml-auto flex items-center gap-2 text-[12.5px] text-ink-2">
              <MatchRing score={data.match.score} size={38} />
              <span className="hidden leading-tight sm:block">
                match with
                <br />
                your résumé
              </span>
            </span>
          )}
        </div>

        <div className="-mb-px mt-4 flex gap-5 overflow-x-auto" role="tablist">
          {TABS.map(([key, name]) => (
            <button
              key={key}
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
              className={`border-b-2 pb-2.5 text-[13.5px] whitespace-nowrap transition-colors ${
                tab === key ? 'border-ink font-semibold text-ink' : 'border-transparent text-muted hover:text-ink'
              }`}
            >
              {name}
            </button>
          ))}
        </div>
      </div>

      <div className="px-5 py-6 sm:px-7">
        {tab === 'overview' && <Overview job={data} pay={pay} onOpen={onOpen} />}
        {tab === 'fit' && (
          <NeedsResume what="a fit analysis">
            <Fit jobId={data.id} />
          </NeedsResume>
        )}
        {tab === 'letter' && (
          <NeedsResume what="a tailored cover letter">
            <CoverLetter jobId={data.id} />
          </NeedsResume>
        )}
        {tab === 'interview' && (
          <NeedsResume what="interview prep">
            <Interview jobId={data.id} />
          </NeedsResume>
        )}
      </div>
    </div>
  )
}

function sourceHost(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return 'site'
  }
}

// ------------------------------------------------------------------- overview
function Overview({ job, pay, onOpen }: { job: JobDetail; pay: string | null; onOpen: (id: string) => void }) {
  const have = new Set(job.match?.matched_skills.map((s) => s.toLowerCase()))
  const years = job.facts.years_experience_min as number | null | undefined
  const facts: [string, ReactNode][] = [
    ['Workplace', label(job.workplace)],
    ['Level', label(job.seniority)],
    ['Type', label(job.employment_type)],
    ['Salary', pay ?? 'Not stated'],
    ['Experience', years ? `${years}+ years` : 'Not stated'],
    ['Posting language', label(job.lang)],
    ['German', job.german_required ? 'Required' : 'Not required'],
    ['Visa / relocation', job.visa_sponsorship === 'yes' ? 'Offered' : job.visa_sponsorship === 'no' ? 'Not offered' : 'Not stated'],
  ]
  const responsibilities = (job.facts.responsibilities as string[] | undefined) ?? []

  return (
    <div className="rise">
      {job.summary && <p className="text-[15.5px] leading-relaxed text-pretty">{job.summary}</p>}

      <dl className="mt-5 grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-line bg-line sm:grid-cols-4">
        {facts.map(([name, value]) => (
          <div key={name} className="bg-surface px-3 py-2.5">
            <dt className="eyebrow text-[10px]!">{name}</dt>
            <dd className="mt-0.5 text-[13.5px] font-medium">{value}</dd>
          </div>
        ))}
      </dl>

      {job.skills.length > 0 && (
        <section className="mt-6">
          <h3 className="eyebrow mb-2">
            Skills{job.match && <span className="normal-case"> · highlighted = on your résumé</span>}
          </h3>
          <div className="flex flex-wrap gap-1.5">
            {job.skills.map((skill) => (
              <span key={skill} className={`chip ${have.has(skill.toLowerCase()) ? 'chip-have' : ''}`}>
                {skill}
              </span>
            ))}
          </div>
        </section>
      )}

      {responsibilities.length > 0 && (
        <section className="mt-6">
          <h3 className="eyebrow mb-2">In short</h3>
          <ul className="space-y-1 text-[14px] text-ink-2">
            {responsibilities.map((item) => (
              <li key={item} className="flex gap-2">
                <span className="mt-2 size-1 shrink-0 rounded-full bg-ink" />
                {item}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="mt-7 border-t border-line pt-5">
        <h3 className="eyebrow mb-1">Full posting</h3>
        <RichText text={job.description} className="text-[14.5px] leading-relaxed" />
        <p className="mt-6 text-[12px] text-muted">
          Posted {timeAgo(job.posted_at) || 'recently'} · sourced from {label(job.source)} ·{' '}
          {job.enriched_by === 'rules' ? 'facts extracted by rules' : `facts extracted by ${job.enriched_by}`}
        </p>
      </section>

      {job.similar.length > 0 && (
        <section className="mt-7 border-t border-line pt-5">
          <h3 className="eyebrow mb-3">Similar roles</h3>
          <ul className="grid gap-2">
            {job.similar.map((other) => (
              <li key={other.id}>
                <button
                  onClick={() => onOpen(other.id)}
                  className="flex w-full items-center gap-3 rounded-xl border border-line px-3 py-2.5 text-left hover:border-ink"
                >
                  <Monogram job={other} size={32} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] font-semibold">{other.title}</span>
                    <span className="block truncate text-[12.5px] text-muted">
                      {other.company} · {other.location || label(other.workplace)}
                    </span>
                  </span>
                  {other.match && <MatchRing score={other.match.score} size={34} />}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

// ----------------------------------------------------------------- AI gating
function NeedsResume({ what, children }: { what: string; children: ReactNode }) {
  const me = useMe()
  const resume = useResume()
  if (!me.data) {
    return (
      <Gate title={`Sign in to get ${what}`} action={<Link to="/login" className="btn btn-primary">Sign in</Link>}>
        It compares this posting with your résumé, so it needs an account to keep that résumé private to you.
      </Gate>
    )
  }
  if (resume.isPending) return <Spinner />
  if (!resume.data) {
    return (
      <Gate title="Upload a résumé first" action={<Link to="/resume" className="btn btn-primary">Go to Résumé</Link>}>
        To produce {what}, JobMate needs your résumé to compare against the posting.
      </Gate>
    )
  }
  return <>{children}</>
}

function Gate({ title, action, children }: { title: string; action: ReactNode; children: ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-line-strong px-6 py-10 text-center">
      <h3 className="display text-[24px]">{title}</h3>
      <p className="mx-auto mt-2 mb-5 max-w-sm text-[14px] text-ink-2">{children}</p>
      {action}
    </div>
  )
}

const OFFLINE_NOTE = {
  fit: 'Offline mode: a rule-based estimate from skill overlap. Add an OpenAI key for a reasoned analysis.',
  letter: 'Offline mode: a fill-in template. Add an OpenAI key for a letter written from your résumé and this posting.',
  interview: 'Offline mode: generic questions built from the skills in this posting. Add an OpenAI key for tailored prep.',
}

function ModelNote({ model, kind }: { model: string; kind: keyof typeof OFFLINE_NOTE }) {
  const offline = model === 'rules' || model === 'offline'
  return (
    <p className={`flex items-start gap-1.5 text-[12px] ${offline ? 'text-warn' : 'text-muted'}`}>
      {offline ? <TriangleAlert className="mt-0.5 size-3.5 shrink-0" /> : <Sparkles className="mt-0.5 size-3.5 shrink-0" />}
      {offline
        ? OFFLINE_NOTE[kind]
        : `Generated by ${model} from your résumé and this posting. Check it against the facts before you rely on it.`}
    </p>
  )
}

// ------------------------------------------------------------------------ fit
const VERDICT: Record<FitReport['verdict'], string> = {
  strong: 'Strong match',
  good: 'Good match',
  stretch: 'A stretch',
  weak: 'Weak match',
}
const SEVERITY = {
  blocker: 'border-bad/40 bg-bad-bg text-bad',
  significant: 'border-warn/40 bg-warn-bg text-warn',
  minor: 'border-line bg-sunken text-ink-2',
}

function Fit({ jobId }: { jobId: string }) {
  const fit = useQuery({ queryKey: ['fit', jobId], queryFn: () => api.fit(jobId), staleTime: Infinity, retry: false })
  const refresh = useMutation({ mutationFn: () => api.fit(jobId, true), onSuccess: () => void fit.refetch() })

  if (fit.isPending) return <Working label="Comparing your résumé with this posting…" />
  if (fit.isError) return <ErrorNote error={fit.error} retry={() => void fit.refetch()} />
  const { report, model } = fit.data

  return (
    <div className="rise space-y-6">
      <div className="flex items-center gap-4">
        <MatchRing score={report.score} size={68} />
        <div className="min-w-0 flex-1">
          <p className="display text-[28px]">{VERDICT[report.verdict]}</p>
          <p className="mt-1 text-[14px] text-ink-2 text-pretty">{report.summary}</p>
        </div>
      </div>

      {report.strengths.length > 0 && (
        <section>
          <h3 className="eyebrow mb-2">What works in your favour</h3>
          <ul className="space-y-2">
            {report.strengths.map((item) => (
              <li key={item.point} className="flex gap-2.5 text-[14px]">
                <Check className="mt-0.5 size-4 shrink-0 text-good" />
                <span>
                  <span className="font-semibold">{item.point}</span>
                  <span className="block text-[13px] text-ink-2">{item.evidence}</span>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {report.gaps.length > 0 && (
        <section>
          <h3 className="eyebrow mb-2">Gaps to address</h3>
          <ul className="space-y-2">
            {report.gaps.map((gap) => (
              <li key={gap.requirement} className="rounded-xl border border-line p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[14px] font-semibold">{gap.requirement}</span>
                  <span className={`chip h-5! ${SEVERITY[gap.severity]}`}>{gap.severity}</span>
                </div>
                <p className="mt-1 text-[13px] text-ink-2">{gap.mitigation}</p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {report.talking_points.length > 0 && (
        <section>
          <h3 className="eyebrow mb-2">Lead with</h3>
          <ul className="space-y-1.5 text-[14px] text-ink-2">
            {report.talking_points.map((point) => (
              <li key={point} className="flex gap-2">
                <span className="mt-2 size-1 shrink-0 rounded-full bg-ink" />
                {point}
              </li>
            ))}
          </ul>
        </section>
      )}

      {report.keywords_to_add.length > 0 && (
        <section>
          <h3 className="eyebrow mb-2">Terms the posting uses that your résumé does not</h3>
          <div className="flex flex-wrap gap-1.5">
            {report.keywords_to_add.map((keyword) => (
              <span key={keyword} className="chip">
                {keyword}
              </span>
            ))}
          </div>
          <p className="mt-2 text-[12px] text-muted">Only add the ones you genuinely have experience with.</p>
        </section>
      )}

      <div className="flex items-start justify-between gap-4 border-t border-line pt-4">
        <ModelNote model={model} kind="fit" />
        <button className="btn btn-sm shrink-0" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
          {refresh.isPending ? <Spinner /> : <RefreshCw className="size-3.5" />} Re-run
        </button>
      </div>
    </div>
  )
}

function Working({ label: text }: { label: string }) {
  return (
    <div className="flex items-center gap-2.5 py-8 text-[14px] text-ink-2">
      <Spinner /> {text}
    </div>
  )
}

// --------------------------------------------------------------- cover letter
type LetterEvent = { type: 'delta'; text: string } | { type: 'done'; mode: string } | { type: 'error'; message: string }

function CoverLetter({ jobId }: { jobId: string }) {
  const [text, setText] = useState('')
  const [state, setState] = useState<'idle' | 'streaming' | 'done'>('idle')
  const [mode, setMode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [tone, setTone] = useState('')
  const [copied, setCopied] = useState(false)
  const abort = useRef<AbortController | null>(null)

  useEffect(() => () => abort.current?.abort(), [])

  const generate = async () => {
    abort.current?.abort()
    const controller = new AbortController()
    abort.current = controller
    setText('')
    setError(null)
    setState('streaming')
    try {
      await streamEvents<LetterEvent>(
        `/jobs/${jobId}/cover-letter`,
        { tone },
        (event) => {
          if (event.type === 'delta') setText((current) => current + event.text)
          else if (event.type === 'done') setMode(event.mode)
          else setError(event.message)
        },
        controller.signal,
      )
      setState('done')
    } catch (caught) {
      if (controller.signal.aborted) return
      setError(caught instanceof ApiError ? caught.message : 'The letter could not be generated.')
      setState('idle')
    }
  }

  const copy = async () => {
    await navigator.clipboard.writeText(text)
    setCopied(true)
    setTimeout(() => setCopied(false), 1600)
  }

  return (
    <div className="rise space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select className="input h-9! w-auto! text-[13px]!" value={tone} onChange={(event) => setTone(event.target.value)} aria-label="Tone">
          <option value="">Default tone</option>
          <option value="warm and personable">Warm</option>
          <option value="direct and concise">Direct</option>
          <option value="formal">Formal</option>
        </select>
        <button className="btn btn-primary" onClick={generate} disabled={state === 'streaming'}>
          {state === 'streaming' ? <Spinner /> : <Sparkles className="size-4" />}
          {text ? 'Regenerate' : 'Write cover letter'}
        </button>
        {state === 'done' && text && (
          <button className="btn" onClick={copy}>
            {copied ? <Check className="size-4" /> : <Copy className="size-4" />}
            {copied ? 'Copied' : 'Copy'}
          </button>
        )}
      </div>

      {error && <ErrorNote error={new Error(error)} />}

      {text ? (
        <>
          <div
            className={`rounded-2xl border border-line bg-paper p-5 font-serif text-[17px] leading-[1.6] whitespace-pre-wrap sm:p-7 ${state === 'streaming' ? 'caret' : ''}`}
          >
            {text}
          </div>
          {state === 'done' && <ModelNote model={mode} kind="letter" />}
        </>
      ) : (
        state === 'idle' && (
          <p className="text-[14px] text-ink-2">
            Drafts a 250-word letter for this role using only facts from your résumé. It will not invent experience you
            do not have: where you lack a requirement, it leans on the closest thing you have done.
          </p>
        )
      )}
    </div>
  )
}

// ------------------------------------------------------------------ interview
function Interview({ jobId }: { jobId: string }) {
  const prep = useQuery({
    queryKey: ['interview', jobId],
    queryFn: () => api.interviewPrep(jobId),
    staleTime: Infinity,
    retry: false,
  })
  if (prep.isPending) return <Working label="Preparing likely questions for this role…" />
  if (prep.isError) return <ErrorNote error={prep.error} retry={() => void prep.refetch()} />
  return (
    <div className="rise space-y-3">
      {prep.data.prep.questions.map((question, index) => (
        <Question key={question.question} question={question} index={index + 1} />
      ))}
      <div className="pt-2">
        <ModelNote model={prep.data.model} kind="interview" />
      </div>
    </div>
  )
}

function Question({ question, index }: { question: InterviewQuestion; index: number }) {
  return (
    <details className="group rounded-xl border border-line open:border-line-strong">
      <summary className="flex list-none items-start gap-3 p-3.5 [&::-webkit-details-marker]:hidden">
        <span className="mt-0.5 font-mono text-[11px] text-muted tabular-nums">{String(index).padStart(2, '0')}</span>
        <span className="flex-1 text-[14.5px] font-semibold text-pretty">{question.question}</span>
        <span className="chip h-5! shrink-0">{question.category}</span>
      </summary>
      <div className="space-y-3 border-t border-line px-3.5 py-3 pl-10 text-[13.5px]">
        <div>
          <p className="eyebrow mb-0.5">Why they ask</p>
          <p className="text-ink-2">{question.why_asked}</p>
        </div>
        <div>
          <p className="eyebrow mb-0.5">Your angle</p>
          <p className="text-ink-2">{question.your_angle}</p>
        </div>
      </div>
    </details>
  )
}

function PanelSkeleton({ onClose }: { onClose?: () => void }) {
  return (
    <div className="p-5 sm:p-7" aria-busy>
      <div className="flex gap-3.5">
        <div className="skeleton size-12 rounded-[10px]!" />
        <div className="flex-1 space-y-2.5">
          <div className="skeleton h-7 w-4/5" />
          <div className="skeleton h-4 w-2/5" />
        </div>
        {onClose && (
          <button className="btn btn-ghost btn-sm px-1.5!" onClick={onClose} aria-label="Close">
            <X className="size-4.5" />
          </button>
        )}
      </div>
      <div className="mt-8 space-y-3">
        {[92, 100, 85, 96, 70].map((width) => (
          <div key={width} className="skeleton h-3.5" style={{ width: `${width}%` }} />
        ))}
      </div>
      <span className="sr-only">Loading posting…</span>
    </div>
  )
}
