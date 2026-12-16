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
