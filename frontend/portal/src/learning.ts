import { apiRequest } from '@yunshu/shared/api'

export interface Subject {
  id: number
  name: string
  icon: string | null
  theme_color: string
  route_count: number
}
export interface LearningRoute {
  id: number
  subject_id: number
  name: string
  description: string | null
  target_audience: string | null
  education_requirement: string | null
}
export interface Course {
  id: number
  title: string
  subject_name: string
  course_url: string
  cover_url: string | null
  total_episodes: number
  duration_minutes: number | null
  completed_count?: number
}
export interface RouteDetail { route: LearningRoute; courses: Course[] }
export interface Progress {
  course_id: number
  total_episodes: number
  completed_count: number
  completed_numbers: number[]
  is_completed: boolean
}
interface Page<T> { items: T[]; total: number }
const base = '/api/v1/portal'
async function list<T>(path: string, signal: AbortSignal) {
  const rows: T[] = []
  for (let page = 1; ; page++) {
    const data = await apiRequest<Page<T>>(base + path + '?page_size=100&page=' + page, { signal })
    rows.push(...data.items)
    if (!data.items.length || rows.length >= data.total) return rows
  }
}
export const getSubjects = (signal: AbortSignal) => list<Subject>('/subjects', signal)
export const getRoutes = (id: number, signal: AbortSignal) => list<LearningRoute>('/subjects/' + id + '/routes', signal)
export const getRouteDetail = (id: number, signal: AbortSignal) =>
  apiRequest<RouteDetail>(base + '/routes/' + id, { signal })
const episodes = (id: number) => base + '/courses/' + id + '/episodes'
export const getProgress = (id: number) => apiRequest<Progress>(episodes(id))
export const markEpisode = (id: number, number: number, completed: boolean) =>
  apiRequest<Progress>(episodes(id) + '/' + number, { method: 'PUT', body: JSON.stringify({ completed }) })

export function duration(minutes: number | null) {
  if (minutes === null) return '时长未录入'
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return (hours ? hours + ' 小时' : '') + (rest || !hours ? ' ' + rest + ' 分钟' : '')
}

export function selectionId(value: unknown) {
  return typeof value === 'string' && /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value))
    ? Number(value) : undefined
}
