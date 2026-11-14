import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, type Stage } from './api'

export const useMeta = () => useQuery({ queryKey: ['meta'], queryFn: api.meta, staleTime: 60_000 })
export const useMe = () => useQuery({ queryKey: ['me'], queryFn: api.me, staleTime: 5 * 60_000 })

export function useResume() {
  const me = useMe()
  return useQuery({ queryKey: ['resume'], queryFn: api.resume, enabled: !!me.data, staleTime: 5 * 60_000 })
}

/** Add / move / remove a job in the tracker, then refresh everything that shows a stage. */
export function useTrack() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ jobId, stage, notes }: { jobId: string; stage: Stage | null; notes?: string }) =>
      stage === null ? api.untrack(jobId).then(() => null) : api.track(jobId, { stage, notes }),
    onSuccess: () => {
      for (const key of ['applications', 'search', 'job', 'matches']) {
        void client.invalidateQueries({ queryKey: [key] })
      }
    },
  })
}

/** The open job lives in the URL (?job=ID), so any view can deep-link to a posting. */
export function useJobParam(): [string | null, (id: string | null) => void] {
  const [params, setParams] = useSearchParams()
  const open = useCallback(
    (id: string | null) => {
      setParams(
        (current) => {
          const next = new URLSearchParams(current)
          if (id) next.set('job', id)
          else next.delete('job')
          return next
        },
        { replace: !id },
      )
    },
    [setParams],
  )
  return [params.get('job'), open]
}

const themeListeners = new Set<() => void>()
const currentTheme = () => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light')

export function useTheme(): ['light' | 'dark', () => void] {
  const theme = useSyncExternalStore(
    (listener) => {
      themeListeners.add(listener)
      return () => themeListeners.delete(listener)
    },
    currentTheme,
  )
  const toggle = useCallback(() => {
    const next = currentTheme() === 'dark' ? 'light' : 'dark'
    document.documentElement.dataset.theme = next
    try {
      localStorage.setItem('jobmate-theme', next)
    } catch {
      /* private mode */
    }
    themeListeners.forEach((listener) => listener())
  }, [])
  return [theme, toggle]
}

export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const media = window.matchMedia(query)
    const update = () => setMatches(media.matches)
    update()
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [query])
  return matches
}
