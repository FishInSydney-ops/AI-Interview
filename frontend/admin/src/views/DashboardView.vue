<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  dashboardApi,
  type ActivityTone,
  type DashboardOverview,
  type GrowthDays,
} from '../api/dashboard'
import { useAdminAuth } from '../stores/auth'

const auth = useAdminAuth()
const router = useRouter()

const can = (permission: string) =>
  Boolean(auth.session?.is_super || auth.session?.permissions.includes(permission))
const canViewDashboard = computed(() => can('dashboard:view'))
const canManageRoutes = computed(() => can('route:view'))
const canCreateRoute = computed(() => can('route:view') && can('route:create'))
const canViewCourses = computed(() => can('course:view'))

const rangeOptions: GrowthDays[] = [7, 30, 90]
const days = ref<GrowthDays>(7)
const overview = ref<DashboardOverview | null>(null)
const loading = ref(false)
const error = ref('')
const activityTab = ref<'student' | 'admin'>('student')
const showAllSubjects = ref(false)

const chartWrap = ref<HTMLElement>()
const chartWidth = ref(640)
const chartHeight = 252
const hoveredIndex = ref<number | null>(null)
let resizeObserver: ResizeObserver | undefined
let requestSeq = 0

async function load(targetDays: GrowthDays = days.value) {
  if (!canViewDashboard.value) return
  const seq = ++requestSeq
  loading.value = true
  error.value = ''
  try {
    const data = await dashboardApi.overview(targetDays)
    if (seq !== requestSeq) return
    overview.value = data
    if (!data.can_view_admin_logs && activityTab.value === 'admin') {
      activityTab.value = 'student'
    }
    hoveredIndex.value = null
  } catch (reason) {
    if (seq !== requestSeq) return
    error.value = reason instanceof Error ? reason.message : '数据看板加载失败，请稍后重试'
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

function selectRange(target: GrowthDays) {
  if (days.value === target && !error.value) return
  days.value = target
  void load(target)
}

function formatTrend(todayAdded: number) {
  return todayAdded > 0 ? `↑ 今日 +${todayAdded.toLocaleString()}` : '今日暂无新增'
}

const statCards = computed(() => {
  const cards = overview.value?.cards
  return [
    {
      key: 'subjects',
      label: '学科数量',
      icon: '🎓',
      colorClass: 'purple',
      total: cards?.subjects.total ?? 0,
      today: cards?.subjects.today_added ?? 0,
    },
    {
      key: 'questions',
      label: '题目数量',
      icon: '📚',
      colorClass: 'green',
      total: cards?.questions.total ?? 0,
      today: cards?.questions.today_added ?? 0,
    },
    {
      key: 'students',
      label: '注册用户',
      icon: '👥',
      colorClass: 'blue',
      total: cards?.students.total ?? 0,
      today: cards?.students.today_added ?? 0,
    },
    {
      key: 'interviews',
      label: 'AI面试次数',
      icon: '🤖',
      colorClass: 'orange',
      total: cards?.interviews.total ?? 0,
      today: cards?.interviews.today_added ?? 0,
    },
  ]
})

// ============================
// 用户增长平滑折线图
// ============================
interface PlotPoint {
  x: number
  y: number
  date: string
  count: number
}

const margin = { left: 42, right: 16, top: 24, bottom: 30 }
const drawWidth = computed(() => Math.max(120, chartWidth.value - margin.left - margin.right))
const drawHeight = chartHeight - margin.top - margin.bottom

const series = computed(() => overview.value?.user_growth.series ?? [])
const maxValue = computed(() => {
  const peak = series.value.reduce((max, item) => Math.max(max, item.count), 0)
  return Math.max(4, Math.ceil(peak * 1.2))
})

const yTicks = computed(() => {
  const max = maxValue.value
  const steps = 4
  return Array.from({ length: steps + 1 }, (_, i) => {
    const ratio = i / steps
    return {
      y: margin.top + drawHeight * ratio,
      label: Math.round(max * (1 - ratio)),
    }
  })
})

const plotPoints = computed<PlotPoint[]>(() => {
  const items = series.value
  if (!items.length) return []
  const stepX = items.length === 1 ? drawWidth.value / 2 : drawWidth.value / (items.length - 1)
  return items.map((item, idx) => ({
    x: margin.left + idx * stepX,
    y: margin.top + drawHeight - (item.count / maxValue.value) * drawHeight,
    date: item.date,
    count: item.count,
  }))
})

function buildSmoothCurve(points: PlotPoint[]) {
  if (!points.length) return ''
  if (points.length === 1) return `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`
  let d = `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = i > 0 ? points[i - 1] : points[i]
    const p1 = points[i]
    const p2 = points[i + 1]
    const p3 = i + 2 < points.length ? points[i + 2] : points[i + 1]
    const cp1x = p1.x + (p2.x - p0.x) / 6
    const cp1y = p1.y + (p2.y - p0.y) / 6
    const cp2x = p2.x - (p3.x - p1.x) / 6
    const cp2y = p2.y - (p3.y - p1.y) / 6
    d += ` C ${cp1x.toFixed(1)} ${cp1y.toFixed(1)}, ${cp2x.toFixed(1)} ${cp2y.toFixed(1)}, ${p2.x.toFixed(1)} ${p2.y.toFixed(1)}`
  }
  return d
}

const curvePath = computed(() => buildSmoothCurve(plotPoints.value))
const areaPath = computed(() => {
  const pts = plotPoints.value
  if (!pts.length) return ''
  const bottomY = (margin.top + drawHeight).toFixed(1)
  const curve = curvePath.value
  return `M ${pts[0].x.toFixed(1)} ${bottomY} L ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)} ${curve.replace(/^M\s+[\d.]+\s+[\d.]+/, '')} L ${pts[pts.length - 1].x.toFixed(1)} ${bottomY} Z`
})

const shortDate = (iso: string) => iso.slice(5)
const xLabels = computed(() => {
  const pts = plotPoints.value
  if (!pts.length) return []
  const maxLabels = days.value === 7 ? 7 : 8
  const step = Math.max(1, Math.ceil(pts.length / maxLabels))
  return pts
    .map((pt, idx) => ({ idx, x: pt.x, label: shortDate(pt.date) }))
    .filter((_, idx) => idx % step === 0 || idx === pts.length - 1)
})

const activePoint = computed(() =>
  hoveredIndex.value === null ? null : plotPoints.value[hoveredIndex.value] ?? null,
)
const tooltipBox = computed(() => {
  const pt = activePoint.value
  if (!pt) return null
  const width = 112
  const height = 42
  let x = pt.x - width / 2
  let y = pt.y - height - 14
  if (x < 4) x = 4
  if (x + width > chartWidth.value - 4) x = chartWidth.value - width - 4
  if (y < 4) y = pt.y + 14
  return { x, y, width, height, cx: x + width / 2, pt }
})

// ============================
// 题目学科分布
// ============================
const rawDistribution = computed(() => overview.value?.question_distribution ?? [])
const totalDistributedQuestions = computed(() =>
  rawDistribution.value.reduce((sum, item) => sum + item.question_count, 0),
)
const distributionRows = computed(() => {
  const all = rawDistribution.value
  const total = totalDistributedQuestions.value
  const percent = (count: number) => (total > 0 ? Math.round((count / total) * 1000) / 10 : 0)
  if (showAllSubjects.value || all.length <= 5) {
    return all.map(item => ({
      key: `subject-${item.subject_id}`,
      label: item.subject_name,
      color: item.theme_color || '#667eea',
      count: item.question_count,
      percent: percent(item.question_count),
    }))
  }
  const top = all.slice(0, 5)
  const restCount = all.slice(5).reduce((sum, item) => sum + item.question_count, 0)
  const rows = top.map(item => ({
    key: `subject-${item.subject_id}`,
    label: item.subject_name,
    color: item.theme_color || '#667eea',
    count: item.question_count,
    percent: percent(item.question_count),
  }))
  if (restCount > 0 || all.length > 5) {
    rows.push({
      key: 'others',
      label: `其他（${all.length - 5} 个学科）`,
      color: '#a8b3cf',
      count: restCount,
      percent: percent(restCount),
    })
  }
  return rows
})

// ============================
// 最近活动
// ============================
const avatarGradients = [
  'linear-gradient(135deg, #667eea, #764ba2)',
  'linear-gradient(135deg, #43e97b, #38b2ac)',
  'linear-gradient(135deg, #fa709a, #f6ad55)',
  'linear-gradient(135deg, #4facfe, #00c6fb)',
]

function avatarStyle(name: string) {
  let hash = 0
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) % avatarGradients.length
  return { background: avatarGradients[Math.abs(hash) % avatarGradients.length] }
}

function actorInitial(name: string) {
  return Array.from((name || '用').trim())[0]?.toUpperCase() || '用'
}

const shanghaiFull = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})
const shanghaiTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})
const shanghaiDay = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

function formatFullTime(iso: string) {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : shanghaiFull.format(date)
}

function formatRelativeTime(iso: string) {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const diffMs = Date.now() - date.getTime()
  const diffMin = Math.floor(diffMs / 60000)
  if (diffMs >= 0 && diffMin < 1) return '刚刚'
  if (diffMs >= 0 && diffMin < 60) return `${diffMin}分钟前`
  const diffHour = Math.floor(diffMin / 60)
  if (diffMs >= 0 && diffHour < 24) return `${diffHour}小时前`
  const yesterday = shanghaiDay.format(new Date(Date.now() - 86400000))
  if (shanghaiDay.format(date) === yesterday) return `昨天 ${shanghaiTime.format(date)}`
  return shanghaiFull.format(date)
}

const displayedActivities = computed(() => {
  if (!overview.value) return []
  if (activityTab.value === 'admin' && overview.value.can_view_admin_logs) {
    return overview.value.admin_activities.map(item => ({
      id: `admin-${item.id}`,
      actor_name: item.actor_name,
      action_label: item.action_label,
      tone: item.tone as ActivityTone,
      detail: item.outcome === 'success' ? item.target : `${item.target}（${item.outcome}）`,
      occurred_at: item.occurred_at,
    }))
  }
  return overview.value.student_activities.map(item => ({
    id: item.id,
    actor_name: item.actor_name,
    action_label: item.action_label,
    tone: item.tone as ActivityTone,
    detail: item.detail,
    occurred_at: item.occurred_at,
  }))
})

function syncChartSize() {
  if (!chartWrap.value) return
  const width = Math.floor(chartWrap.value.clientWidth)
  if (width > 0) chartWidth.value = width
}

function bindObserver() {
  resizeObserver?.disconnect()
  if (!chartWrap.value) return
  syncChartSize()
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(syncChartSize)
    resizeObserver.observe(chartWrap.value)
  }
}

watch(
  () => overview.value !== null,
  async ready => {
    if (ready) {
      await nextTick()
      bindObserver()
    }
  },
)

onMounted(async () => {
  if (canViewDashboard.value) {
    await load(days.value)
    await nextTick()
    bindObserver()
  }
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
})
</script>

<template>
  <section class="dashboard-page">
    <div v-if="!canViewDashboard" class="permission-empty">
      <strong>暂无数据看板访问权限</strong>
      <p>请联系超级管理员在「角色管理」中为您授权「数据看板 · 查看」。</p>
    </div>

    <template v-else>
      <div v-if="error" class="error-banner" role="alert">
        <span>{{ error }}</span>
        <button type="button" :disabled="loading" @click="load(days)">重试</button>
      </div>

      <!-- 统计卡片 -->
      <div class="stats-grid" :aria-busy="loading">
        <article v-for="card in statCards" :key="card.key" class="stat-card">
          <div class="stat-icon" :class="card.colorClass" aria-hidden="true">{{ card.icon }}</div>
          <div class="stat-info">
            <h3>{{ overview ? card.total.toLocaleString() : '—' }}</h3>
            <p>{{ card.label }}</p>
            <div class="stat-trend" :class="card.today > 0 ? 'up' : 'flat'">
              {{ overview ? formatTrend(card.today) : '加载中…' }}
            </div>
          </div>
        </article>
      </div>

      <!-- 快捷操作 -->
      <div class="quick-bar">
        <div class="quick-actions">
          <button
            v-if="canManageRoutes"
            type="button"
            class="btn btn-primary"
            @click="router.push('/routes')"
          >
            <span aria-hidden="true">🗺️</span> 管理学习路线
          </button>
          <button
            v-if="canCreateRoute"
            type="button"
            class="btn btn-secondary"
            @click="router.push({ path: '/routes', query: { action: 'create' } })"
          >
            <span aria-hidden="true">➕</span> 创建新路线
          </button>
          <button
            v-if="canViewCourses"
            type="button"
            class="btn btn-secondary"
            @click="router.push('/courses')"
          >
            <span aria-hidden="true">🎬</span> B站课程库
          </button>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" :disabled="loading" @click="load(days)">
          {{ loading ? '刷新中…' : '刷新数据' }}
        </button>
      </div>

      <!-- 图表区域 -->
      <div class="chart-row">
        <article class="card chart-card">
          <div class="card-header">
            <div class="card-title-group">
              <h3 class="card-title">用户增长趋势</h3>
              <span v-if="overview" class="card-subtitle">
                近 {{ overview.user_growth.days }} 天累计新增
                {{ overview.user_growth.total_in_range.toLocaleString() }} 人
              </span>
            </div>
            <div class="chart-filter" role="group" aria-label="时间范围">
              <button
                v-for="option in rangeOptions"
                :key="option"
                type="button"
                class="filter-btn"
                :class="{ active: days === option }"
                :aria-pressed="days === option"
                @click="selectRange(option)"
              >
                {{ option }}天
              </button>
            </div>
          </div>
          <div class="chart-body">
            <div v-if="loading && !overview" class="panel-state" role="status">正在加载趋势数据…</div>
            <div v-else ref="chartWrap" class="line-chart-container">
              <svg
                class="line-chart-svg"
                :viewBox="`0 0 ${chartWidth} ${chartHeight}`"
                :width="chartWidth"
                :height="chartHeight"
                role="img"
                :aria-label="`近 ${days} 天注册用户增长趋势折线图`"
              >
                <defs>
                  <linearGradient id="dashboardAreaGradient" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stop-color="#667eea" stop-opacity="0.28" />
                    <stop offset="100%" stop-color="#667eea" stop-opacity="0.02" />
                  </linearGradient>
                  <linearGradient id="dashboardLineGradient" x1="0" y1="0" x2="1" y2="0">
                    <stop offset="0%" stop-color="#667eea" />
                    <stop offset="100%" stop-color="#764ba2" />
                  </linearGradient>
                </defs>

                <!-- 网格线与纵轴刻度 -->
                <g v-for="(tick, idx) in yTicks" :key="idx">
                  <line
                    :x1="margin.left"
                    :y1="tick.y"
                    :x2="chartWidth - margin.right"
                    :y2="tick.y"
                    stroke="#eef0f6"
                    stroke-width="1"
                  />
                  <text
                    :x="margin.left - 8"
                    :y="tick.y + 4"
                    text-anchor="end"
                    fill="#909399"
                    font-size="11"
                  >
                    {{ tick.label }}
                  </text>
                </g>

                <!-- 面积填充与曲线 -->
                <path v-if="areaPath" :d="areaPath" fill="url(#dashboardAreaGradient)" />
                <path
                  v-if="curvePath"
                  :d="curvePath"
                  fill="none"
                  stroke="url(#dashboardLineGradient)"
                  stroke-width="2.6"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />

                <!-- X 轴标签 -->
                <text
                  v-for="item in xLabels"
                  :key="item.idx"
                  :x="item.x"
                  :y="chartHeight - 6"
                  text-anchor="middle"
                  fill="#909399"
                  font-size="11"
                >
                  {{ item.label }}
                </text>

                <!-- 数据点与交互热区 -->
                <g v-for="(pt, idx) in plotPoints" :key="pt.date">
                  <circle
                    :cx="pt.x"
                    :cy="pt.y"
                    :r="hoveredIndex === idx ? 6.5 : days === 90 ? 2.6 : 4"
                    :fill="hoveredIndex === idx ? '#764ba2' : '#667eea'"
                    stroke="#fff"
                    stroke-width="2"
                  />
                  <text
                    v-if="days === 7"
                    :x="pt.x"
                    :y="pt.y - 11"
                    text-anchor="middle"
                    fill="#606266"
                    font-size="11"
                  >
                    {{ pt.count }}
                  </text>
                  <circle
                    :cx="pt.x"
                    :cy="pt.y"
                    r="14"
                    fill="transparent"
                    style="cursor: pointer"
                    @mouseenter="hoveredIndex = idx"
                    @mouseleave="hoveredIndex = null"
                  />
                </g>

                <!-- 悬浮提示框 -->
                <g v-if="tooltipBox" style="pointer-events: none">
                  <rect
                    :x="tooltipBox.x"
                    :y="tooltipBox.y"
                    :width="tooltipBox.width"
                    :height="tooltipBox.height"
                    rx="7"
                    fill="#1d1e2c"
                    opacity="0.95"
                  />
                  <text
                    :x="tooltipBox.cx"
                    :y="tooltipBox.y + 18"
                    text-anchor="middle"
                    fill="#ffffff"
                    font-size="12"
                    font-weight="600"
                  >
                    {{ tooltipBox.pt.count.toLocaleString() }} 人
                  </text>
                  <text
                    :x="tooltipBox.cx"
                    :y="tooltipBox.y + 33"
                    text-anchor="middle"
                    fill="rgba(255,255,255,0.75)"
                    font-size="10"
                  >
                    {{ tooltipBox.pt.date }}
                  </text>
                </g>
              </svg>
              <p
                v-if="overview && overview.user_growth.total_in_range === 0"
                class="chart-empty-hint"
              >
                近 {{ days }} 天暂无新注册学员
              </p>
            </div>
          </div>
        </article>

        <article class="card chart-card">
          <div class="card-header">
            <h3 class="card-title">题目学科分布</h3>
            <span v-if="overview" class="card-subtitle">
              共 {{ totalDistributedQuestions.toLocaleString() }} 题
            </span>
          </div>
          <div class="chart-body">
            <div v-if="loading && !overview" class="panel-state" role="status">正在加载分布…</div>
            <div v-else-if="!rawDistribution.length" class="panel-state">暂无学科与题目数据</div>
            <template v-else>
              <ul class="distribution-list">
                <li v-for="item in distributionRows" :key="item.key" class="distribution-item">
                  <div class="distribution-meta">
                    <span class="pie-color" :style="{ background: item.color }" aria-hidden="true" />
                    <span class="pie-label" :title="item.label">{{ item.label }}</span>
                    <span class="pie-value">{{ item.count.toLocaleString() }}</span>
                    <span class="pie-percent">{{ item.percent }}%</span>
                  </div>
                  <div class="distribution-track" aria-hidden="true">
                    <div
                      class="distribution-fill"
                      :style="{
                        width: `${item.count > 0 ? Math.max(2, item.percent) : 0}%`,
                        background: item.color,
                      }"
                    />
                  </div>
                </li>
              </ul>
              <button
                v-if="rawDistribution.length > 5"
                type="button"
                class="expand-toggle"
                @click="showAllSubjects = !showAllSubjects"
              >
                {{ showAllSubjects ? '收起' : `查看全部 ${rawDistribution.length} 个学科` }}
              </button>
            </template>
          </div>
        </article>
      </div>

      <!-- 最近活动 -->
      <article class="card activity-card">
        <div class="card-header">
          <div class="activity-header-left">
            <h3 class="card-title">最近活动</h3>
            <div
              v-if="overview?.can_view_admin_logs"
              class="activity-tabs"
              role="tablist"
              aria-label="活动来源"
            >
              <button
                type="button"
                role="tab"
                class="tab-btn"
                :class="{ active: activityTab === 'student' }"
                :aria-selected="activityTab === 'student'"
                @click="activityTab = 'student'"
              >
                学员动态
              </button>
              <button
                type="button"
                role="tab"
                class="tab-btn"
                :class="{ active: activityTab === 'admin' }"
                :aria-selected="activityTab === 'admin'"
                @click="activityTab = 'admin'"
              >
                管理日志
              </button>
            </div>
          </div>
          <RouterLink
            v-if="overview?.can_view_admin_logs"
            to="/logs"
            class="btn btn-secondary btn-sm"
          >
            查看全部
          </RouterLink>
        </div>

        <div class="table-wrapper">
          <div v-if="loading && !overview" class="panel-state" role="status">正在加载最近活动…</div>
          <div v-else-if="!displayedActivities.length" class="panel-state">
            {{ activityTab === 'admin' ? '暂无管理操作日志' : '暂无学员活动记录' }}
          </div>
          <table v-else class="activity-table">
            <thead>
              <tr>
                <th>用户</th>
                <th>操作</th>
                <th>详情</th>
                <th class="col-time">时间</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in displayedActivities" :key="item.id">
                <td>
                  <div class="actor-cell">
                    <span class="actor-avatar" :style="avatarStyle(item.actor_name)" aria-hidden="true">
                      {{ actorInitial(item.actor_name) }}
                    </span>
                    <span class="actor-name">{{ item.actor_name }}</span>
                  </div>
                </td>
                <td>
                  <span class="badge" :class="`badge-${item.tone}`">{{ item.action_label }}</span>
                </td>
                <td class="detail-cell">{{ item.detail }}</td>
                <td class="col-time time-cell" :title="formatFullTime(item.occurred_at)">
                  {{ formatRelativeTime(item.occurred_at) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </article>
    </template>
  </section>
</template>

<style scoped>
.dashboard-page {
  color: #303133;
}

.permission-empty {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 12px;
  padding: 56px 24px;
  text-align: center;
  color: #606266;
}
.permission-empty strong {
  display: block;
  font-size: 16px;
  color: #303133;
  margin-bottom: 8px;
}
.permission-empty p {
  margin: 0;
  color: #909399;
}

.error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  background: #fff0f2;
  border: 1px solid #ffd4db;
  color: #b52e48;
  padding: 12px 16px;
  border-radius: 10px;
  margin-bottom: 18px;
}
.error-banner button {
  padding: 6px 12px;
  border-radius: 6px;
  border: 1px solid #e7b4be;
  background: #fff;
  color: #b52e48;
  cursor: pointer;
}

/* 统计卡片 */
.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 20px;
  margin-bottom: 20px;
}

.stat-card {
  background: #fff;
  border-radius: 12px;
  padding: 22px 24px;
  display: flex;
  align-items: center;
  gap: 16px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.05);
  border: 1px solid #eef0f6;
}

.stat-icon {
  width: 56px;
  height: 56px;
  flex-shrink: 0;
  border-radius: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 26px;
}
.stat-icon.purple {
  background: rgba(114, 69, 209, 0.11);
}
.stat-icon.green {
  background: rgba(103, 194, 58, 0.12);
}
.stat-icon.blue {
  background: rgba(64, 158, 255, 0.12);
}
.stat-icon.orange {
  background: rgba(230, 162, 60, 0.14);
}

.stat-info {
  min-width: 0;
}
.stat-info h3 {
  margin: 0 0 4px;
  font-size: 28px;
  line-height: 1.2;
  font-weight: 700;
  color: #303133;
}
.stat-info p {
  margin: 0;
  font-size: 13px;
  color: #909399;
}
.stat-trend {
  margin-top: 5px;
  font-size: 12px;
  font-weight: 500;
}
.stat-trend.up {
  color: #4ea836;
}
.stat-trend.flat {
  color: #909399;
}

/* 快捷操作 */
.quick-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 20px;
}
.quick-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px 16px;
  font-size: 14px;
  font-weight: 500;
  border-radius: 8px;
  border: 1px solid transparent;
  cursor: pointer;
  transition: all 0.18s ease;
  text-decoration: none;
}
.btn:disabled {
  opacity: 0.55;
  cursor: default;
}
.btn-primary {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: #fff;
}
.btn-primary:hover:not(:disabled) {
  box-shadow: 0 4px 12px rgba(102, 126, 234, 0.35);
  transform: translateY(-1px);
}
.btn-secondary {
  background: #fff;
  color: #505668;
  border-color: #dcdfe6;
}
.btn-secondary:hover:not(:disabled) {
  border-color: #7c6fcd;
  color: #667eea;
}
.btn-sm {
  padding: 6px 12px;
  font-size: 12px;
}

/* 卡片通用 */
.card {
  background: #fff;
  border-radius: 12px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.05);
  border: 1px solid #eef0f6;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 18px 24px;
  border-bottom: 1px solid #ebeef5;
}
.card-title-group {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.card-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: #303133;
}
.card-subtitle {
  font-size: 12px;
  color: #909399;
}

/* 图表行 */
.chart-row {
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: 20px;
  margin-bottom: 20px;
}
.chart-card {
  min-width: 0;
}
.chart-body {
  padding: 18px 24px 20px;
}

.chart-filter {
  display: flex;
  gap: 8px;
}
.filter-btn {
  padding: 5px 12px;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
  background: #fff;
  font-size: 12px;
  color: #606266;
  cursor: pointer;
  transition: all 0.16s ease;
}
.filter-btn:hover {
  border-color: #7c6fcd;
  color: #667eea;
}
.filter-btn.active {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  border-color: #667eea;
  color: #fff;
}

.line-chart-container {
  position: relative;
  width: 100%;
  min-height: 252px;
}
.line-chart-svg {
  display: block;
  width: 100%;
}
.chart-empty-hint {
  margin: 6px 0 0;
  text-align: center;
  font-size: 12px;
  color: #909399;
}

/* 题目学科分布 */
.distribution-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 14px;
}
.distribution-item {
  display: grid;
  gap: 6px;
}
.distribution-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.pie-color {
  width: 12px;
  height: 12px;
  border-radius: 3px;
  flex-shrink: 0;
}
.pie-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: #4f5565;
}
.pie-value {
  font-size: 13px;
  font-weight: 600;
  color: #303133;
}
.pie-percent {
  width: 44px;
  text-align: right;
  font-size: 12px;
  color: #909399;
}
.distribution-track {
  height: 6px;
  border-radius: 999px;
  background: #f2f4f9;
  overflow: hidden;
}
.distribution-fill {
  height: 100%;
  border-radius: 999px;
  transition: width 0.25s ease;
}
.expand-toggle {
  margin-top: 14px;
  width: 100%;
  padding: 7px 12px;
  border: 1px dashed #dcdfe6;
  border-radius: 7px;
  background: #fafbfe;
  color: #6754ba;
  font-size: 12px;
  cursor: pointer;
}
.expand-toggle:hover {
  border-color: #7c6fcd;
  background: #f5f3ff;
}

/* 最近活动 */
.activity-header-left {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}
.activity-tabs {
  display: inline-flex;
  background: #f3f4f8;
  padding: 3px;
  border-radius: 8px;
  gap: 2px;
}
.tab-btn {
  padding: 4px 12px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #606266;
  font-size: 12px;
  cursor: pointer;
}
.tab-btn.active {
  background: #fff;
  color: #6049aa;
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.table-wrapper {
  padding: 0 24px 8px;
  overflow-x: auto;
}
.activity-table {
  width: 100%;
  border-collapse: collapse;
  min-width: 560px;
}
.activity-table th,
.activity-table td {
  padding: 14px 8px;
  text-align: left;
  border-bottom: 1px solid #ebeef5;
  vertical-align: middle;
}
.activity-table th:first-child,
.activity-table td:first-child {
  padding-left: 0;
}
.activity-table th:last-child,
.activity-table td:last-child {
  padding-right: 0;
}
.activity-table th {
  font-size: 13px;
  font-weight: 600;
  color: #909399;
}
.activity-table tbody tr:last-child td {
  border-bottom: 0;
}
.activity-table tbody tr:hover {
  background: #fafbfe;
}

.actor-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}
.actor-avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  flex-shrink: 0;
}
.actor-name {
  color: #303133;
  font-weight: 500;
  white-space: nowrap;
}
.detail-cell {
  color: #4f5565;
  overflow-wrap: anywhere;
}
.col-time {
  white-space: nowrap;
  text-align: right !important;
}
.time-cell {
  color: #909399;
  font-size: 13px;
}

.badge {
  display: inline-block;
  padding: 4px 10px;
  border-radius: 12px;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}
.badge-primary {
  background: rgba(102, 126, 234, 0.12);
  color: #5b6bd8;
}
.badge-success {
  background: rgba(103, 194, 58, 0.12);
  color: #479e2d;
}
.badge-warning {
  background: rgba(230, 162, 60, 0.14);
  color: #c27d19;
}
.badge-info {
  background: rgba(64, 158, 255, 0.12);
  color: #2f83e0;
}
.badge-danger {
  background: rgba(245, 108, 108, 0.12);
  color: #d64545;
}

.panel-state {
  padding: 40px 16px;
  text-align: center;
  color: #909399;
  font-size: 13px;
}

@media (max-width: 1200px) {
  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .chart-row {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 640px) {
  .stats-grid {
    grid-template-columns: 1fr;
    gap: 12px;
  }
  .stat-card {
    padding: 18px;
  }
  .card-header {
    padding: 16px;
  }
  .chart-body {
    padding: 14px 16px 16px;
  }
  .table-wrapper {
    padding: 0 16px 8px;
  }
}
</style>
