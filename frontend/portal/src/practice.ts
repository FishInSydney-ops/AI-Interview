import { apiRequest } from '@yunshu/shared/api'

export type QuestionType = 'single' | 'multiple' | 'judgment' | 'short_answer'
export type Difficulty = 'easy' | 'medium' | 'hard'
export type SessionType = 'stage' | 'random' | 'mistake'
export type SessionStatus = 'in_progress' | 'completed' | 'abandoned'
export type OrderMode = 'random' | 'sequential'

export const QUESTION_TYPE_LABELS: Record<QuestionType, string> = {
  single: '单选',
  multiple: '多选',
  judgment: '判断',
  short_answer: '简答',
}

export const DIFFICULTY_LABELS: Record<Difficulty, string> = {
  easy: '简单',
  medium: '中等',
  hard: '困难',
}

export const SESSION_TYPE_LABELS: Record<SessionType, string> = {
  stage: '阶段练习',
  random: '随机练习',
  mistake: '错题复习',
}

export const SESSION_STATUS_LABELS: Record<SessionStatus, string> = {
  in_progress: '进行中',
  completed: '已完成',
  abandoned: '已结束',
}

export type MistakeStatus = 'pending' | 'mastered'
export type MistakeLevel = 'occasional' | 'repeated' | 'frequent'

export const MISTAKE_LEVEL_LABELS: Record<MistakeLevel, string> = {
  occasional: '偶尔错误',
  repeated: '多次错误',
  frequent: '高频易错',
}

export interface MistakeItem {
  question_id: number
  error_count: number
  consecutive_correct: number
  last_wrong_at: string
  mastered: boolean
  level: MistakeLevel
  available: boolean
  subject_id: number | null
  subject_name: string | null
  stage_id: number | null
  stage_name: string | null
  difficulty: Difficulty | null
  last_wrong: PracticeAttempt
}

export interface MistakePage extends Page<MistakeItem> {
  pending_reviewable_count: number
}

export const optionLetter = (order: number) => String.fromCharCode(64 + order)

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface QuestionBankSubject {
  id: number
  name: string
  icon: string | null
  theme_color: string
  description: string | null
  sort_order: number
  stage_count: number
  question_count: number
}

export interface QuestionBankStage {
  id: number
  subject_id: number
  name: string
  icon: string | null
  sort_order: number
  is_enabled: boolean
  question_count: number
  objective_count: number
  short_answer_count: number
  is_completed?: boolean
}

export interface QuestionSummary {
  id: number
  stage_id: number
  question_type: QuestionType
  difficulty: Difficulty
  prompt: string
  tags: string[] | null
}

export interface QuestionDetailOption {
  option_order: number
  content: string
  is_correct: boolean
}

export interface QuestionDetail {
  question: QuestionSummary & {
    stage_name: string
    subject_id: number
    subject_name: string
    tags: string[]
  }
  options: QuestionDetailOption[]
  reference_answer: string | null
  explanation: string | null
}

export interface PracticeSessionSummary {
  id: number
  student_id: number
  session_type: SessionType
  stage_id: number | null
  stage_name: string | null
  subject_name: string | null
  status: SessionStatus
  question_count: number
  answered_count: number
  correct_count: number
  started_at: string
  completed_at: string | null
}

export interface AttemptOption {
  option_order: number
  content_snapshot: string
  is_correct_snapshot: boolean
  is_selected: boolean
}

export interface PracticeAttempt {
  question_id: number
  is_correct: boolean
  answered_at: string
  question_type_snapshot: QuestionType
  prompt_snapshot: string
  explanation_snapshot: string | null
  submitted_answer: string | null
  reference_answer_snapshot: string | null
  ai_score: number | null
  ai_feedback: string | null
  ai_key_points: string[]
  options: AttemptOption[]
}

export interface PracticeItem {
  question_id: number
  question_order: number
  item_status: 'pending' | 'answered' | 'removed'
  question_type: QuestionType | null
  difficulty: Difficulty | null
  attempt: PracticeAttempt | null
}

export interface PracticeSessionDetail {
  session: PracticeSessionSummary
  items: PracticeItem[]
}

export interface PresentedQuestion {
  question: {
    id: number
    stage_id: number
    stage_name: string
    subject_id: number
    subject_name: string
    question_type: QuestionType
    difficulty: Difficulty
    prompt: string
    tags: string[]
  }
  options: { option_order: number; content: string }[]
  presentation_token: string
}

