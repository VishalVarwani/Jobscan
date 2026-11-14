import { Bookmark, BookmarkCheck, ChevronDown, Loader2 } from 'lucide-react'
import { Fragment, type ReactNode, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { type JobCard, type Stage, STAGES } from '../lib/api'
import { label, monogramHue } from '../lib/format'
import { useMe, useTrack } from '../lib/hooks'

export function Spinner({ className = '' }: { className?: string }) {
  return <Loader2 className={`size-4 animate-spin ${className}`} aria-label="Loading" />
}

/** Company logo with a deterministic monogram fallback. */
export function Monogram({ job, size = 40 }: { job: Pick<JobCard, 'company' | 'company_logo'>; size?: number }) {
  const [broken, setBroken] = useState(false)
  const name = job.company || '?'
  const style = { width: size, height: size }
  if (job.company_logo && !broken) {
    return (
      <img
        src={job.company_logo}
        alt=""
        loading="lazy"
        referrerPolicy="no-referrer"
        onError={() => setBroken(true)}
        style={style}
        className="shrink-0 rounded-[10px] border border-line bg-white object-contain"
      />
    )
  }
  const hue = monogramHue(name)
  return (
    <span
      aria-hidden
      style={{ ...style, background: `oklch(0.9 0.045 ${hue})`, color: `oklch(0.32 0.07 ${hue})`, fontSize: size * 0.4 }}
      className="grid shrink-0 place-items-center rounded-[10px] font-serif leading-none"
    >
      {name.trim().charAt(0).toUpperCase()}
    </span>
  )
}

/** Match score as a ring. Strong matches get the highlighter fill. */
export function MatchRing({ score, size = 44 }: { score: number; size?: number }) {
  const radius = (size - 6) / 2
  const circumference = 2 * Math.PI * radius
  const strong = score >= 70
  return (
    <span
      className="relative grid shrink-0 place-items-center rounded-full"
      style={{ width: size, height: size, background: strong ? 'var(--accent)' : 'transparent' }}
      title={`${score}% match with your résumé`}
    >
      <svg width={size} height={size} className="absolute inset-0 -rotate-90" aria-hidden>
        <circle cx={size / 2} cy={size / 2} r={radius} fill="none" stroke="var(--line)" strokeWidth={3} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke={strong ? 'var(--accent-ink)' : 'var(--ink)'}
          strokeWidth={3}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={circumference * (1 - score / 100)}
        />
      </svg>
      <span
        className="relative font-mono font-semibold tabular-nums"
        style={{ fontSize: size * 0.3, color: strong ? 'var(--accent-ink)' : 'var(--ink)' }}
      >
        {score}
      </span>
      <span className="sr-only">percent match</span>
    </span>
  )
}

/** Save button that turns into a stage picker once the job is tracked. */
export function TrackButton({ job, compact = false }: { job: Pick<JobCard, 'id' | 'stage'>; compact?: boolean }) {
  const me = useMe()
  const track = useTrack()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  // Optimistic: reflect the click immediately. The override remembers which server value it
  // was made against, so it expires by itself as soon as fresh data arrives.
  const [local, setLocal] = useState<{ from: Stage | null; to: Stage | null } | null>(null)
  const stage = local && local.from === job.stage ? local.to : job.stage

  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node)) setOpen(false)
    }
    const key = (event: KeyboardEvent) => event.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', key)
    }
  }, [open])

  if (!me.data) {
    return (
      <Link
        to="/login"
        onClick={(event) => event.stopPropagation()}
        className={`btn ${compact ? 'btn-sm btn-ghost px-1.5!' : ''}`}
        title="Sign in to save jobs"
      >
        <Bookmark className="size-4" />
        {!compact && 'Save'}
      </Link>
    )
  }

  const set = (next: Stage | null) => {
    setLocal({ from: job.stage, to: next })
    setOpen(false)
    track.mutate({ jobId: job.id, stage: next }, { onError: () => setLocal(null) })
  }

  if (!stage) {
    return (
      <button
        className={`btn ${compact ? 'btn-sm btn-ghost px-1.5!' : ''}`}
        onClick={(event) => {
          event.stopPropagation()
          set('saved')
        }}
        title="Save to tracker"
      >
        <Bookmark className="size-4" />
        {!compact && 'Save'}
      </button>
    )
  }

  return (
    <div ref={ref} className="relative" onClick={(event) => event.stopPropagation()}>
      <button
        className={`btn ${compact ? 'btn-sm' : ''} btn-accent`}
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <BookmarkCheck className="size-4" />
        {label(stage)}
        <ChevronDown className="size-3.5" />
      </button>
      {open && (
        <div role="menu" className="card absolute right-0 z-30 mt-1.5 w-44 p-1 shadow-card">
          {STAGES.map((option) => (
            <button
              key={option}
              role="menuitem"
              onClick={() => set(option)}
              className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-[13px] hover:bg-sunken ${option === stage ? 'font-semibold' : ''}`}
            >
              {label(option)}
              {option === stage && <span className="size-1.5 rounded-full bg-ink" />}
            </button>
          ))}
          <div className="my-1 border-t border-line" />
          <button
            role="menuitem"
            onClick={() => set(null)}
            className="w-full rounded-lg px-2.5 py-1.5 text-left text-[13px] text-bad hover:bg-bad-bg"
          >
            Remove from tracker
          </button>
        </div>
      )}
    </div>
  )
}

export function Empty({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center px-6 py-14 text-center">
      {icon && <div className="mb-4 grid size-12 place-items-center rounded-2xl bg-sunken text-ink-2">{icon}</div>}
      <h3 className="display text-[26px]">{title}</h3>
      {children && <div className="mt-2 text-[14px] text-ink-2">{children}</div>}
    </div>
  )
}

export function ErrorNote({ error, retry }: { error: unknown; retry?: () => void }) {
  const message = error instanceof Error ? error.message : 'Something went wrong.'
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-bad/30 bg-bad-bg px-3.5 py-2.5 text-[13.5px] text-bad">
      <span>{message}</span>
      {retry && (
        <button className="btn btn-sm" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  )
}

export function PageHeader({ eyebrow, title, children }: { eyebrow: string; title: ReactNode; children?: ReactNode }) {
  return (
    <header className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div>
        <p className="eyebrow mb-2">{eyebrow}</p>
        <h1 className="display text-[38px] sm:text-[46px]">{title}</h1>
      </div>
      {children}
    </header>
  )
}

/**
 * Renders the lightweight markdown the API produces (`## heading`, `- bullet`, **bold**,
 * `code`) as React nodes. Postings and model output are untrusted, so nothing is ever
 * injected as HTML. `[job:ID]` markers become citation chips via `renderCitation`.
 */
export function RichText({
  text,
  renderCitation,
  className = '',
}: {
  text: string
  renderCitation?: (id: string, key: string) => ReactNode
  className?: string
}) {
  const blocks: ReactNode[] = []
  let bullets: string[] = []
  let paragraph: string[] = []
  const flush = () => {
    if (paragraph.length) {
      blocks.push(<p key={blocks.length}>{inline(paragraph.join(' '), renderCitation)}</p>)
      paragraph = []
    }
    if (bullets.length) {
      blocks.push(
        <ul key={blocks.length}>
          {bullets.map((item, index) => (
            <li key={index}>{inline(item, renderCitation)}</li>
          ))}
        </ul>,
      )
      bullets = []
    }
  }
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (!line) flush()
    else if (/^#{1,4}\s/.test(line)) {
      flush()
      blocks.push(<h3 key={blocks.length}>{inline(line.replace(/^#{1,4}\s+/, ''), renderCitation)}</h3>)
    } else if (/^([-*•]|\d+[.)])\s+/.test(line)) {
      if (paragraph.length) flush()
      bullets.push(line.replace(/^([-*•]|\d+[.)])\s+/, ''))
    } else {
      if (bullets.length) flush()
      paragraph.push(line)
    }
  }
  flush()
  return <div className={`prose-job ${className}`}>{blocks}</div>
}

function inline(text: string, renderCitation?: (id: string, key: string) => ReactNode): ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[job:[a-f0-9]{6,16}\])/g)
  return parts.map((part, index) => {
    if (part.startsWith('**') && part.endsWith('**')) return <strong key={index}>{part.slice(2, -2)}</strong>
    if (part.startsWith('`') && part.endsWith('`')) return <code key={index}>{part.slice(1, -1)}</code>
    const cite = /^\[job:([a-f0-9]{6,16})\]$/.exec(part)
    if (cite) return renderCitation ? renderCitation(cite[1], String(index)) : null
    return <Fragment key={index}>{part}</Fragment>
  })
}
