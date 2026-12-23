import { apiRequest } from '@yunshu/shared/api'

export type GrowthDays = 7 | 30 | 90
export type ActivityTone = 'primary' | 'success' | 'warning' | 'info' | 'danger'

export interface DashboardCard {
  total: number
  today_added: number
}

export interface GrowthPoint {
  date: string
  count: number
}

export interface SubjectDistributionItem {
  subject_id: number
  subject_name: string
  theme_color: string
  question_count: number
}

export interface StudentActivityItem {
  id: string
  actor_name: string
  category: string
  action_label: string
  tone: ActivityTone
  detail: string
  occurred_at: string
}

export interface AdminActivityItem {
  id: number
  actor_name: string
  action: string
  action_label: string
  tone: ActivityTone
  target: string
  outcome: string
  occurred_at: string
}

export interface DashboardOverview {
  cards: {
    subjects: DashboardCard
    questions: DashboardCard
    students: DashboardCard
    interviews: DashboardCard
  }
  user_growth: {
    days: GrowthDays
    total_in_range: number
    series: GrowthPoint[]
  }
  question_distribution: SubjectDistributionItem[]
  student_activities: StudentActivityItem[]
  admin_activities: AdminActivityItem[]
  can_view_admin_logs: boolean
}

export const dashboardApi = {
  overview(days: GrowthDays = 7, signal?: AbortSignal) {
    return apiRequest<DashboardOverview>(`/api/v1/admin/dashboard?days=${days}`, { signal })
  },
}
