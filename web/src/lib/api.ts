// Typed client for the JobMate API. Types mirror api/jobmate/schemas.py.

export type Workplace = 'remote' | 'hybrid' | 'onsite'
export type Seniority = 'intern' | 'junior' | 'mid' | 'senior' | 'lead'
export type Employment = 'full_time' | 'part_time' | 'contract' | 'internship' | 'working_student'
export type Stage = 'saved' | 'applied' | 'interview' | 'offer' | 'rejected'
export const STAGES: Stage[] = ['saved', 'applied', 'interview', 'offer', 'rejected']

export interface Signals {
  semantic_rank: number | null
  profile_rank: number | null
  keyword_rank: number | null
  title_rank: number | null
  fused_score: number
  reranked: boolean
}

export interface MatchInfo {
  score: number
  similarity: number
  matched_skills: string[]
  missing_skills: string[]
}

export interface JobCard {
  id: string
  title: string
  company: string
  company_logo: string | null
  location: string
  country: string | null
  workplace: string
  employment_type: string
  seniority: string
  lang: string
  salary_min: number | null
  salary_max: number | null
  salary_currency: string | null
  skills: string[]
  summary: string
  source: string
  url: string
  posted_at: string | null
  german_required: boolean
  visa_sponsorship: string
  evidence: string | null
  reason: string | null
  match: MatchInfo | null
  signals: Signals | null
  stage: Stage | null
  other_locations: string[]
}

export interface JobDetail extends JobCard {
  description: string
  tags: string[]
  facts: Record<string, unknown>
  enriched_by: string
  similar: JobCard[]
}

export interface SearchFilters {
  workplace: Workplace[]
  seniority: Seniority[]
  employment_type: Employment[]
  sources: string[]
  skills: string[]
  country: string | null
  location: string | null
  english_only: boolean | null
  max_age_days: number | null
  has_salary: boolean | null
}

export const EMPTY_FILTERS: SearchFilters = {
  workplace: [],
  seniority: [],
  employment_type: [],
  sources: [],
  skills: [],
  country: null,
  location: null,
  english_only: null,
  max_age_days: null,
  has_salary: null,
}

export interface ParsedQuery {
  semantic_query: string
  keywords: string[]
  skills: string[]
  location: string | null
  country: string | null
  workplace: Workplace | null
  seniority: Seniority | null
  employment_type: Employment | null
  english_only: boolean | null
  max_age_days: number | null
}

export type Sort = 'relevance' | 'match' | 'recent'

export interface SearchResponse {
  query: string
  parsed: ParsedQuery | null
  applied_filters: SearchFilters
  understood_by: string
  retrieval: 'hybrid' | 'browse'
  relaxed: boolean
  embedding_model: string
  total: number
  took_ms: number
  results: JobCard[]
}

export interface User {
  id: string
  email: string
  name: string
  has_resume: boolean
}

export interface CandidateProfile {
  full_name: string | null
  headline: string
  summary: string
  years_experience: number | null
  skills: string[]
  roles: { title: string; company: string; period: string | null; highlights: string[] }[]
  education: { degree: string; school: string; year: string | null }[]
  languages: string[]
  suggested_queries: string[]
}

export interface Resume {
  id: string
  filename: string
  profile: CandidateProfile
  profiled_by: string
  created_at: string
  chars: number
}

export interface FitReport {
  score: number
  verdict: 'strong' | 'good' | 'stretch' | 'weak'
  summary: string
  strengths: { point: string; evidence: string }[]
  gaps: { requirement: string; severity: 'blocker' | 'significant' | 'minor'; mitigation: string }[]
  keywords_to_add: string[]
  talking_points: string[]
}

export interface InterviewQuestion {
  question: string
  category: 'technical' | 'behavioural' | 'role' | 'company'
  why_asked: string
  your_angle: string
}

export interface Application {
  id: string
  stage: Stage
  notes: string
  created_at: string
  updated_at: string
  job: JobCard
}

