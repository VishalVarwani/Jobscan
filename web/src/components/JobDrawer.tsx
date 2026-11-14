import { useEffect } from 'react'
import { useJobParam } from '../lib/hooks'
import { JobPanel } from './JobPanel'

/** Slide-over job detail, driven by ?job=ID. Used wherever there is no inline detail pane. */
export function JobDrawer() {
  const [jobId, openJob] = useJobParam()

  useEffect(() => {
    if (!jobId) return
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && openJob(null)
    document.addEventListener('keydown', onKey)
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = previous
    }
  }, [jobId, openJob])

  if (!jobId) return null
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal aria-label="Job details">
      <button className="absolute inset-0 cursor-default bg-ink/35 backdrop-blur-[2px]" onClick={() => openJob(null)} aria-label="Close" />
      <div className="relative h-full w-full max-w-[680px] border-l border-line bg-surface shadow-card [animation:rise_.22s_ease-out]">
        <JobPanel key={jobId} jobId={jobId} onClose={() => openJob(null)} onOpen={openJob} />
      </div>
    </div>
  )
}
