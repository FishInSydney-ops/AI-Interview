import { ApiError, apiRequest } from '@yunshu/shared/api'

export type InterviewDifficulty = 'easy' | 'medium' | 'hard'
export type InterviewPhase = 'intro' | 'question' | 'followup' | 'completed'
export type InterviewStatus = 'in_progress' | 'completed' | 'abandoned'
export type InterviewItemStatus = 'pending' | 'asking' | 'followup' | 'answered' | 'skipped'
export type InterviewMessageType =
  | 'intro_prompt'
  | 'intro_answer'
  | 'question'
  | 'answer'
  | 'followup_question'
  | 'followup_answer'
  | 'evaluation'
  | 'closing'

export const INTERVIEW_DIFFICULTY_LABELS: Record<InterviewDifficulty, string> = {
  easy: '简单',
  medium: '中等',
  hard: '困难',
}

export const INTERVIEW_DIFFICULTY_DESCS: Record<InterviewDifficulty, { title: string; desc: string }> = {
  easy: { title: '基础面试', desc: '适合初学者，考察基础知识掌握程度，题目较为基础' },
  medium: { title: '进阶面试', desc: '适合有 1–3 年经验，考察实际应用能力和项目经验' },
  hard: { title: '高级面试', desc: '适合资深开发者，考察架构设计和深度技术理解' },
}

export const INTERVIEW_STATUS_LABELS: Record<InterviewStatus, string> = {
  in_progress: '进行中',
  completed: '已完成',
  abandoned: '已放弃',
}

export interface InterviewDirection {
  id: number
  name: string
  icon: string | null
  theme_color: string
  description: string | null
  question_count: number
  easy_count: number
  medium_count: number
  hard_count: number
}

export interface InterviewSessionSummary {
  id: number
  student_id: number
  subject_id: number
  subject_name_snapshot: string
  difficulty: InterviewDifficulty
  requested_count: number
  question_count: number
  answer_timeout_seconds: number
  has_intro: boolean
  phase: InterviewPhase
  current_order: number
  status: InterviewStatus
  elapsed_seconds: number
  total_score: number | null
  accuracy_rate: number | null
  answered_count: number
  started_at: string
  completed_at: string | null
  updated_at: string
}

export interface InterviewConfig {
  directions: InterviewDirection[]
  question_count_options: number[]
  answer_timeout_seconds: number
  daily_quota: number
  today_used_count: number | null
  today_remaining_count: number | null
  will_ask_intro: boolean | null
  active_session: InterviewSessionSummary | null
  ai_configured: boolean
}

export interface InterviewFollowup {
  question: string
  answer: string | null
}

export interface InterviewItem {
  question_order: number
  topic: string | null
  difficulty: InterviewDifficulty
  status: InterviewItemStatus
  short_title: string | null
  prompt: string | null
  initial_answer: string | null
  followup_question: string | null
  followup_answer: string | null
  followup_count: number
  followups: InterviewFollowup[]
  ai_score: number | null
  ai_feedback: string | null
  ai_key_points: string[]
  reference_answer: string | null
}

export interface InterviewMessage {
  id: number
  item_order: number | null
  role: 'ai' | 'user'
  message_type: InterviewMessageType
  content: string
  score: number | null
  created_at: string
}

export interface InterviewSessionDetail {
  session: InterviewSessionSummary
  items: InterviewItem[]
  messages: InterviewMessage[]
  average_score: number | null
}

export interface SendMessageResult extends InterviewSessionDetail {
  new_messages: InterviewMessage[]
  completed: boolean
}

export interface InterviewReportData {
  summary: string
  dimensions: { name: string; score: number }[]
  strengths: string[]
  weaknesses: { issue: string; advice: string }[]
  suggestions: string[]
  improvement_cards: {
    questions: string
    courses: string
    retry: string
  }
}

export interface InterviewTrend {
  previous_session_id: number
  previous_score: number
  delta: number
}

export interface InterviewReportResponse {
  session: InterviewSessionSummary
  trend: InterviewTrend | null
  report: InterviewReportData
  items: InterviewItem[]
  messages: InterviewMessage[]
}

export interface InterviewHistoryStats {
  total_count: number
  avg_score: number | null
  best_score: number | null
  total_duration_seconds: number
}

export interface InterviewHistoryPage {
  items: InterviewSessionSummary[]
  total: number
  page: number
  page_size: number
  stats: InterviewHistoryStats
}

const base = '/api/v1/portal/interviews'
// Unified post-interview batch grading + report generation can take longer than 15s.
const LLM_TIMEOUT_MS = 120000

