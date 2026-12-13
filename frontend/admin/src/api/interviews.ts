import { apiRequest } from '@yunshu/shared/api'
import type { Difficulty, Status } from './questions'

export interface InterviewOptions {
  subjects: { id: number; name: string }[]
  topics: { name: string; count: number; configured: boolean }[]
}
interface Labels {
  topic: string | null
  difficulty: Difficulty
}
interface Content {
  prompt: string
  reference_answer: string | null
}
export interface InterviewRow extends Labels {
  id: number
  subject_id: number
  subject_name: string
  prompt: string
  status: Status
  source_file: string | null
  source_page: number | null
  source_seq: number | null
  tags: string[] | null
  updated_at: string
}
export interface InterviewDetail extends InterviewRow, Content {}
interface Selection extends Content { seq: number }
export interface Candidate extends Selection {
  page: number
  duplicate: boolean
  review: boolean
  selected: boolean
}
type Batch = Labels & { tags: string[] }
const admin = '/api/v1/admin'
const base = admin + '/interview-questions'

function write<T>(path: string, method: string, data?: object) {
  return apiRequest<T>(path, { method, body: data && JSON.stringify(data) })
}

export function parseTags(text: string) {
  const tags = [...new Set(text.split(/[,，、;；\n]/).map(tag => tag.trim()).filter(Boolean))]
  if (tags.length > 40 || tags.some(tag => tag.length > 128)) throw new Error('最多 40 个标签，每个不超过 128 字')
  return tags
}

export const interviews = {
  options: (id: number | '') => apiRequest<InterviewOptions>(admin + '/interview-options' + (id ? '?subject_id=' + id : '')),
  list: (query: URLSearchParams) => apiRequest<{ items: InterviewRow[]; total: number }>(base + '?' + query),
  detail: (id: number) => apiRequest<InterviewDetail>(base + '/' + id),
  create: (body: Batch & Content & { subject_id: number }) => write<InterviewDetail>(base, 'POST', body),
  edit: (id: number, body: Labels & { expected_updated_at: string }) => write<InterviewDetail>(base + '/' + id, 'PATCH', body),
  publish: (id: number) => write<InterviewDetail>(base + '/' + id + '/publications', 'POST', {}),
  unpublish: (id: number) => write<InterviewDetail>(base + '/' + id + '/publication', 'DELETE'),
  remove: (id: number) => write<null>(base + '/' + id, 'DELETE'),
  preview: (id: number, file: File) => apiRequest<{ preview_token: string; rows: Omit<Candidate, 'selected'>[] }>(
    admin + '/interview-import-previews?subject_id=' + id, {
      method: 'POST', body: file, headers: { 'X-File-Name': encodeURIComponent(file.name) },
      signal: AbortSignal.timeout(60000),
    }),
  confirm: (body: Batch & { preview_token: string; rows: Selection[] }) =>
    write<{ created_count: number; duplicate_count: number }>(admin + '/interview-imports', 'POST', body),
}
