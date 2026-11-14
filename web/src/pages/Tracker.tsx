import { useQuery } from '@tanstack/react-query'
import { KanbanSquare, Lock, StickyNote } from 'lucide-react'
import { type DragEvent, useState } from 'react'
import { Link } from 'react-router-dom'
import { JobDrawer } from '../components/JobDrawer'
import { Empty, ErrorNote, MatchRing, Monogram, PageHeader, Spinner } from '../components/ui'
import { api, type Application, type Stage, STAGES } from '../lib/api'
import { label, timeAgo } from '../lib/format'
import { useJobParam, useMe, useTrack } from '../lib/hooks'

const HINT: Record<Stage, string> = {
  saved: 'Worth a closer look',
  applied: 'Application sent',
  interview: 'In conversation',
  offer: 'Offer on the table',
  rejected: 'No longer active',
}

export default function Tracker() {
  const me = useMe()
  const applications = useQuery({ queryKey: ['applications'], queryFn: api.applications, enabled: !!me.data })
  const track = useTrack()
  const [, openJob] = useJobParam()
  const [dragging, setDragging] = useState<string | null>(null)
  const [over, setOver] = useState<Stage | null>(null)
  // Optimistic stage overrides so a dropped card lands instantly.
  const [moved, setMoved] = useState<Record<string, Stage>>({})

  if (me.isPending) return <div className="grid place-items-center py-24"><Spinner /></div>
  if (!me.data) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-10 sm:px-6">
        <PageHeader eyebrow="Tracker" title="Your pipeline, in one place." />
        <Empty title="Sign in to track applications" icon={<Lock className="size-5" />}>
          <p>Save postings and move them from saved to offer as your search progresses.</p>
          <Link to="/login" className="btn btn-primary mt-5">Sign in or create an account</Link>
        </Empty>
      </div>
    )
  }

  const items = (applications.data ?? []).map((item) => ({ ...item, stage: moved[item.job.id] ?? item.stage }))
  const move = (jobId: string, stage: Stage) => {
    const current = items.find((item) => item.job.id === jobId)
    if (!current || current.stage === stage) return
    setMoved((state) => ({ ...state, [jobId]: stage }))
    track.mutate(
      { jobId, stage },
      {
        onSettled: () =>
          setMoved((state) => {
            const { [jobId]: _done, ...rest } = state
            return rest
          }),
      },
    )
  }
  const onDrop = (event: DragEvent, stage: Stage) => {
    event.preventDefault()
    const jobId = event.dataTransfer.getData('text/plain') || dragging
    if (jobId) move(jobId, stage)
    setDragging(null)
    setOver(null)
  }
  const active = items.filter((item) => item.stage !== 'rejected').length

  return (
    <div className="px-4 py-10 sm:px-6">
      <PageHeader
        eyebrow="Tracker"
        title={
          <>
            Your pipeline, <span className="mark">in one place.</span>
          </>
        }
      >
        {items.length > 0 && (
          <p className="text-[13.5px] text-ink-2">
            <span className="font-semibold text-ink">{active}</span> active · drag a card to move it
          </p>
        )}
      </PageHeader>

      {applications.isError && <ErrorNote error={applications.error} retry={() => void applications.refetch()} />}
      {applications.isPending ? (
        <div className="grid place-items-center py-24"><Spinner /></div>
      ) : items.length === 0 ? (
        <Empty title="Nothing tracked yet" icon={<KanbanSquare className="size-5" />}>
          <p>Hit the bookmark on any posting and it lands here. The copilot can add jobs for you too.</p>
          <Link to="/" className="btn btn-primary mt-5">Find jobs</Link>
        </Empty>
      ) : (
        <div className="-mx-4 flex snap-x gap-3 overflow-x-auto px-4 pb-4 sm:-mx-6 sm:px-6">
          {STAGES.map((stage) => {
            const column = items.filter((item) => item.stage === stage)
            return (
              <section
                key={stage}
                onDragOver={(event) => {
                  event.preventDefault()
                  setOver(stage)
                }}
                onDragLeave={() => setOver((current) => (current === stage ? null : current))}
                onDrop={(event) => onDrop(event, stage)}
                className={`flex w-[270px] shrink-0 snap-start flex-col rounded-2xl border p-2.5 transition-colors xl:w-auto xl:flex-1 ${
                  over === stage ? 'border-ink bg-accent/20' : 'border-line bg-sunken/60'
                }`}
                aria-label={label(stage)}
              >
                <header className="flex items-baseline justify-between px-1.5 pt-1 pb-2.5">
                  <div>
                    <h2 className="text-[14px] font-semibold">{label(stage)}</h2>
                    <p className="text-[11.5px] text-muted">{HINT[stage]}</p>
                  </div>
                  <span className="font-mono text-[12px] text-muted tabular-nums">{column.length}</span>
                </header>
                <div className="flex min-h-24 flex-1 flex-col gap-2">
                  {column.map((item) => (
                    <TrackerCard
                      key={item.id}
                      item={item}
                      dragging={dragging === item.job.id}
                      onDragStart={() => setDragging(item.job.id)}
                      onDragEnd={() => {
                        setDragging(null)
                        setOver(null)
                      }}
                      onOpen={() => openJob(item.job.id)}
                      onMove={(next) => move(item.job.id, next)}
                    />
                  ))}
                </div>
              </section>
            )
          })}
        </div>
      )}
      <JobDrawer />
    </div>
  )
}

