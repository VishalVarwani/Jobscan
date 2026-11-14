import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, FileText, Lock, Trash2, Upload } from 'lucide-react'
import { type DragEvent, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { JobDrawer } from '../components/JobDrawer'
import { JobRow, JobRowSkeleton } from '../components/JobRow'
import { Empty, ErrorNote, PageHeader, Spinner } from '../components/ui'
import { api, type Resume as ResumeData } from '../lib/api'
import { useJobParam, useMe, useMeta, useResume } from '../lib/hooks'

export default function ResumePage() {
  const me = useMe()
  const resume = useResume()

  if (me.isPending) return <Centered />
  if (!me.data) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-10 sm:px-6">
        <PageHeader eyebrow="Résumé" title="Match on what you have done." />
        <Empty title="Sign in to add your résumé" icon={<Lock className="size-5" />}>
          <p>Your résumé is stored against your account only, and you can delete it at any time.</p>
          <Link to="/login" className="btn btn-primary mt-5">
            Sign in or create an account
          </Link>
        </Empty>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
      <PageHeader
        eyebrow="Résumé"
        title={
          <>
            Match on what you have <span className="mark">actually done.</span>
          </>
        }
      />
      {resume.isPending ? <Centered /> : resume.data ? <Profile resume={resume.data} /> : <Uploader />}
      <JobDrawer />
    </div>
  )
}

function Centered() {
  return (
    <div className="grid place-items-center py-24">
      <Spinner />
    </div>
  )
}

