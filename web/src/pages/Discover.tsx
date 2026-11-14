import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ArrowRight, Check, ChevronDown, Search, SearchX, Sparkles, X } from 'lucide-react'
import { type FormEvent, type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { JobDrawer } from '../components/JobDrawer'
import { JobPanel } from '../components/JobPanel'
import { JobRow, JobRowSkeleton } from '../components/JobRow'
import { Empty, ErrorNote } from '../components/ui'
import {
  api,
  EMPTY_FILTERS,
  type Employment,
  type SearchFilters,
  type SearchResponse,
  type Seniority,
  type Sort,
  type Workplace,
} from '../lib/api'
import { compactNumber, label } from '../lib/format'
import { useJobParam, useMe, useMediaQuery, useMeta, useResume } from '../lib/hooks'

const EXAMPLES = [
  'Remote data engineer roles with Spark and Airflow',
  'English-speaking backend jobs in Berlin, no German needed',
  'Junior machine learning engineer working with LLMs',
  'Werkstudent Python in München',
  'Product manager for AI features, hybrid',
]

const csv = <T extends string>(value: string | null): T[] => (value ? (value.split(',').filter(Boolean) as T[]) : [])

/** All search state lives in the URL, so a search is shareable and the back button works. */
function useSearchState() {
  const [params, setParams] = useSearchParams()
  const state = useMemo(() => {
    const filters: SearchFilters = {
      ...EMPTY_FILTERS,
      workplace: csv<Workplace>(params.get('wp')),
      seniority: csv<Seniority>(params.get('lvl')),
      employment_type: csv<Employment>(params.get('type')),
      sources: csv(params.get('src')),
      english_only: params.get('en') === '1' ? true : null,
      has_salary: params.get('pay') === '1' ? true : null,
      max_age_days: params.get('age') ? Number(params.get('age')) : null,
    }
    return {
      query: params.get('q') ?? '',
      sort: (params.get('sort') as Sort) ?? 'relevance',
      rerank: params.get('rerank') === '1',
      ignore: csv(params.get('ign')),
      filters,
    }
  }, [params])

  const update = (changes: Record<string, string | null>, options?: { resetJob?: boolean }) => {
    setParams((current) => {
      const next = new URLSearchParams(current)
      for (const [key, value] of Object.entries(changes)) {
        if (value === null || value === '') next.delete(key)
        else next.set(key, value)
      }
      if (options?.resetJob !== false) next.delete('job')
      return next
    })
  }
  return { ...state, update }
}

export default function Discover() {
  const search = useSearchState()
  const meta = useMeta()
  const me = useMe()
  const resume = useResume()
  const wide = useMediaQuery('(min-width: 1280px)')
  const [jobParam, openJob] = useJobParam()
  const { query, filters, sort, rerank, ignore } = search
  // "Show more" belongs to one search: a new query or filter starts again at 20 results.
  const searchKey = JSON.stringify([query, filters, sort, rerank, ignore])
  const [more, setMore] = useState({ key: searchKey, limit: 20 })
  const limit = more.key === searchKey ? more.limit : 20

  const filterCount =
    filters.workplace.length +
    filters.seniority.length +
    filters.employment_type.length +
    filters.sources.length +
    (filters.english_only ? 1 : 0) +
    (filters.has_salary ? 1 : 0) +
    (filters.max_age_days ? 1 : 0)
  const landing = !query && filterCount === 0

  const results = useQuery({
    queryKey: ['search', query, filters, sort, rerank, ignore, limit, me.data?.id ?? null, resume.data?.id ?? null],
    queryFn: () => api.search({ query, filters, sort, rerank, limit, ignore_inferred: ignore }),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })
  const data = results.data
  const activeId = jobParam ?? (wide && !landing ? data?.results[0]?.id : undefined) ?? null

  return (
    <div className={landing ? '' : 'xl:flex xl:h-dvh xl:flex-col'}>
      {landing ? (
        <Hero onSearch={(q) => search.update({ q })} stats={meta.data} />
      ) : (
        <div className="sticky top-13 z-20 border-b border-line bg-paper/95 px-4 py-3 backdrop-blur sm:px-6 lg:top-0">
          <SearchBox key={query} initial={query} onSearch={(q) => search.update({ q, ign: null })} compact />
        </div>
      )}

      <div className={landing ? 'mx-auto max-w-3xl px-4 pb-16 sm:px-6' : 'min-h-0 flex-1 xl:flex'}>
        <section
          className={
            landing
              ? ''
              : 'px-4 pt-4 pb-10 sm:px-6 xl:w-[min(46%,600px)] xl:shrink-0 xl:overflow-y-auto xl:border-r xl:border-line'
          }
        >
          {landing ? (
            <div className="mb-4 flex items-end justify-between">
              <h2 className="display text-[28px]">Fresh postings</h2>
              <Filters search={search} resume={!!resume.data} aiEnabled={!!meta.data?.ai_enabled} minimal />
            </div>
          ) : (
            <>
              <Filters search={search} resume={!!resume.data} aiEnabled={!!meta.data?.ai_enabled} />
              {data && <Understood data={data} search={search} />}
            </>
          )}

          {results.isError && <ErrorNote error={results.error} retry={() => void results.refetch()} />}

          <div className={`grid gap-2.5 transition-opacity ${results.isPlaceholderData ? 'opacity-55' : ''}`}>
            {results.isPending && Array.from({ length: 6 }, (_, index) => <JobRowSkeleton key={index} />)}
            {data?.results.map((job) => (
              <JobRow key={job.id} job={job} active={wide && !landing && job.id === activeId} onOpen={openJob} showTrace={!!query} />
            ))}
          </div>

          {data && data.results.length === 0 && (
            <Empty title="Nothing matched" icon={<SearchX className="size-5" />}>
              Try fewer filters or describe the role differently. The index currently holds{' '}
              {meta.data ? compactNumber(meta.data.jobs) : 'a few hundred'} postings.
            </Empty>
          )}

          {data && data.results.length < Math.min(data.total, 50) && (
            <div className="mt-5 text-center">
              <button className="btn" onClick={() => setMore({ key: searchKey, limit: Math.min(limit + 15, 50) })} disabled={results.isFetching}>
                Show more
              </button>
            </div>
          )}
        </section>

        {wide && !landing && (
          <aside className="min-w-0 flex-1 bg-surface">
            {activeId ? (
              <JobPanel key={activeId} jobId={activeId} onOpen={openJob} />
            ) : (
              !results.isPending && (
                <div className="grid h-full place-items-center text-[14px] text-muted">Select a posting to read it here.</div>
              )
            )}
          </aside>
        )}
      </div>

      {(!wide || landing) && <JobDrawer />}
    </div>
  )
}

// ----------------------------------------------------------------------- hero
function Hero({ onSearch, stats }: { onSearch: (query: string) => void; stats?: { jobs: number; companies: number; sources: unknown[] } }) {
  return (
    <div className="mx-auto max-w-3xl px-4 pt-14 pb-12 sm:px-6 sm:pt-24">
      <p className="eyebrow mb-4">AI job-search copilot</p>
      <h1 className="display text-[46px] text-balance sm:text-[68px]">
        Describe the job. <span className="italic">Skip</span> the <span className="mark">job boards.</span>
      </h1>
      <p className="mt-5 max-w-xl text-[16.5px] text-ink-2 text-pretty">
        Say what you want in plain language. JobMate reads every posting, ranks them by meaning as well as keywords, and
        shows you why each one matched.
      </p>
      <div className="mt-8">
        <SearchBox initial="" onSearch={onSearch} />
      </div>
      <div className="mt-4 flex flex-wrap gap-1.5">
        {EXAMPLES.map((example) => (
          <button key={example} onClick={() => onSearch(example)} className="chip h-7! hover:border-ink hover:text-ink">
            {example}
          </button>
        ))}
      </div>
      {stats && stats.jobs > 0 && (
        <dl className="mt-10 flex flex-wrap gap-x-10 gap-y-3 border-t border-line pt-5">
          {[
            [compactNumber(stats.jobs), 'live postings'],
            [compactNumber(stats.companies), 'companies'],
            [String(stats.sources.length), 'official sources'],
          ].map(([value, name]) => (
            <div key={name}>
              <dd className="font-serif text-[34px] leading-none">{value}</dd>
              <dt className="eyebrow mt-1.5">{name}</dt>
            </div>
          ))}
        </dl>
      )}
    </div>
  )
}

function SearchBox({ initial, onSearch, compact = false }: { initial: string; onSearch: (q: string) => void; compact?: boolean }) {
  const [value, setValue] = useState(initial)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === '/' && !/input|textarea|select/i.test((event.target as HTMLElement).tagName)) {
        event.preventDefault()
        input.current?.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])
  const submit = (event: FormEvent) => {
    event.preventDefault()
    onSearch(value.trim())
  }
  return (
    <form
      onSubmit={submit}
      role="search"
      className={`flex items-center gap-2 rounded-2xl border border-line-strong bg-surface pl-4 transition-shadow focus-within:border-ink focus-within:shadow-card ${
        compact ? 'h-12 pr-1.5' : 'h-16 pr-2 shadow-card'
      }`}
    >
      <Search className="size-4.5 shrink-0 text-muted" />
      <input
        ref={input}
        value={value}
        onChange={(event) => setValue(event.target.value)}
        maxLength={400}
        placeholder="e.g. senior data engineer, remote in Europe, no German required"
        aria-label="Describe the job you want"
        className={`min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted ${compact ? 'text-[15px]' : 'text-[17px]'}`}
      />
      {value && (
        <button type="button" className="btn btn-ghost btn-sm px-1.5!" onClick={() => { setValue(''); input.current?.focus() }} aria-label="Clear">
          <X className="size-4" />
        </button>
      )}
      <button type="submit" className={`btn btn-primary ${compact ? '' : 'h-12! px-5! text-[15px]!'}`}>
        Search <ArrowRight className="size-4" />
      </button>
    </form>
  )
}

