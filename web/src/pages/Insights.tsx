import { useQuery } from '@tanstack/react-query'
import { type PointerEvent, type ReactNode, useState } from 'react'
import { Link } from 'react-router-dom'
import { ErrorNote, PageHeader, Spinner } from '../components/ui'
import { api, type Count, type Market } from '../lib/api'
import { compactNumber, label } from '../lib/format'
import { useMe, useMeta, useResume } from '../lib/hooks'

const share = (part: number, total: number) => (total ? Math.round((part / total) * 100) : 0)
const countOf = (rows: Count[], name: string) => rows.find((row) => row.name === name)?.count ?? 0

export default function Insights() {
  const market = useQuery({ queryKey: ['market'], queryFn: api.market, staleTime: 5 * 60_000 })
  const meta = useMeta()

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6">
      <PageHeader
        eyebrow="Insights"
        title={
          <>
            What the market is <span className="mark">asking for.</span>
          </>
        }
      >
        {meta.data && (
          <p className="text-[13px] text-muted">
            Computed live over {meta.data.jobs.toLocaleString()} indexed postings
          </p>
        )}
      </PageHeader>

      {market.isPending && <div className="grid place-items-center py-24"><Spinner /></div>}
      {market.isError && <ErrorNote error={market.error} retry={() => void market.refetch()} />}
      {market.data && <Dashboard data={market.data} companies={meta.data?.companies ?? 0} />}
    </div>
  )
}

