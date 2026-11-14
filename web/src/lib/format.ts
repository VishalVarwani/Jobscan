import type { JobCard } from './api'

const LABELS: Record<string, string> = {
  remote: 'Remote',
  hybrid: 'Hybrid',
  onsite: 'On-site',
  unknown: 'Not stated',
  intern: 'Intern',
  junior: 'Junior',
  mid: 'Mid-level',
  senior: 'Senior',
  lead: 'Lead / Staff',
  full_time: 'Full-time',
  part_time: 'Part-time',
  contract: 'Contract',
  internship: 'Internship',
  working_student: 'Working student',
  saved: 'Saved',
  applied: 'Applied',
  interview: 'Interview',
  offer: 'Offer',
  rejected: 'Closed',
  en: 'English',
  de: 'German',
  arbeitnow: 'Arbeitnow',
  remotive: 'Remotive',
  jobicy: 'Jobicy',
  greenhouse: 'Greenhouse',
  lever: 'Lever',
  adzuna: 'Adzuna',
  sample: 'Sample data',
}

export const label = (key: string | null | undefined): string => (key ? (LABELS[key] ?? key) : '')

export function timeAgo(iso: string | null): string {
  if (!iso) return ''
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000)
  if (days <= 0) return 'today'
  if (days === 1) return 'yesterday'
  if (days < 7) return `${days}d ago`
  if (days < 35) return `${Math.floor(days / 7)}w ago`
  return `${Math.floor(days / 30)}mo ago`
}

export function salary(job: Pick<JobCard, 'salary_min' | 'salary_max' | 'salary_currency'>): string | null {
  if (!job.salary_min || !job.salary_max) return null
  const compact = (n: number) => (n >= 1000 ? `${Math.round(n / 1000)}k` : String(Math.round(n)))
  const symbol = { EUR: '€', USD: '$', GBP: '£' }[job.salary_currency ?? ''] ?? ''
  const range =
    job.salary_min === job.salary_max
      ? `${symbol}${compact(job.salary_min)}`
      : `${symbol}${compact(job.salary_min)}–${compact(job.salary_max)}`
  return symbol ? range : `${range} ${job.salary_currency ?? ''}`.trim()
}

export const compactNumber = (n: number): string =>
  n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}M` : n >= 10_000 ? `${(n / 1000).toFixed(1)}K` : n.toLocaleString()

/** Deterministic hue for a company monogram, so a company always gets the same tile. */
export function monogramHue(name: string): number {
  let hash = 0
  for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) % 360
  return hash
}