// -------------------------------------------------------------------- filters
type SearchState = ReturnType<typeof useSearchState>

function toggled(list: string[], value: string): string {
  return (list.includes(value) ? list.filter((item) => item !== value) : [...list, value]).join(',')
}

function Filters({ search, resume, aiEnabled, minimal = false }: { search: SearchState; resume: boolean; aiEnabled: boolean; minimal?: boolean }) {
  const { filters, sort, rerank, update } = search
  return (
    <div className={`flex flex-wrap items-center gap-1.5 ${minimal ? '' : 'mb-3'}`}>
      <Menu label="Workplace" count={filters.workplace.length}>
        {(['remote', 'hybrid', 'onsite'] as const).map((value) => (
          <Option key={value} checked={filters.workplace.includes(value)} onClick={() => update({ wp: toggled(filters.workplace, value) })}>
            {label(value)}
          </Option>
        ))}
      </Menu>
      <Menu label="Level" count={filters.seniority.length}>
        {(['intern', 'junior', 'mid', 'senior', 'lead'] as const).map((value) => (
          <Option key={value} checked={filters.seniority.includes(value)} onClick={() => update({ lvl: toggled(filters.seniority, value) })}>
            {label(value)}
          </Option>
        ))}
      </Menu>
      {!minimal && (
        <>
          <Menu label="Type" count={filters.employment_type.length}>
            {(['full_time', 'part_time', 'contract', 'internship', 'working_student'] as const).map((value) => (
              <Option key={value} checked={filters.employment_type.includes(value)} onClick={() => update({ type: toggled(filters.employment_type, value) })}>
                {label(value)}
              </Option>
            ))}
          </Menu>
          <Menu label="Posted" count={filters.max_age_days ? 1 : 0}>
            {([null, 1, 7, 30] as const).map((days) => (
              <Option key={String(days)} checked={filters.max_age_days === days} onClick={() => update({ age: days ? String(days) : null })}>
                {days === null ? 'Any time' : days === 1 ? 'Last 24 hours' : `Last ${days} days`}
              </Option>
            ))}
          </Menu>
          <Toggle on={!!filters.english_only} onClick={() => update({ en: filters.english_only ? null : '1' })}>
            No German needed
          </Toggle>
          <Toggle on={!!filters.has_salary} onClick={() => update({ pay: filters.has_salary ? null : '1' })}>
            Salary shown
          </Toggle>
          <span className="mx-1 hidden h-5 w-px bg-line sm:block" />
          <Menu label={`Sort: ${sort === 'match' ? 'Résumé match' : sort === 'recent' ? 'Newest' : 'Relevance'}`} count={0}>
            <Option checked={sort === 'relevance'} onClick={() => update({ sort: null })}>Relevance</Option>
            <Option checked={sort === 'match'} disabled={!resume} onClick={() => update({ sort: 'match' })}>
              Résumé match{!resume && <span className="text-muted"> · upload one first</span>}
            </Option>
            <Option checked={sort === 'recent'} onClick={() => update({ sort: 'recent' })}>Newest</Option>
          </Menu>
          <Toggle
            on={rerank}
            disabled={!aiEnabled || sort !== 'relevance'}
            title={aiEnabled ? 'Have the model re-read the top results and reorder them, with a reason for each' : 'Needs an OpenAI key'}
            onClick={() => update({ rerank: rerank ? null : '1' })}
          >
            <Sparkles className="size-3.5" /> AI rerank
          </Toggle>
        </>
      )}
    </div>
  )
}

