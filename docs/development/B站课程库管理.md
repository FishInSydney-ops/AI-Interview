# B站课程库管理

2026-11-17。本次实现管理端课程维护与 Excel 批量导入，复用现有 MySQL 表，无新增迁移。入口为 `/admin/courses`。以下为已实现契约，覆盖早期设计草案中同模块的对应描述。

## 页面与业务规则

- 按课程名称、学科及发布状态筛选，分页默认每页20条；学科筛选同时匹配归属学科与有效跨学科关联。
- 展示封面、课程名称、完整播放链接、所属学科、阶段、关联学科、时长（h + min）、视频总集数与发布状态。封面加载失败使用占位图，不展示 BV 号。
- 新增、编辑、上下架、删除影响预览、逻辑删除、回收站恢复均调用真实接口，并由后端校验权限、记录操作日志。
- 每门课程归属一个阶段，阶段归属一个学科；课程可关联其他学科。创建后归属阶段不可修改。已有课程修改总集数不删除历史分集进度，统计时按当前编号范围计算。
- 删除保留学习记录与路线引用；恢复前要求所属学科、阶段有效且完整播放链接无冲突，恢复原发布状态。若来自级联删除，复用既有批次恢复逻辑。
- 列表返回 `updated_at`，页面修改携带 `expected_updated_at`；并发修改冲突返回409，刷新后重试。

## Excel 使用方式

点击“Excel 批量导入”，选择 **B站-课程数据文件.xlsx**，点击“上传并预览”。核对可导入、重复、待补行及将新增的学科名称，再点击“确认导入可用行（未上架）”。预览不修改业务数据。

文件最多5MB、500条非空数据行，读取 `xl/worksheets/sheet1.xml` 对应工作表，第一非空行为表头。表头顺序不限，必须包含以下七列；可空单元格不代表可缺少整列。公式须先转换为值，不执行宏、公式或外部链接。

| 列名 | 内容要求 |
|---|---|
| 课程名称 | 必填，1–255字 |
| 所属学科 | 必填，每个名称不超过128字；多个学科使用英文或中文逗号分隔 |
| 来源 | B站、bilibili 或 Bilibili |
| 时长（分钟） | 可空；非负整数，不超过10000000 |
| BV号 | 保留原文件列，页面和课程表不展示或新增此字段；分集查询从播放链接识别 BV |
| 封面 | 可空；HTTP/HTTPS URL，不超过2048字 |
| 播放链接 | 必填，bilibili.com 或 www.bilibili.com 的完整 HTTP/HTTPS 链接，不超过2048字 |

可增补 `视频总集数`（也兼容 `总集数`）和 `阶段` 列。总集数为1–100000的整数；未提供时串行查询B站公开视频接口，校验页数与编号连续性。单次在线查询超时5秒，整批在线核验预算约90秒，超过预算的剩余待核验行列为待补；建议补入核实后的总集数或拆分文件重新预览。访问失败不虚填集数。

### 名称、阶段与重复处理

所属学科仅去掉标签首尾空白、拆分逗号和去重，保留名称内部字符、大小写、下划线及括号。按完整名称精确匹配学科管理中的有效学科，不使用模糊匹配或自动归入其他学科。首个标签为课程归属学科，其余为跨学科关联；不存在时新增同名学科。确认导入时重新验证归属并执行权限检查。

每个合集使用独立阶段，默认名称为课程名称，也可通过“阶段”列指定；超过阶段128字上限或同名阶段已有其他课程时附稳定链接摘要，区分合集。新阶段默认启用，新学科和阶段追加排序。创建学科或阶段需要 `subject:create` 权限。

完整播放链接按原字符串去重，不删参数、不合并不同播放链接。文件内重复、业务库中已存在的未删除课程跳过，不覆盖已录入数据。被删除的课程不占用有效链接；日后恢复若与新课程冲突则提示先处理冲突。所有新课程均为 `unpublished`，人工检查后单独上架。

预览仅在当前后端进程内存保存30分钟，最多30个待处理预览，绑定发起管理员。服务重启或切换工作进程后需重新上传；当前适用于本机单进程部署。确认令牌单次有效，重复确认返回409；确认事务失败时不产生部分入库，但令牌已消费，需重新预览。多进程部署前应改为共享预览存储。