function Dashboard({ data, companies }: { data: Market; companies: number }) {
  const total = data.workplace.reduce((sum, row) => sum + row.count, 0)
  const remote = countOf(data.workplace, 'remote')
  const english = countOf(data.language, 'en')
  const levels = ['intern', 'junior', 'mid', 'senior', 'lead'].map((name) => ({ name: label(name), count: countOf(data.seniority, name) }))

  if (total === 0) {
    return <p className="text-[14px] text-ink-2">The index is empty. Run <code className="font-mono">jobmate ingest</code> to pull postings.</p>
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat name="Live postings" value={compactNumber(total)} />
        <Stat name="Companies hiring" value={compactNumber(companies)} />
        <Stat name="Remote roles" value={`${share(remote, total)}%`} note={`${remote.toLocaleString()} postings`} />
        <Stat name="Written in English" value={`${share(english, total)}%`} note={`${english.toLocaleString()} postings`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <Panel title="Most requested skills" note="Share of postings that mention each skill" className="lg:col-span-3">
          <BarList rows={data.skills.slice(0, 14)} total={total} />
        </Panel>
        <div className="space-y-4 lg:col-span-2">
          <Panel title="Where the work happens">
            <Segmented
              parts={[
                { name: 'On-site', count: countOf(data.workplace, 'onsite'), color: 'var(--series-1)' },
                { name: 'Remote', count: remote, color: 'var(--series-2)' },
                { name: 'Hybrid', count: countOf(data.workplace, 'hybrid'), color: 'var(--series-3)' },
                { name: 'Not stated', count: countOf(data.workplace, 'unknown'), color: 'var(--series-neutral)' },
              ]}
            />
          </Panel>
          <Panel title="Seniority" note="Inferred from titles; most postings do not state a level">
            <BarList rows={levels} total={total} labelWidth={92} />
          </Panel>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <Panel title="New postings per day" note="Last 30 days, by publication date" className="lg:col-span-3">
          <LineChart points={data.postings_per_day} />
        </Panel>
        <Panel title="Sources" note="Official APIs and ATS feeds only" className="lg:col-span-2">
          <BarList rows={data.sources.map((row) => ({ ...row, name: label(row.name) }))} total={total} labelWidth={92} />
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Top hiring companies">
          <BarList rows={data.companies.slice(0, 8)} total={total} valueOnly />
        </Panel>
        <Panel title="Median advertised salary" note="Only postings that state an annual range">
          {data.salary.length ? (
            <table className="w-full text-[13.5px]">
              <thead>
                <tr className="eyebrow text-left">
                  <th className="pb-2 font-normal">Level</th>
                  <th className="pb-2 text-right font-normal">Median</th>
                  <th className="pb-2 text-right font-normal">Postings</th>
                </tr>
              </thead>
              <tbody>
                {data.salary.map((row) => (
                  <tr key={`${row.seniority}-${row.currency}`} className="border-t border-line">
                    <td className="py-2">{label(row.seniority)}</td>
                    <td className="py-2 text-right font-mono tabular-nums">
                      {row.median.toLocaleString()} {row.currency}
                    </td>
                    <td className="py-2 text-right font-mono text-muted tabular-nums">{row.count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="text-[13.5px] text-muted">Too few postings state a salary to report medians.</p>
          )}
        </Panel>
      </div>

      <SkillGapPanel />

      <Panel title="Model usage" note="Every model call is logged with tokens and latency (last 30 days)">
        {data.llm_usage.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[520px] text-[13px]">
              <thead>
                <tr className="eyebrow text-left">
                  <th className="pb-2 font-normal">Task</th>
                  <th className="pb-2 font-normal">Model</th>
                  <th className="pb-2 text-right font-normal">Calls</th>
                  <th className="pb-2 text-right font-normal">Tokens in</th>
                  <th className="pb-2 text-right font-normal">Tokens out</th>
                  <th className="pb-2 text-right font-normal">p50 latency</th>
                </tr>
              </thead>
              <tbody className="font-mono tabular-nums">
                {data.llm_usage.map((row) => (
                  <tr key={`${row.kind}-${row.model}`} className="border-t border-line">
                    <td className="py-2 font-sans">{row.kind.replaceAll('_', ' ')}</td>
                    <td className="py-2 text-muted">{row.model}</td>
                    <td className="py-2 text-right">{row.calls.toLocaleString()}</td>
                    <td className="py-2 text-right">{compactNumber(row.input_tokens)}</td>
                    <td className="py-2 text-right">{compactNumber(row.output_tokens)}</td>
                    <td className="py-2 text-right">{row.p50_ms.toLocaleString()} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-[13.5px] text-muted">
            No model calls recorded. The app is running in offline mode, or nothing has called a model yet.
          </p>
        )}
      </Panel>
    </div>
  )
}

function SkillGapPanel() {
  const me = useMe()
  const resume = useResume()
  const gap = useQuery({ queryKey: ['skill-gap', resume.data?.id], queryFn: api.skillGap, enabled: !!resume.data })

  if (!me.data || (!resume.isPending && !resume.data)) {
    return (
      <Panel title="Your skill gap">
        <p className="text-[13.5px] text-ink-2">
          <Link to={me.data ? '/resume' : '/login'} className="font-semibold underline underline-offset-2">
            {me.data ? 'Upload a résumé' : 'Sign in and upload a résumé'}
          </Link>{' '}
          to see which in-demand skills you already cover and which are missing, measured against the postings closest to
          your profile.
        </p>
      </Panel>
    )
  }
  if (!gap.data) return null
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="In demand, on your résumé" note={`Share of the ${gap.data.sample} postings nearest your profile`}>
        <BarList rows={gap.data.have} total={gap.data.sample} />
      </Panel>
      <Panel title="In demand, missing from your résumé" note="Worth learning, or naming explicitly if you already have it">
        <BarList rows={gap.data.missing} total={gap.data.sample} />
      </Panel>
    </div>
  )
}

// ---------------------------------------------------------------- primitives
function Panel({ title, note, className = '', children }: { title: string; note?: string; className?: string; children: ReactNode }) {
  return (
    <section className={`card p-5 ${className}`}>
      <h2 className="text-[15px] font-semibold">{title}</h2>
      {note && <p className="mt-0.5 text-[12.5px] text-muted">{note}</p>}
      <div className="mt-4">{children}</div>
    </section>
  )
}

function Stat({ name, value, note }: { name: string; value: string; note?: string }) {
  return (
    <div className="card px-5 py-4">
      <p className="text-[12.5px] text-ink-2">{name}</p>
      <p className="mt-1 font-serif text-[40px] leading-none">{value}</p>
      {note && <p className="mt-1.5 text-[12px] text-muted">{note}</p>}
    </div>
  )
}

/** Horizontal bars: one series, one colour; value at the tip; the row is the hover target. */
function BarList({ rows, total, labelWidth = 150, valueOnly = false }: { rows: Count[]; total: number; labelWidth?: number; valueOnly?: boolean }) {
  const max = Math.max(1, ...rows.map((row) => row.count))
  if (!rows.length) return <p className="text-[13.5px] text-muted">No data yet.</p>
  return (
    <ul className="space-y-1">
      {rows.map((row) => (
        <li
          key={row.name}
          title={`${row.name}: ${row.count.toLocaleString()} postings (${share(row.count, total)}%)`}
          className="group grid items-center gap-3 rounded-md py-[3px] hover:bg-sunken"
          style={{ gridTemplateColumns: `${labelWidth}px 1fr` }}
        >
          <span className="truncate text-[13px] text-ink-2 group-hover:text-ink">{row.name}</span>
          <span className="flex items-center gap-2">
            <span
              className="h-3.5 min-w-0.5 rounded-r-[4px] transition-[filter] group-hover:brightness-110"
              style={{ width: `calc(${(row.count / max) * 100}% - 3.5rem)`, background: 'var(--series-1)' }}
            />
            <span className="font-mono text-[12px] text-ink-2 tabular-nums">
              {valueOnly ? row.count.toLocaleString() : `${share(row.count, total)}%`}
            </span>
          </span>
        </li>
      ))}
    </ul>
  )
}

/** One whole split into parts: 28px blocks with a 2px surface gap, share inside where it fits. */
function Segmented({ parts }: { parts: { name: string; count: number; color: string }[] }) {
  const visible = parts.filter((part) => part.count > 0)
  const total = visible.reduce((sum, part) => sum + part.count, 0)
  return (
    <div>
      <div className="flex h-7 gap-0.5" role="img" aria-label={visible.map((p) => `${p.name} ${share(p.count, total)}%`).join(', ')}>
        {visible.map((part) => {
          const percent = share(part.count, total)
          return (
            <div
              key={part.name}
              title={`${part.name}: ${part.count.toLocaleString()} postings (${percent}%)`}
              className="flex items-center rounded-[4px] pl-2 transition-[filter] hover:brightness-110"
              style={{ width: `${(part.count / total) * 100}%`, background: part.color }}
            >
              {percent >= 12 && <span className="font-mono text-[11.5px] font-semibold text-[#0b0b0b]">{percent}%</span>}
            </div>
          )
        })}
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
        {visible.map((part) => (
          <li key={part.name} className="flex items-center gap-1.5 text-[12.5px] text-ink-2">
            <span className="size-2.5 rounded-[3px]" style={{ background: part.color }} />
            {part.name}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Single-series line: 2px stroke, 10% area wash, crosshair + tooltip snapped to the nearest day. */
function LineChart({ points }: { points: { day: string; count: number }[] }) {
  const [hover, setHover] = useState<number | null>(null)
  if (points.length < 2) return <p className="text-[13.5px] text-muted">Not enough dated postings yet.</p>

  const width = 640
  const height = 200
  const pad = { top: 12, right: 12, bottom: 24, left: 36 }
  const peak = Math.max(...points.map((point) => point.count))
  const step = niceStep(peak)
  const top = Math.ceil(peak / step) * step
  const x = (index: number) => pad.left + (index / (points.length - 1)) * (width - pad.left - pad.right)
  const y = (value: number) => pad.top + (1 - value / top) * (height - pad.top - pad.bottom)
  const path = points.map((point, index) => `${index ? 'L' : 'M'}${x(index).toFixed(1)},${y(point.count).toFixed(1)}`).join(' ')
  const area = `${path} L${x(points.length - 1)},${y(0)} L${x(0)},${y(0)} Z`
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, index) => index * step)
  const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })

  const onMove = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    const px = ((event.clientX - box.left) / box.width) * width
    const index = Math.round(((px - pad.left) / (width - pad.left - pad.right)) * (points.length - 1))
    setHover(Math.max(0, Math.min(points.length - 1, index)))
  }
  const last = points.length - 1
  const shown = hover ?? last

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full touch-none"
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
        role="img"
        aria-label={`New postings per day, ${day(points[0].day)} to ${day(points[last].day)}; peak ${peak}`}
      >
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1={pad.left} x2={width - pad.right} y1={y(tick)} y2={y(tick)} stroke="var(--grid)" strokeWidth={1} />
            <text x={pad.left - 8} y={y(tick) + 4} textAnchor="end" fontSize={11} fill="var(--muted)" className="font-mono">
              {tick}
            </text>
          </g>
        ))}
        <path d={area} fill="var(--series-1)" opacity={0.1} />
        <path d={path} fill="none" stroke="var(--series-1)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={pad.top} y2={y(0)} stroke="var(--line-strong)" strokeWidth={1} />}
        <circle cx={x(shown)} cy={y(points[shown].count)} r={4.5} fill="var(--series-1)" stroke="var(--surface)" strokeWidth={2} />
        <text x={pad.left} y={height - 4} fontSize={11} fill="var(--muted)">{day(points[0].day)}</text>
        <text x={width - pad.right} y={height - 4} fontSize={11} fill="var(--muted)" textAnchor="end">{day(points[last].day)}</text>
      </svg>
      <div
        className="pointer-events-none absolute top-0 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-[12px] shadow-card"
        style={{ left: `${(x(shown) / width) * 100}%`, transform: `translateX(${shown > points.length / 2 ? '-105%' : '8px'})` }}
      >
        <span className="font-mono text-[13px] font-semibold tabular-nums">{points[shown].count}</span>{' '}
        <span className="text-muted">postings · {day(points[shown].day)}</span>
      </div>
    </div>
  )
}

function niceStep(peak: number): number {
  const rough = Math.max(1, peak / 4)
  const power = 10 ** Math.floor(Math.log10(rough))
  const unit = rough / power
  return (unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 5 ? 5 : 10) * power
}
