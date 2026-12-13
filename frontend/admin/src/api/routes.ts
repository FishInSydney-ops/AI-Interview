import { apiRequest } from '@yunshu/shared/api'

export interface Page<Item> {
  items: Item[]
  total: number
  page: number
  page_size: number
}

export interface RouteInfo {
  id: number
  subject_id: number
  name: string
  description: string | null
  target_audience: string | null
  education_requirement: string | null
  is_enabled: boolean | number
  updated_at: string
}

export interface RouteSummary extends RouteInfo {
  subject_name: string
  subject_icon: string | null
  theme_color: string
  subject_deleted: boolean
  course_count: number
  published_count: number
  duration_minutes: number | null
  deletion_batch_id: number | null
}

export interface CourseOption {
  course_id: number
  title: string | null
  course_url: string | null
  status: 'published' | 'unpublished' | null
  total_episodes: number | null
  duration_minutes: number | null
  subject_name: string | null
}

export interface RouteCourse extends CourseOption {
  sort_order: number
  available: boolean
}

export interface CourseSelection {
  courses: RouteCourse[]
  updated_at: string
}

export interface SubjectOption {
  id: number
  name: string
}

export type CourseScope = 'subject' | 'other'

type RouteFields = {
  name: string
  description: string | null
  target_audience: string | null
  education_requirement: string | null
  is_enabled: boolean
}

const admin = '/api/v1/admin'
const routes = admin + '/routes'

function write<Result>(path: string, method: string, body?: object) {
  return apiRequest<Result>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) })
}

export const routesApi = {
  list: (query: URLSearchParams) => apiRequest<Page<RouteSummary>>(`${routes}?${query}`),
  subjects: () => apiRequest<{ subjects: SubjectOption[] }>(admin + '/route-options'),
  options: (subjectId: number, scope: CourseScope, keyword: string, page: number) =>
    apiRequest<Page<CourseOption>>(`${admin}/route-course-options?${new URLSearchParams({
      subject_id: String(subjectId), scope, keyword, page: String(page),
    })}`),
  create: (body: RouteFields & { subject_id: number }) => write<RouteInfo>(routes, 'POST', body),
  edit: (id: number, body: Partial<RouteFields> & { expected_updated_at: string }) =>
    write<RouteInfo>(`${routes}/${id}`, 'PATCH', body),
  remove: (id: number) => write<null>(`${routes}/${id}`, 'DELETE'),
  restore: (id: number) => write<RouteInfo>(`${routes}/${id}/restorations`, 'POST', {}),
  courses: (id: number) => apiRequest<CourseSelection>(`${routes}/${id}/courses`),
  replace: (id: number, courses: RouteCourse[], stamp: string) =>
    write<CourseSelection>(`${routes}/${id}/courses`, 'PUT', {
      courses: courses.map(({ course_id }, index) => ({ course_id, sort_order: index + 1 })),
      expected_updated_at: stamp,
    }),
}