function Uploader({ replace = false }: { replace?: boolean }) {
  const client = useQueryClient()
  const meta = useMeta()
  const input = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const upload = useMutation({
    mutationFn: api.uploadResume,
    onSuccess: (data) => {
      client.setQueryData(['resume'], data)
      for (const key of ['me', 'matches', 'search', 'job', 'fit', 'skill-gap']) void client.invalidateQueries({ queryKey: [key] })
    },
  })
  const pick = (file: File | undefined) => file && upload.mutate(file)
  const onDrop = (event: DragEvent) => {
    event.preventDefault()
    setDragging(false)
    pick(event.dataTransfer.files[0])
  }

  if (replace) {
    return (
      <>
        <input ref={input} type="file" accept=".pdf,.docx,.txt,.md" hidden onChange={(event) => pick(event.target.files?.[0])} />
        <button className="btn" onClick={() => input.current?.click()} disabled={upload.isPending}>
          {upload.isPending ? <Spinner /> : <Upload className="size-4" />} Replace
        </button>
        {upload.isError && <span className="text-[13px] text-bad">{upload.error.message}</span>}
      </>
    )
  }

  return (
    <div className="max-w-2xl">
      <label
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex cursor-pointer flex-col items-center rounded-3xl border-2 border-dashed px-6 py-14 text-center transition-colors ${
          dragging ? 'border-ink bg-accent/25' : 'border-line-strong bg-surface hover:border-ink'
        }`}
      >
        <input ref={input} type="file" accept=".pdf,.docx,.txt,.md" hidden onChange={(event) => pick(event.target.files?.[0])} />
        {upload.isPending ? (
          <>
            <Spinner className="size-6!" />
            <p className="mt-4 text-[15px] font-semibold">Reading your résumé…</p>
            <p className="mt-1 text-[13.5px] text-ink-2">
              {meta.data?.ai_enabled ? 'Extracting your profile and embedding it for matching.' : 'Extracting skills and embedding it for matching.'}
            </p>
          </>
        ) : (
          <>
            <span className="grid size-14 place-items-center rounded-2xl bg-accent text-accent-ink">
              <Upload className="size-6" />
            </span>
            <p className="mt-5 font-serif text-[26px] leading-tight">Drop your résumé here</p>
            <p className="mt-1.5 text-[14px] text-ink-2">or click to choose a file · PDF, DOCX or TXT · up to 4 MB</p>
          </>
        )}
      </label>
      {upload.isError && (
        <div className="mt-3">
          <ErrorNote error={upload.error} />
        </div>
      )}
      <ul className="mt-6 grid gap-3 text-[13.5px] text-ink-2 sm:grid-cols-3">
        {[
          ['Structured profile', 'Skills, roles and education are extracted into a profile you can check.'],
          ['Match scores', 'Every posting gets a score from semantic similarity and skill coverage.'],
          ['Grounded writing', 'Cover letters and interview prep use only what your résumé says.'],
        ].map(([title, body]) => (
          <li key={title} className="rounded-xl border border-line p-3.5">
            <p className="font-semibold text-ink">{title}</p>
            <p className="mt-1">{body}</p>
          </li>
        ))}
      </ul>
      <p className="mt-5 flex items-start gap-2 text-[12.5px] text-muted">
        <Lock className="mt-0.5 size-3.5 shrink-0" />
        Stored for your account only and deletable at any time.
        {meta.data?.ai_enabled && ' Its text is sent to OpenAI to build your profile and generate tailored content.'}
      </p>
    </div>
  )
}

function Profile({ resume }: { resume: ResumeData }) {
  const { profile } = resume
  const client = useQueryClient()
  const navigate = useNavigate()
  const [, openJob] = useJobParam()
  const [confirming, setConfirming] = useState(false)
  const matches = useQuery({ queryKey: ['matches', resume.id], queryFn: api.matches })
  const remove = useMutation({
    mutationFn: api.deleteResume,
    onSuccess: () => {
      client.setQueryData(['resume'], null)
      for (const key of ['me', 'search', 'job']) void client.invalidateQueries({ queryKey: [key] })
    },
  })

  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <section className="rise space-y-5">
        <div className="card p-5">
          <div className="flex items-start gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-sunken">
              <FileText className="size-5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="font-serif text-[25px] leading-tight">{profile.full_name ?? 'Your profile'}</p>
              <p className="mt-0.5 text-[13.5px] text-ink-2">{profile.headline}</p>
            </div>
          </div>
          {profile.summary && <p className="mt-4 text-[14px] text-ink-2 text-pretty">{profile.summary}</p>}

          <h3 className="eyebrow mt-5 mb-2">Skills · {profile.skills.length}</h3>
          <div className="flex flex-wrap gap-1.5">
            {profile.skills.map((skill) => (
              <span key={skill} className="chip">
                {skill}
              </span>
            ))}
          </div>

          {profile.roles.length > 0 && (
            <>
              <h3 className="eyebrow mt-5 mb-2">Experience</h3>
              <ol className="space-y-3 border-l border-line pl-4">
                {profile.roles.map((role) => (
                  <li key={`${role.title}-${role.company}`} className="relative">
                    <span className="absolute top-1.5 -left-[20.5px] size-2 rounded-full bg-ink" />
                    <p className="text-[14px] font-semibold">
                      {role.title} <span className="font-normal text-ink-2">· {role.company}</span>
                    </p>
                    {role.period && <p className="font-mono text-[11px] text-muted">{role.period}</p>}
                    {role.highlights.length > 0 && (
                      <ul className="mt-1 space-y-0.5 text-[13px] text-ink-2">
                        {role.highlights.map((highlight) => (
                          <li key={highlight}>– {highlight}</li>
                        ))}
                      </ul>
                    )}
                  </li>
                ))}
              </ol>
            </>
          )}

          {profile.education.length > 0 && (
            <>
              <h3 className="eyebrow mt-5 mb-2">Education</h3>
              <ul className="space-y-1 text-[13.5px] text-ink-2">
                {profile.education.map((item) => (
                  <li key={`${item.degree}-${item.school}`}>
                    <span className="font-semibold text-ink">{item.degree}</span> · {item.school}
                    {item.year && ` · ${item.year}`}
                  </li>
                ))}
              </ul>
            </>
          )}

          <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-line pt-4">
            <Uploader replace />
            {confirming ? (
              <>
                <button className="btn border-bad! text-bad" onClick={() => remove.mutate()} disabled={remove.isPending}>
                  {remove.isPending ? <Spinner /> : <Trash2 className="size-4" />} Delete permanently
                </button>
                <button className="btn btn-ghost" onClick={() => setConfirming(false)}>
                  Cancel
                </button>
              </>
            ) : (
              <button className="btn btn-ghost text-ink-2" onClick={() => setConfirming(true)}>
                <Trash2 className="size-4" /> Delete
              </button>
            )}
          </div>
          <p className="mt-3 text-[12px] text-muted">
            {resume.filename} · {resume.chars.toLocaleString()} characters ·{' '}
            {resume.profiled_by === 'rules'
              ? 'profile built by rules (offline mode): skills only, add an OpenAI key for roles and education'
              : `profile extracted by ${resume.profiled_by}`}
          </p>
        </div>

        {profile.suggested_queries.length > 0 && (
          <div>
            <h3 className="eyebrow mb-2">Searches worth running</h3>
            <ul className="space-y-1.5">
              {profile.suggested_queries.map((query) => (
                <li key={query}>
                  <button
                    onClick={() => navigate(`/?q=${encodeURIComponent(query)}`)}
                    className="group flex w-full items-center justify-between gap-3 rounded-xl border border-line bg-surface px-3.5 py-2.5 text-left text-[14px] hover:border-ink"
                  >
                    {query}
                    <ArrowRight className="size-4 shrink-0 text-muted group-hover:text-ink" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <section>
        <h2 className="display mb-1 text-[28px]">Your closest matches</h2>
        <p className="mb-4 text-[13.5px] text-ink-2">
          Nearest postings to your profile vector, re-scored by how many of their listed skills you cover.
        </p>
        {matches.isError && <ErrorNote error={matches.error} retry={() => void matches.refetch()} />}
        <div className="grid gap-2.5">
          {matches.isPending && Array.from({ length: 4 }, (_, index) => <JobRowSkeleton key={index} />)}
          {matches.data?.map((job) => <JobRow key={job.id} job={job} onOpen={openJob} showTrace={false} />)}
        </div>
        {matches.data?.length === 0 && <p className="text-[14px] text-muted">No postings in the index yet. Run an ingest first.</p>}
      </section>
    </div>
  )
}