function TrackerCard({
  item,
  dragging,
  onDragStart,
  onDragEnd,
  onOpen,
  onMove,
}: {
  item: Application
  dragging: boolean
  onDragStart: () => void
  onDragEnd: () => void
  onOpen: () => void
  onMove: (stage: Stage) => void
}) {
  const track = useTrack()
  const [editing, setEditing] = useState(false)
  const [notes, setNotes] = useState(item.notes)
  const { job } = item
  const saveNotes = () => {
    setEditing(false)
    if (notes !== item.notes) track.mutate({ jobId: job.id, stage: item.stage, notes })
  }

  return (
    <article
      draggable
      onDragStart={(event) => {
        event.dataTransfer.setData('text/plain', job.id)
        event.dataTransfer.effectAllowed = 'move'
        onDragStart()
      }}
      onDragEnd={onDragEnd}
      className={`cursor-grab rounded-xl border border-line bg-surface p-3 active:cursor-grabbing ${dragging ? 'opacity-40' : ''}`}
    >
      <button onClick={onOpen} className="flex w-full items-start gap-2.5 text-left">
        <Monogram job={job} size={30} />
        <span className="min-w-0 flex-1">
          <span className="line-clamp-2 text-[13.5px] leading-snug font-semibold">{job.title}</span>
          <span className="mt-0.5 block truncate text-[12px] text-muted">{job.company}</span>
        </span>
        {job.match && <MatchRing score={job.match.score} size={30} />}
      </button>

      {editing ? (
        <textarea
          autoFocus
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
          onBlur={saveNotes}
          maxLength={4000}
          rows={3}
          placeholder="Recruiter name, next step, salary discussed…"
          className="mt-2.5 w-full resize-none rounded-lg border border-line-strong bg-paper p-2 text-[12.5px] outline-none focus:border-ink"
        />
      ) : (
        <button
          onClick={() => setEditing(true)}
          className="mt-2.5 flex w-full items-start gap-1.5 rounded-lg text-left text-[12.5px] text-ink-2 hover:text-ink"
        >
          <StickyNote className="mt-0.5 size-3.5 shrink-0 text-muted" />
          <span className={`line-clamp-3 whitespace-pre-wrap ${item.notes ? '' : 'text-muted'}`}>{item.notes || 'Add a note'}</span>
        </button>
      )}

      <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-line pt-2">
        <span className="text-[11px] text-muted">updated {timeAgo(item.updated_at)}</span>
        {/* Keyboard / touch alternative to dragging */}
        <select
          value={item.stage}
          onChange={(event) => onMove(event.target.value as Stage)}
          aria-label="Move to stage"
          className="rounded-md border border-line bg-surface px-1 py-0.5 text-[11.5px] text-ink-2"
        >
          {STAGES.map((stage) => (
            <option key={stage} value={stage}>
              {label(stage)}
            </option>
          ))}
        </select>
      </div>
    </article>
  )
}