function Menu({ label: text, count, children }: { label: string; count: number; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => !ref.current?.contains(event.target as Node) && setOpen(false)
    const key = (event: KeyboardEvent) => event.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', key)
    }
  }, [open])
  return (
    <div ref={ref} className="relative">
      <button
        className={`btn btn-sm ${count ? 'border-ink bg-ink text-paper hover:bg-ink!' : ''}`}
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        {text}
        {count > 0 && <span className="font-mono text-[11px]">{count}</span>}
        <ChevronDown className="size-3.5 opacity-70" />
      </button>
      {open && (
        <div role="menu" className="card absolute left-0 z-30 mt-1.5 min-w-48 p-1 shadow-card">
          {children}
        </div>
      )}
    </div>
  )
}

function Option({ checked, onClick, disabled, children }: { checked: boolean; onClick: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <button
      role="menuitemcheckbox"
      aria-checked={checked}
      disabled={disabled}
      onClick={onClick}
      className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[13px] hover:bg-sunken disabled:opacity-50"
    >
      <span className={`grid size-4 shrink-0 place-items-center rounded-[5px] border ${checked ? 'border-ink bg-ink text-paper' : 'border-line-strong'}`}>
        {checked && <Check className="size-3" strokeWidth={3} />}
      </span>
      <span>{children}</span>
    </button>
  )
}

