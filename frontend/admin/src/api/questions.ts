import { apiRequest } from '@yunshu/shared/api'

export const kinds = { single: '单选', multiple: '多选', judgment: '判断', short_answer: '简答' } as const
export const difficulties = { easy: '简单', medium: '中等', hard: '困难' } as const
export const statuses = { draft: '草稿', published: '审核通过（已上架）', unpublished: '已下架' } as const
export type Kind = keyof typeof kinds
export type Difficulty = keyof typeof difficulties
export type Status = keyof typeof statuses

export interface QuestionOption {
  option_order: number
  content: string
  is_correct: boolean
}

export interface QuestionRow {
  id: number
  stage_id: number
  question_type: Kind
  difficulty: Difficulty
  prompt: string
  status: Status
  tags: string[] | null
  updated_at: string
  deleted_at: string | null
  subject_name: string
  stage_name: string
}

export interface QuestionDetail extends Omit<QuestionRow, 'subject_name' | 'stage_name'> {
  explanation: string | null
  reference_answer: string | null
  reference_source: string | null
  options: QuestionOption[]
}

export interface StageOption {
  id: number
  name: string
  subject_id: number
  subject_name: string
  is_enabled: number
}

export interface ImportPreview {
  preview_token: string | null
  ready_count: number
  duplicate_count: number
  invalid_count: number
  rows: {
    row: number; prompt: string; subject: string; stage: string; question_type: Kind | null;
    state: 'ready' | 'duplicate' | 'invalid'; message: string
  }[]
}

type QuestionFields = Pick<QuestionDetail, 'difficulty' | 'prompt' | 'reference_answer' | 'explanation' | 'reference_source' | 'tags' | 'options'>

const admin = '/api/v1/admin'
const base = admin + '/questions'

function write<Result>(path: string, method: string, body?: object) {
  return apiRequest<Result>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) })
}

export const questionsApi = {
  list: (query: URLSearchParams) => apiRequest<{ items: QuestionRow[]; total: number }>(`${base}?${query}`),
  stages: () => apiRequest<{ stages: StageOption[] }>(admin + '/question-options'),
  detail: (id: number) => apiRequest<QuestionDetail>(`${base}/${id}`),
  create: (values: QuestionFields & { stage_id: number; question_type: Kind }) =>
    write<QuestionDetail>(base, 'POST', values),
  edit: (id: number, values: QuestionFields & { expected_updated_at: string }) =>
    write<QuestionDetail>(`${base}/${id}`, 'PATCH', values),
  publish: (id: number) => write<QuestionDetail>(`${base}/${id}/publications`, 'POST', {}),
  unpublish: (id: number) => write<QuestionDetail>(`${base}/${id}/publication`, 'DELETE'),
  remove: (id: number) => write<null>(`${base}/${id}`, 'DELETE'),
  restore: (id: number) => write<QuestionDetail>(`${base}/${id}/restorations`, 'POST', {}),
  preview: (file: File) => apiRequest<ImportPreview>(admin + '/question-import-previews', {
    method: 'POST', body: file, headers: { 'X-File-Name': encodeURIComponent(file.name) },
  }),
  confirm: (preview_token: string) => write<{ created_count: number; duplicate_count: number; invalid_count: number }>(
    admin + '/question-imports', 'POST', { preview_token },
  ),
}
