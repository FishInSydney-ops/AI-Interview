import { apiRequest } from '@yunshu/shared/api'

export interface HomeData {
  subject_count: number
  stage_count: number
  question_count: number
  interview_question_count: number
  stages: {
    id: number
    name: string
    subject_id: number
    subject_name: string
    question_count: number
  }[]
}

export const getHome = (signal: AbortSignal) => apiRequest<HomeData>('/api/v1/portal/home', { signal })

export interface Student {
  id: number
  username: string
  nickname: string | null
  phone: string | null
  email: string | null
  created_at: string
}
export type StudentDetails = Pick<Student, 'nickname' | 'phone' | 'email'>
type Session = { purpose: 'normal' | 'password_reset'; expires_at: string }
const portal = '/api/v1/portal'
const post = (data: object) => ({ method: 'POST', body: JSON.stringify(data) })

export const register = (username: string, password: string) =>
  apiRequest<Pick<Student, 'username' | 'id'>>(portal + '/auth/registrations', post({ username, password }))
export const login = (username: string, password: string) =>
  apiRequest<Session>(portal + '/auth/sessions', post({ username, password }))
export const logout = () => apiRequest<null>(portal + '/auth/session', { method: 'DELETE' })
export const changePassword = (new_password: string, current_password?: string) =>
  apiRequest<null>(portal + '/auth/password', post({ new_password, current_password }))
export const getProfile = () => apiRequest<Student>(portal + '/me', { signal: AbortSignal.timeout(5000) })
export const saveProfile = (changes: Partial<StudentDetails>) =>
  apiRequest<Student>(portal + '/me', { ...post(changes), method: 'PATCH' })