function Toggle({ on, onClick, disabled, title, children }: { on: boolean; onClick: () => void; disabled?: boolean; title?: string; children: ReactNode }) {
  return (
    <button
      className={`btn btn-sm ${on ? 'border-ink bg-ink text-paper hover:bg-ink!' : ''}`}
      aria-pressed={on}
      disabled={disabled}
      title={title}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

// ------------------------------------------------- "what the engine understood"
function Understood({ data, search }: { data: SearchResponse; search: SearchState }) {
  const { filters: explicit, ignore, update } = search
  const applied = data.applied_filters
  const dismiss = (key: string) => update({ ign: [...ignore, key].join(',') })

  // Filters the engine inferred from the wording (applied, but not set in the UI).
  const inferred: [string, string][] = []
  if (!data.relaxed) {
    if (!explicit.workplace.length && applied.workplace.length) inferred.push(['workplace', applied.workplace.map(label).join(' / ')])
    if (!explicit.employment_type.length && applied.employment_type.length) inferred.push(['employment_type', applied.employment_type.map(label).join(' / ')])
    if (applied.location) inferred.push(['location', applied.location])
    if (applied.country) inferred.push(['country', `Country: ${applied.country}`])
    if (!explicit.english_only && applied.english_only) inferred.push(['english_only', 'No German needed'])
    if (!explicit.max_age_days && applied.max_age_days) inferred.push(['max_age_days', `Last ${applied.max_age_days} days`])
  }
  const level = data.parsed?.seniority
  const offerLevel = level && !explicit.seniority.includes(level)

  if (data.retrieval === 'browse') {
    return <p className="mb-3 text-[12.5px] text-muted">{compactNumber(data.total)} postings, newest first</p>
  }

  return (
    <div className="mb-3 space-y-2">
      {(inferred.length > 0 || offerLevel) && (
        <div className="flex flex-wrap items-center gap-1.5 rounded-xl bg-sunken px-3 py-2">
          <span className="eyebrow mr-1">Understood</span>
          {inferred.map(([key, text]) => (
            <span key={key} className="chip chip-have pr-1!">
              {text}
              <button onClick={() => dismiss(key)} className="grid size-4 place-items-center rounded-full hover:bg-accent-ink/15" aria-label={`Remove filter ${text}`}>
                <X className="size-3" />
              </button>
            </span>
          ))}
          {offerLevel && (
            <button className="chip border-dashed hover:border-ink" onClick={() => update({ lvl: level })} title="Titles often omit the level, so this is not applied automatically">
              + only {label(level)} roles
            </button>
          )}
        </div>
      )}
      {data.relaxed && (
        <p className="rounded-xl bg-warn-bg px-3 py-2 text-[13px] text-warn">
          No posting satisfied every constraint in your wording, so those filters were dropped. Showing the closest matches.
        </p>
      )}
      <p className="text-[12.5px] text-muted">
        <span className="font-semibold text-ink-2">{data.total} matches</span> in {data.took_ms} ms · passages + postings +
        keywords, fused with RRF · query read by <span className="font-mono text-[11.5px]">{data.understood_by}</span>
      </p>
    </div>
  )
}
