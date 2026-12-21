# 学员端 AI 面试模块

## 功能概述

学员端 AI 面试模块包含 4 个完整页面，与管理端「面试题库管理」（`interview_question`）及学员端「个人中心 / 账号菜单」打通：

- **面试配置**（`/interview`，别名 `/interview/config`）：动态读取学科方向与已上架面试题数量；**无已上架题目的方向置灰禁选**；支持选择难度（简单/中等/困难）、题数（3/5/8/10/15）、固定 5 分钟/题提示，并展示今日剩余配额（默认每日 3 次）与未完成面试续做入口。
- **AI 模拟面试间**（`/interview/session/:sessionId`）：沉浸式深色对话布局，支持：
  - **固定开场自我介绍**：**所有** AI 面试场次均以固定问题开场——「请先介绍一下你自己，以及你熟悉的技术栈和最近所做的项目。」（不计入 `question_count` 与 `answered_count`）。
  - **动态从题库抽题**：创建会话时不预先抽题；提交自我介绍后结合技术栈/项目经历动态抽取第 1 题；每道主面试题结束时结合自我介绍及上一题问答结果，从剩余未抽过的已上架题库中动态抽取下一题（严格使用题库原题、不自编、不重复）。
  - **1–2 轮追问**：每道主面试题支持 AI 适当进行 1–2 轮深入追问（`MAX_FOLLOWUPS_PER_QUESTION = 2`），追问不计入正式题数。
  - **结束后统一评分**：面试过程中不打分、不显示实时平均分、不插入 `evaluation` 评分消息；全部主面试题答完（或提前结束且 ≥1 题已作答）后，统一调用 AI 分批（每批最多 5 题）对全部已作答主面试题评分与点评，再生成综合评估报告。
  - 文本作答（Enter 发送、Shift+Enter 换行，失败保留草稿）、浏览器语音输入（Web Speech API）与 AI 语音播报（全局开关 + 单条重播）、可折叠题目侧边栏与实时统计。
- **面试报告**（`/interview/report/:sessionId`）：综合评分环形图、达标率、时长、答题数、同方向历史趋势、总体评价、6 维能力分析、优点与待提升项、改进建议、3 张能力提升建议卡、**逐题 AI 统一评分与点评**（含初答与 1–2 轮追问追答）；底部提供「查看历史记录」「再来一次」「**下载报告 (PDF)**」。
- **面试记录**（`/interview/history`）：入口位于右上角账号下拉菜单；展示完成总次数、平均分、最高分、累计时长 4 项统计卡片、状态筛选与分页列表。

## 核心业务规则

1. **严格基于题库出题（空题库不编题）**：只抽取 `interview_question` 中 `status = 'published'` 且 `deleted_at IS NULL`（所属学科未删除）的题目。某学科可用题数为 0 时后端返回 HTTP `409`（`EMPTY_INTERVIEW_BANK`）。有题但不足所选题数时按实际可用题数面试。
2. **候选池预排 + AI 动态选题**：每轮动态抽题时先按目标难度与前情关键词（自我介绍 / 上一题问答）预排前 40 道未抽过的已上架题作为候选池，交由大模型选出最贴合的 `question_id`；若模型返回异常 ID，则安全回退到预排最高分候选。
3. **每日配额**：默认 `INTERVIEW_DAILY_QUOTA=3`（按 `Asia/Shanghai` 自然日 0 点重置）。继续进行中的场次不重复扣减配额；0 题即放弃的场次不扣减配额；超过配额返回 HTTP `429`（`DAILY_QUOTA_EXCEEDED`）。
4. **两段式 LLM 调用与失败可重试**：所有 LLM 调用均在数据库事务锁外执行。若末题作答已保存但统一评分接口临时超时/失败（503），会话保持 `in_progress` 且全部题目已作答状态，前端提示可直接点击「结束面试 / 立即统一评分并出报告」重试，不丢失作答内容。
5. **PDF 报告下载**：后端使用 `pymupdf`（`Story` + `DocumentWriter` + `china-ss` 中文字体裁剪）在内存中生成包含评估摘要、1–2 轮追问追答及统一评分点评的轻量 A4 PDF，全部文本均经 HTML 转义。
6. **管理端统计打通**：`backend/app/modules/students/statistics.py` 中的 `interview_count` 统计各学员已完成的 `interview_session` 场次数。

## 数据库迁移

- 迁移 `0009_ai_interview`：新增 `interview_session`、`interview_session_item`、`interview_message` 三张表。
- 迁移 `0010_interview_dynamic_followups`：在 `interview_session_item` 新增 `followup_count`（`CHECK BETWEEN 0 AND 2`）与 `followups_json`（持久化 1–2 轮追问追答），兼容原有 `followup_question` / `followup_answer` 列。
- 本地开发库已备份（`before-ai-interview-0009-20261220.sql`、`before-ai-interview-0010-20261220.sql`）并升级至 `0010`。

## 验证命令

- 静态检查、单测与双前端构建：`make check`（含 `backend/tests/test_portal_interview_llm.py`）。
- 独立 MySQL 集成测试：指定独立临时库 `MYSQL_TEST_DATABASE=yunshu_test_*` 运行：
  `pytest -q backend/tests/test_portal_interview_mysql.py backend/tests/test_students_mysql.py backend/tests/test_portal_home_mysql.py backend/tests/test_mysql_integration.py`