export const formatDuration = (seconds: number) => {
  const safe = Math.max(0, Math.floor(seconds))
  const m = Math.floor(safe / 60).toString().padStart(2, '0')
  const s = (safe % 60).toString().padStart(2, '0')
  return `${m}:${s}`
}

export const formatDurationText = (seconds: number) => {
  const safe = Math.max(0, Math.floor(seconds))
  if (safe < 60) return `${safe}秒`
  const h = Math.floor(safe / 3600)
  const m = Math.floor((safe % 3600) / 60)
  if (h > 0) return `${h}小时${m}分钟`
  return `${m}分钟`
}

export const formatTotalHours = (seconds: number) => {
  const safe = Math.max(0, seconds)
  if (safe < 60) return '0min'
  if (safe < 3600) return `${Math.round(safe / 60)}min`
  return `${(safe / 3600).toFixed(1)}h`
}

export const formatShanghaiTime = (iso: string) =>
  new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(iso)).replace(/\//g, '-')

export const scoreLevel = (score10: number) => (score10 >= 8 ? 'good' : score10 >= 6 ? 'medium' : 'poor')

export const score100Level = (score100: number) =>
  score100 >= 90 ? 'excellent' : score100 >= 80 ? 'good' : score100 >= 60 ? 'average' : 'poor'

export const getInterviewConfig = (signal?: AbortSignal) =>
  apiRequest<InterviewConfig>(`${base}/config`, { signal })

export const createInterviewSession = (payload: {
  subject_id: number
  difficulty: InterviewDifficulty
  question_count: number
}) =>
  apiRequest<InterviewSessionDetail>(base, {
    method: 'POST',
    body: JSON.stringify(payload),
  })

export const getInterviewSession = (sessionId: number, signal?: AbortSignal) =>
  apiRequest<InterviewSessionDetail>(`${base}/${sessionId}`, { signal })

export const sendInterviewMessage = (
  sessionId: number,
  payload: { content: string; elapsed_seconds: number },
) =>
  apiRequest<SendMessageResult>(`${base}/${sessionId}/messages`, {
    method: 'POST',
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(LLM_TIMEOUT_MS),
  })

export const finishInterviewSession = (sessionId: number, elapsedSeconds: number) =>
  apiRequest<{ session: InterviewSessionSummary; report_ready: boolean }>(
    `${base}/${sessionId}/finish`,
    {
      method: 'POST',
      body: JSON.stringify({ elapsed_seconds: elapsedSeconds }),
      signal: AbortSignal.timeout(LLM_TIMEOUT_MS),
    },
  )

export const abandonInterviewSession = (sessionId: number) =>
  apiRequest<InterviewSessionSummary>(`${base}/${sessionId}/abandon`, {
    method: 'POST',
    body: JSON.stringify({}),
  })

export const syncInterviewProgress = (sessionId: number, elapsedSeconds: number) =>
  apiRequest<{ elapsed_seconds: number }>(`${base}/${sessionId}/progress`, {
    method: 'PATCH',
    body: JSON.stringify({ elapsed_seconds: elapsedSeconds }),
  })

export const listInterviewHistory = (
  params: { status?: InterviewStatus | ''; subject_id?: number | ''; page?: number; page_size?: number },
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams({
    page: String(params.page ?? 1),
    page_size: String(params.page_size ?? 10),
  })
  if (params.status) query.set('status', params.status)
  if (params.subject_id) query.set('subject_id', String(params.subject_id))
  return apiRequest<InterviewHistoryPage>(`${base}?${query}`, { signal })
}

export const getInterviewReport = (sessionId: number, signal?: AbortSignal) =>
  apiRequest<InterviewReportResponse>(`${base}/${sessionId}/report`, { signal })

export async function downloadInterviewReportPdf(sessionId: number, filename?: string): Promise<void> {
  const response = await fetch(`${base}/${sessionId}/report.pdf`, {
    method: 'GET',
    credentials: 'same-origin',
    signal: AbortSignal.timeout(30000),
  })
  if (!response.ok) {
    let message = '报告下载失败，请稍后重试'
    let code = 'DOWNLOAD_FAILED'
    let requestId = ''
    try {
      const err = await response.json()
      if (err?.message) message = err.message
      if (err?.code) code = err.code
      if (err?.request_id) requestId = err.request_id
    } catch {
      // Ignore non-JSON error body
    }
    throw new ApiError(message, response.status, code, requestId)
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename || `ai-interview-report-${sessionId}.pdf`
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