export interface StudentStatistics {
  answered_count: number
  correct_count: number
  accuracy: number | null
  completed_practice_count: number
  learning_days: number
  completed_courses: number
  today_answered_count: number
  mistake_count: number
}

const base = '/api/v1/portal'

export const getQuestionBankSubjects = (signal?: AbortSignal) =>
  apiRequest<{ items: QuestionBankSubject[] }>(base + '/question-bank/subjects', { signal })

export const getSubjectStages = (
  subjectId: number,
  page = 1,
  pageSize = 50,
  signal?: AbortSignal,
  hasQuestions = false,
) =>
  apiRequest<Page<QuestionBankStage>>(
    `${base}/subjects/${subjectId}/stages?page=${page}&page_size=${pageSize}`
      + (hasQuestions ? '&has_questions=true' : ''),
    { signal },
  )

export const getStageQuestions = (
  stageId: number,
  params: { question_type?: string; difficulty?: string; keyword?: string; page?: number; page_size?: number },
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams({
    page: String(params.page ?? 1),
    page_size: String(params.page_size ?? 15),
  })
  if (params.question_type) query.set('question_type', params.question_type)
  if (params.difficulty) query.set('difficulty', params.difficulty)
  if (params.keyword?.trim()) query.set('keyword', params.keyword.trim())
  return apiRequest<Page<QuestionSummary>>(`${base}/stages/${stageId}/questions?${query}`, { signal })
}

export const getQuestionDetail = (questionId: number, signal?: AbortSignal) =>
  apiRequest<QuestionDetail>(`${base}/questions/${questionId}`, { signal })

export const getStudentStatistics = (signal?: AbortSignal) =>
  apiRequest<StudentStatistics>(`${base}/me/statistics`, { signal })

export const createPracticeSession = (payload: {
  session_type: SessionType
  stage_id?: number
  question_id?: number
  order_mode?: OrderMode
  question_type?: QuestionType
  question_limit?: number
}) =>
  apiRequest<PracticeSessionSummary>(`${base}/practice-sessions`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })

export const getMistakes = (
  params: {
    status?: MistakeStatus | ''
    level?: MistakeLevel | ''
    subject_id?: number | ''
    question_type?: QuestionType | ''
    keyword?: string
    page?: number
    page_size?: number
  },
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams({
    page: String(params.page ?? 1),
    page_size: String(params.page_size ?? 15),
  })
  if (params.status) query.set('status', params.status)
  if (params.level) query.set('level', params.level)
  if (params.subject_id) query.set('subject_id', String(params.subject_id))
  if (params.question_type) query.set('question_type', params.question_type)
  if (params.keyword?.trim()) query.set('keyword', params.keyword.trim())
  return apiRequest<MistakePage>(`${base}/mistakes?${query}`, { signal })
}

export const removeMistake = (questionId: number) =>
  apiRequest<null>(`${base}/mistakes/${questionId}`, { method: 'DELETE' })

export const listPracticeSessions = (params?: { status?: SessionStatus; page?: number; page_size?: number }) => {
  const query = new URLSearchParams({
    page: String(params?.page ?? 1),
    page_size: String(params?.page_size ?? 10),
  })
  if (params?.status) query.set('status', params.status)
  return apiRequest<Page<PracticeSessionSummary>>(`${base}/practice-sessions?${query}`)
}

export const getPracticeSession = (sessionId: number) =>
  apiRequest<PracticeSessionDetail>(`${base}/practice-sessions/${sessionId}`)

export const abandonPracticeSession = (sessionId: number) =>
  apiRequest<PracticeSessionSummary>(`${base}/practice-sessions/${sessionId}/abandonment`, {
    method: 'POST',
    body: JSON.stringify({}),
  })

export const presentPracticeQuestion = (sessionId: number, questionId: number) =>
  apiRequest<PresentedQuestion>(`${base}/practice-sessions/${sessionId}/items/${questionId}/presentations`, {
    method: 'POST',
    body: JSON.stringify({}),
  })

export const submitPracticeAnswer = (
  sessionId: number,
  questionId: number,
  payload: { presentation_token: string; selected_orders?: number[]; submitted_answer?: string },
) =>
  apiRequest<{ attempt: PracticeAttempt; session: PracticeSessionSummary }>(
    `${base}/practice-sessions/${sessionId}/items/${questionId}/answers`,
    { method: 'POST', body: JSON.stringify(payload) },
  )