## 已实现接口

下表路径统一加 `/api/v1/admin`。沿用管理端 HttpOnly Cookie、Origin 和 `X-Requested-With` 校验；统一响应为 `{code,message,data,request_id}`。失败使用实际 HTTP 状态码，不返回 SQL 或内部堆栈。

| 方法与路径 | 权限 | 请求与返回 data |
|---|---|---|
| GET `/courses` | course:view | 查询 `keyword,subject_id,stage_id,status,deleted,page,page_size`；返回 `{items,total,page,page_size}`，按id倒序 |
| GET `/course-options` | course:view | `{subjects:[{id,name}],stages:[{id,subject_id,name}]}`；仅有效学科和阶段 |
| POST `/courses` | course:create | 必填 `stage_id,title,course_url,total_episodes,status`；可选 `cover_url,description,duration_minutes,subject_ids`；201返回课程 |
| PATCH `/courses/{id}` | course:edit | 可提交上述字段中除stage_id外的字段；可携带 `expected_updated_at`；返回课程 |
| GET `/courses/{id}/deletion-impact` | course:delete | `{course_id,affected_route_count}` |
| DELETE `/courses/{id}` | course:delete | 逻辑删除，返回null |
| POST `/courses/{id}/restorations` | course:delete | 恢复课程，返回课程 |
| POST `/course-import-previews` | course:create | 原始XLSX二进制请求体；`X-File-Name` 为 encodeURIComponent 编码后的规定文件名；返回 `{preview_token,expires_in,rows,ready_count,duplicate_count,invalid_count}` |
| POST `/course-imports` | course:create | `{preview_token}`；返回 `{created_count,duplicate_count,invalid_count}`，duplicate_count为确认期间再次发现的重复数 |

列表每个课程包含基础字段以及 `stage_name,subject_id,subject_name,linked_subjects:[{id,name}],subject_deleted_at,stage_deleted_at`。跨学科关联通过 POST/PATCH 的 `subject_ids` 整体替换，空数组清空，不得重复或包含归属学科；本轮未单独实现草案中的 GET/PUT `/courses/{id}/subjects`。

可清空的可选字段为封面、描述、时长，使用null；`subject_ids`数组最多100项，描述最多5000字。创建与修改拒绝未知字段及必填字段显式null，服务端校验父级有效性与关联归属。人工录入链接当前校验HTTP/HTTPS，Excel导入另限定B站域名。

主要异常：400 `VALIDATION_ERROR` / `INVALID_EXCEL`（字段、文件或格式错误）、401未认证、403无权限、404对象不存在、409 `VERSION_CONFLICT` / `RESTORE_CONFLICT` / `IMPORT_EXPIRED`及唯一约束冲突、429 `RATE_LIMITED`（待处理预览过多）。前端保留错误提示，修正后可重试。

## 验证与范围

独立 `yunshu_test_*` MySQL 测试24项通过，其中课程测试覆盖课程增改、重复链接、归属不可修改、删除恢复及父级冲突、Excel预览无业务写入、精确学科创建、确认防重放、权限与无效文件。双前端执行TypeScript检查与生产构建。浏览器验证现有437门课程列表及原始Excel预览：0条可导入、437条重复、0条待补，没有确认重复导入或修改业务库内容。

本轮不实现学员课程学习、B站视频托管、主观题导入或题库管理；这些入口的完成情况单独验收。


## 2026-11-18 页面展示调整

分页底部显示课程总数、总页数与当前页，固定显示前5页与末页；第6页至倒数第2页折叠为“....”，可通过上一页、下一页或输入整数页码跳转。页数不超过6时不显示省略号，空列表显示0页并禁用跳转；输入超出范围会提示修正。

列表序号字号增大至22px，封面增大至184×104px，点击可在弹窗查看封面大图；缺失或加载失败的封面显示占位。列表时长由分钟换算为 `2h 5min` 格式，空值为“—”、零为 `0h 0min`。数据存储、表单录入与Excel时长列仍使用分钟，避免改变已有数据和导入格式。
