import { apiRequest } from '@yunshu/shared/api'

export type StudentAction = 'enable' | 'disable' | 'delete'
export interface StudentFilter {
  keyword: string
  enabled: 0 | 1 | null
}
export interface Student {
  id: number
  username: string
  nickname: string | null
  phone: string | null
  enabled: boolean
  created_at: string
  statistics: {
    learning_days: number
    completed_courses: number
    completed_practice_count: number
    answered_count: number
    correct_count: number
    accuracy: number | null
    interview_count: number | null
  }
}
export interface StudentDetail extends Student {
  email: string | null
  last_login_at: string | null
}

const admin = '/api/v1/admin'
const base = admin + '/students'
export const students = {
  list(filter: StudentFilter, page: number, size: number) {
    const params = new URLSearchParams({ keyword: filter.keyword, page: String(page), page_size: String(size) })
    if (filter.enabled !== null) params.set('enabled', String(filter.enabled))
    return apiRequest<{ items: Student[]; total: number }>(base + '?' + params)
  },
  detail: (id: number) => apiRequest<StudentDetail>(base + '/' + id),
  change: (action: StudentAction, ids: number[]) => apiRequest<{ changed_count: number }>(
    admin + '/student-batches', { method: 'POST', body: JSON.stringify({ action, ids }) }),
  issue: (id: number) => apiRequest<{ temporary_password: string }>(
    base + '/' + id + '/temporary-passwords', { method: 'POST', body: '{}' }),
  async exportCsv(filter: StudentFilter) {
    const response = await fetch(admin + '/student-exports', {
      method: 'POST', credentials: 'same-origin', body: JSON.stringify(filter),
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
      signal: AbortSignal.timeout(30000),
    })
    if (!response.ok || !response.headers.get('content-type')?.startsWith('text/csv')) {
      const body = await response.json().catch(() => null)
      throw new Error(body?.message || '导出失败，请稍后重试')
    }
    const link = document.createElement('a')
    link.href = URL.createObjectURL(await response.blob())
    link.download = '学员列表.csv'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  },
}