export interface Meta {
  ai_enabled: boolean
  chat_model: string | null
  fast_model: string | null
  embedding_model: string
  jobs: number
  companies: number
  sources: { name: string; count: number; attribution: string }[]
  last_ingest: string | null
}

export interface Count {
  name: string
  count: number
}

export interface Market {
  skills: Count[]
  workplace: Count[]
  seniority: Count[]
  employment_type: Count[]
  language: Count[]
  sources: Count[]
  countries: Count[]
  companies: Count[]
  postings_per_day: { day: string; count: number }[]
  salary: { seniority: string; currency: string; count: number; median: number }[]
  llm_usage: {
    kind: string
    model: string
    calls: number
    input_tokens: number
    output_tokens: number
    p50_ms: number
  }[]
}

export interface SkillGap {
  sample: number
  have: (Count & { share: number })[]
  missing: (Count & { share: number })[]
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    credentials: 'include',
    ...init,
    headers: init?.body instanceof FormData ? init.headers : { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!response.ok) throw new ApiError(response.status, await errorMessage(response))
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') return body.detail
    if (Array.isArray(body.detail) && body.detail[0]?.msg) return String(body.detail[0].msg)
  } catch {
    /* not JSON */
  }
  return response.status === 429 ? 'Too many requests. Give it a moment.' : `Request failed (${response.status}).`
}

const json = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) })

export const api = {
  meta: () => request<Meta>('/meta'),
  me: () => request<User | null>('/auth/me'),
  signup: (body: { email: string; password: string; name: string }) => request<User>('/auth/signup', json(body)),
  login: (body: { email: string; password: string }) => request<User>('/auth/login', json(body)),
  logout: () => request<void>('/auth/logout', { method: 'POST' }),
  deleteAccount: () => request<void>('/auth/me', { method: 'DELETE' }),

  search: (body: {
    query: string
    filters: SearchFilters
    sort: Sort
    rerank: boolean
    limit?: number
    offset?: number
    ignore_inferred?: string[]
  }) => request<SearchResponse>('/search', json(body)),
  job: (id: string) => request<JobDetail>(`/jobs/${id}`),
  fit: (id: string, refresh = false) =>
    request<{ report: FitReport; model: string; cached: boolean }>(`/jobs/${id}/fit?refresh=${refresh}`, {
      method: 'POST',
    }),
  interviewPrep: (id: string) =>
    request<{ prep: { questions: InterviewQuestion[] }; model: string }>(`/jobs/${id}/interview-prep`, {
      method: 'POST',
    }),

  resume: () => request<Resume | null>('/resume'),
  uploadResume: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<Resume>('/resume', { method: 'POST', body: form })
  },
  deleteResume: () => request<void>('/resume', { method: 'DELETE' }),
  matches: () => request<JobCard[]>('/resume/matches?limit=12'),

  applications: () => request<Application[]>('/applications'),
  track: (jobId: string, body: { stage: Stage; notes?: string }) =>
    request<Application>(`/applications/${jobId}`, { method: 'PUT', body: JSON.stringify(body) }),
  untrack: (jobId: string) => request<void>(`/applications/${jobId}`, { method: 'DELETE' }),

  market: () => request<Market>('/insights/market'),
  skillGap: () => request<SkillGap>('/insights/skill-gap'),
}

/** POST a JSON body and read the server-sent event stream that comes back. */
export async function streamEvents<E>(
  path: string,
  body: unknown,
  onEvent: (event: E) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`/api${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!response.ok || !response.body) throw new ApiError(response.status, await errorMessage(response))
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let boundary = buffer.indexOf('\n\n')
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      for (const line of frame.split('\n')) {
        if (line.startsWith('data: ')) onEvent(JSON.parse(line.slice(6)) as E)
      }
      boundary = buffer.indexOf('\n\n')
    }
  }
}
