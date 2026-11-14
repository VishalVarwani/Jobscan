import { Quote, Sparkles } from 'lucide-react'
import type { JobCard } from '../lib/api'
import { label, salary, timeAgo } from '../lib/format'
import { MatchRing, Monogram, TrackButton } from './ui'

/** Compact "why it ranked here" readout: the rank this posting got from each retriever. */
export function SignalTrace({ job }: { job: JobCard }) {
  const s = job.signals
  if (!s) return null
  const cells: [string, string, number | null][] = [
    ['SEM', 'Semantic: nearest passages by embedding', s.semantic_rank],
    ['DOC', 'Profile: nearest whole postings by embedding', s.profile_rank],
    ['KW', 'Keyword: weighted full-text rank', s.keyword_rank],
    ['TTL', 'Title: full-text rank on the title alone', s.title_rank],
  ]
  return (
    <span className="inline-flex items-center gap-2 font-mono text-[10.5px] text-muted">
      {cells.map(([name, title, rank]) => (
        <span key={name} title={`${title}${rank ? ` (#${rank})` : ' (not in top 80)'}`}>
          {name} <span className={rank ? 'text-ink-2' : ''}>{rank ? `#${rank}` : '–'}</span>
        </span>
      ))}
      {s.reranked && (
        <span className="inline-flex items-center gap-0.5 text-ink-2" title="Reordered by the LLM reranker">
          <Sparkles className="size-3" /> reranked
        </span>
      )}
    </span>
  )
}

export function JobRow({
  job,
  active = false,
  onOpen,
  showTrace = true,
}: {
  job: JobCard
  active?: boolean
  onOpen: (id: string) => void
  showTrace?: boolean
}) {
  const pay = salary(job)
  const have = new Set(job.match?.matched_skills.map((s) => s.toLowerCase()))
  const facts = [
    job.workplace !== 'unknown' && label(job.workplace),
    job.seniority !== 'unknown' && label(job.seniority),
    job.employment_type !== 'full_time' && job.employment_type !== 'unknown' && label(job.employment_type),
    pay,
  ].filter(Boolean) as string[]

  return (
    <article
      role="button"
      tabIndex={0}
      aria-current={active}
      onClick={() => onOpen(job.id)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onOpen(job.id)
        }
      }}
      className={`group relative cursor-pointer overflow-hidden rounded-[14px] border bg-surface p-4 transition-[border-color,box-shadow] ${
        active ? 'border-ink shadow-card' : 'border-line hover:border-line-strong'
      }`}
    >
      <div className="flex gap-3.5">
        <Monogram job={job} />
        <div className="min-w-0 flex-1">
          <div className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <h3 className="text-[15.5px] leading-snug font-semibold text-pretty">{job.title}</h3>
              <p className="mt-0.5 truncate text-[13.5px] text-ink-2">
                {job.company}
                {job.location && <span className="text-muted"> · {job.location}</span>}
                {job.other_locations?.length > 0 && (
                  <span className="text-muted" title={`Also open in: ${job.other_locations.join(' · ')}`}>
                    {' '}
                    +{job.other_locations.length} more
                  </span>
                )}
              </p>
            </div>
            {job.match && <MatchRing score={job.match.score} />}
          </div>

          <div className="mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px] text-ink-2">
            {facts.map((fact, index) => (
              <span key={fact} className="flex items-center gap-2">
                {index > 0 && <span className="text-line-strong">/</span>}
                {fact}
              </span>
            ))}
            {job.german_required && <span className="chip h-5! border-warn/40 bg-warn-bg text-warn">German required</span>}
            {job.visa_sponsorship === 'yes' && <span className="chip h-5! border-good/40 bg-good-bg text-good">Visa support</span>}
          </div>

          {(job.reason || job.evidence) && (
            <p className="mt-2.5 flex gap-1.5 text-[13px] leading-relaxed text-ink-2">
              {job.reason ? (
                <Sparkles className="mt-1 size-3.5 shrink-0 text-muted" />
              ) : (
                <Quote className="mt-1 size-3.5 shrink-0 text-muted" />
              )}
              <span className="line-clamp-2 min-w-0 break-words">{job.reason ?? job.evidence}</span>
            </p>
          )}

          {job.skills.length > 0 && (
            <div className="mt-2.5 flex flex-wrap gap-1">
              {job.skills.slice(0, 7).map((skill) => (
                <span key={skill} className={`chip ${have.has(skill.toLowerCase()) ? 'chip-have' : ''}`}>
                  {skill}
                </span>
              ))}
              {job.skills.length > 7 && <span className="chip border-transparent bg-transparent text-muted">+{job.skills.length - 7}</span>}
            </div>
          )}

          <div className="mt-3 flex items-center justify-between gap-3">
            <span className="flex min-w-0 items-center gap-3 text-[11.5px] text-muted">
              <span className="truncate">
                {timeAgo(job.posted_at)}
                {job.posted_at && ' · '}via {label(job.source)}
              </span>
              {showTrace && <span className="hidden sm:inline"><SignalTrace job={job} /></span>}
            </span>
            <TrackButton job={job} compact />
          </div>
        </div>
      </div>
    </article>
  )
}

export function JobRowSkeleton() {
  return (
    <div className="rounded-[14px] border border-line bg-surface p-4">
      <div className="flex gap-3.5">
        <div className="skeleton size-10 rounded-[10px]!" />
        <div className="flex-1 space-y-2.5">
          <div className="skeleton h-4 w-3/5" />
          <div className="skeleton h-3 w-2/5" />
          <div className="skeleton h-3 w-full" />
          <div className="flex gap-1.5">
            <div className="skeleton h-5 w-16 rounded-full!" />
            <div className="skeleton h-5 w-20 rounded-full!" />
            <div className="skeleton h-5 w-14 rounded-full!" />
          </div>
        </div>
      </div>
    </div>
  )
}
