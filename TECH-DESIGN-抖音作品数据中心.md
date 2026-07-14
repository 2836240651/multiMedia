# 技术设计：抖音作品数据中心（第一期）

| 项 | 内容 |
|----|------|
| 文档类型 | 技术设计说明书 |
| 版本 | v1.0 |
| 日期 | 2026-07-14 |
| 状态 | 已确认 |
| 关联 PRD | `PRD-抖音作品数据中心.md` |
| 实施包 | `IMPLEMENTATION-抖音作品数据中心.md` |

---

## 1. 设计目标

在不破坏现有登录/发布链路的前提下，新增：

1. 基于抖音创作者中心 Cookie 的作品与指标同步
2. 本地持久化（SQLite upsert）
3. Web「作品中心」只读展示 + 手动触发同步

**取数策略（已定）：** Playwright 复用 `user_info.filePath` Cookie → 打开创作者中心作品管理 → **拦截页面 XHR/Fetch JSON** → 规范化入库。不以 DOM 刮取为主；不接开放平台。

---

## 2. 现状依赖（复用）

| 现有能力 | 路径/说明 |
|----------|-----------|
| Flask 后端入口 | `sau_backend.py` |
| 账号表 | `user_info`：`id, type, filePath, userName, status, owner_id` |
| 抖音 type | 以代码常量为准（前端标签与 `getAccounts` 一致；同步接口只允许抖音 type） |
| Cookie 存储 | `cookiesFile/` + Playwright `storage_state` |
| 浏览器启动 | 与 `uploader/douyin_uploader`、`utils/visible_chrome` 同一套惯例 |
| 创作者中心域名 | `https://creator.douyin.com/`（发布流程已使用） |
| 登录鉴权 | `utils/app_auth.py`：`login_required`、`owner_id` |
| DB 路径 | `db/database.db`（`DB_PATH`） |

**缺口：** 无作品表、无同步任务表、无内容相关 API、无作品中心前端页。

---

## 3. 总体架构

```
┌─────────────────────────────────────────────────────────┐
│  sau_frontend: ContentWorks.vue（作品中心）               │
│  - 账号筛选 / 同步按钮 / 作品表格 / 任务状态              │
└──────────────────────────┬──────────────────────────────┘
                           │ HTTP JSON
┌──────────────────────────▼──────────────────────────────┐
│  sau_backend.py 新增路由                                 │
│  GET  /content/works                                     │
│  POST /content/sync                                      │
│  GET  /content/sync/:job_id                              │
└──────────────────────────┬──────────────────────────────┘
                           │
          ┌────────────────┼────────────────┐
          ▼                ▼                ▼
   content_works    content_sync_jobs   DouyinContentSyncer
   (SQLite)         (SQLite)            (Playwright+拦截API)
                                              │
                                              ▼
                                    creator.douyin.com
```

### 模块边界

| 模块 | 职责 | 建议路径 |
|------|------|----------|
| Schema 迁移 | 建表/幂等迁移 | `utils/content_schema.py` 或扩展 `init_auth_schema` 同类初始化 |
| DTO/映射 | 平台 JSON → 本地字段 | `myUtils/content_mapper_douyin.py` |
| 同步器 | 启浏览器、进作品管理、拦响应、写库 | `myUtils/douyin_content_sync.py` |
| API | 鉴权、参数校验、启任务、查列表 | `sau_backend.py` 新路由块（后续可拆 blueprint） |
| 前端 | 作品中心页 + API | `sau_frontend/src/views/ContentWorks.vue` 等 |

原则：同步逻辑**不要**塞进 `uploader/douyin_uploader/main.py` 上传主路径；保持 upload 与 content sync 分离。

---

## 4. 数据模型

### 4.1 `content_works`

```sql
CREATE TABLE IF NOT EXISTS content_works (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    platform TEXT NOT NULL DEFAULT 'douyin',
    platform_item_id TEXT NOT NULL,
    title TEXT,
    cover_url TEXT,
    share_url TEXT,
    content_type TEXT,
    publish_time DATETIME,
    status_code TEXT,
    status_text TEXT,
    play_count INTEGER DEFAULT 0,
    like_count INTEGER DEFAULT 0,
    comment_count INTEGER DEFAULT 0,
    share_count INTEGER DEFAULT 0,
    collect_count INTEGER DEFAULT 0,
    raw_metrics_json TEXT,
    raw_item_json TEXT,
    last_synced_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(account_id, platform, platform_item_id)
);

CREATE INDEX IF NOT EXISTS idx_content_works_owner_account
    ON content_works(owner_id, account_id, publish_time DESC);
CREATE INDEX IF NOT EXISTS idx_content_works_owner_synced
    ON content_works(owner_id, last_synced_at DESC);
```

字段说明：

- `raw_item_json`：单条作品原始 JSON（完整数据版备份，便于接口改版后补解析）
- `raw_metrics_json`：归一化后的额外指标字典（主列装不下的字段）
- 指标列用 INTEGER，取不到时存 `0` 或 `NULL`（实现时统一：未知用 `NULL`，确认 0 用 `0`；推荐 **未知 NULL**）

### 4.2 `content_sync_jobs`

```sql
CREATE TABLE IF NOT EXISTS content_sync_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    platform TEXT NOT NULL DEFAULT 'douyin',
    status TEXT NOT NULL, -- pending|running|success|failed
    message TEXT,
    requested_limit INTEGER DEFAULT 20,
    fetched_count INTEGER DEFAULT 0,
    started_at DATETIME,
    finished_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_content_sync_jobs_account
    ON content_sync_jobs(account_id, created_at DESC);
```

### 4.3 并发约定

- 同一 `account_id`：若存在 `status in ('pending','running')` 的 job，拒绝新同步（HTTP 409）
- 进程级可用内存锁 + DB 双重校验（Flask 多线程时防止双开浏览器）

---

## 5. 同步流程（详细）

```
POST /content/sync { account_id }
  → 校验 owner + 账号 type=抖音 + cookie 文件存在
  → 插入 job(status=pending)
  → 后台线程启动 sync_douyin_works(job_id)
  → 立即返回 { job_id }

sync_douyin_works:
  1. job → running
  2. 启动 Playwright（建议 headless=True；与服务器环境兼容；本地可配 env 覆盖）
  3. new_context(storage_state=cookie_path)
  4. page.on('response') 收集作品列表候选 API
  5. goto 创作者中心「作品管理 / 内容管理」相关 URL
     - 首选用现有发布成功后跳转的 manage 路径族：
       creator-micro/content/manage*
     - 若跳登录页 → job failed: cookie 失效
  6. 等待命中列表 API 或超时（建议 60–90s）
  7. 解析 JSON → 取前 N=20 条 → map → upsert content_works
  8. 更新 job success/failed + fetched_count
  9. 关闭 browser（finally）
```

### 5.1 API 拦截策略

抖音创作者中心接口路径可能变化，实现时采用**多层匹配**：

1. URL 关键词白名单（实现时对实测响应校准），例如包含：`aweme`、`item`、`post`、`list`、`content`、`manage` 等组合
2. Response JSON 结构启发式：数组元素含作品 id + 统计字段（play/like/digg/comment）
3. 将首次成功匹配的「样例 URL + 字段路径」写入模块常量与单元测试 fixture

**禁止**把临时抓到的完整 Cookie 写进仓库；测试用脱敏 fixture JSON。

### 5.2 字段映射（逻辑层）

归一化目标字段 ← 平台字段（名称以实测为准，下表为预期别名）：

| 本地字段 | 可能来源 |
|----------|----------|
| platform_item_id | item_id / aweme_id / id |
| title | title / desc / content_title |
| cover_url | cover / cover_url / video.cover |
| share_url | share_url / short_url / 拼接规则 |
| publish_time | create_time（秒/毫秒需归一） |
| play_count | play_count / view_count / statistics.play_count |
| like_count | digg_count / like_count |
| comment_count | comment_count |
| share_count | share_count / forward_count |
| collect_count | collect_count / favorite_count |
| status_* | status / privacy / review 相关枚举 |

映射失败的字段进入 `raw_*`，主列可为空，**单条映射失败不阻断整批**（能入库的入库）。

### 5.3 超时与失败码

| 情况 | job.message 建议文案 | 前端动作 |
|------|----------------------|----------|
| Cookie 失效/跳登录 | 账号登录已失效，请到账号管理重新扫码 | 链到账号管理 |
| 未捕获到列表 API | 未能获取作品列表，平台页面可能已变更 | 提示重试/报障 |
| 浏览器启动失败 | 浏览器启动失败 | 查服务端环境 |
| 超时 | 同步超时，请稍后重试 | 可重试 |
| 账号无作品 | 成功，fetched_count=0 | 空列表正常 |

失败时**不删除**该账号已有 `content_works` 行。

---

## 6. API 设计

鉴权：现有 Token + `login_required`；所有查询带 `owner_id = g.user_id`。

### 6.1 `POST /content/sync`

请求：

```json
{ "account_id": 12, "limit": 20 }
```

- `limit` 可选，默认 20，第一期服务端可强制 cap≤20

响应 202：

```json
{
  "code": 0,
  "data": { "job_id": 101, "status": "pending" }
}
```

错误：

- 400 参数错误 / 非抖音账号
- 404 账号不存在或不属于当前用户
- 409 已有进行中的同步
- 401 未登录

### 6.2 `GET /content/sync/<job_id>`

响应：

```json
{
  "code": 0,
  "data": {
    "id": 101,
    "account_id": 12,
    "status": "success",
    "message": null,
    "fetched_count": 18,
    "started_at": "...",
    "finished_at": "..."
  }
}
```

仅允许查自己的 job。

### 6.3 `GET /content/works`

Query：

- `account_id` 可选
- `platform` 默认 `douyin`
- `page` / `page_size`（默认 page_size=20）

响应列表项包含 PRD 固定列 + `platform_item_id` + `raw_metrics`（对象，可由 JSON 解析）。

### 6.4 （可选 P1）`GET /content/works/<id>`

详情含完整 `raw_item`，第一期可与列表同构省略。

---

## 7. 前端设计

### 7.1 路由与导航

- `App.vue` 导航增加「作品中心」
- `router`：`/content-works` → `ContentWorks.vue`

### 7.2 页面结构

1. 顶栏：标题「作品中心」
2. 工具条：账号 Select（抖音）+ 同步 Button + 最近 job 状态 Tag
3. 表格：封面、标题、账号、时间、播放/赞/评/转/藏、状态、同步时间、操作（打开链接）
4. 详情：抽屉展示 `raw_metrics` 全量键值（完整数据版）

### 7.3 同步交互

1. POST sync → 得 job_id
2. 每 2s 轮询 job，直到 success/failed（超时前端 120s 停止并提示）
3. success 后重新拉 list

### 7.4 API 封装

新增 `src/api/content.js`，风格对齐 `account.js` / `material.js`。

---

## 8. 安全与风控

1. 同步 headless 优先，降低窗口打扰；若登录态依赖可见指纹，允许 `SAU_CONTENT_SYNC_HEADLESS=0` 覆盖。
2. 单账号串行；全局可限制同时同步账号数（默认 1–2）。
3. 不把平台原始响应全量打到前端日志；服务端 log 脱敏 item 数量与错误类型。
4. `cover_url` / `share_url` 外链展示即可，不做服务端图片代理（第一期）。

---

## 9. 测试策略

| 类型 | 内容 |
|------|------|
| 单元测试 | mapper：fixture JSON → 归一化字段；upsert 唯一键 |
| 接口测试 | sync 权限、409 并发、works 列表 owner 隔离（可用 mock syncer） |
| 手工验收 | 真实 Cookie 账号跑一遍 PRD 验收用例 |

浏览器真实同步测试默认人工执行，不进 CI。

---

## 10. 风险与缓解

| 风险 | 缓解 |
|------|------|
| 创作者中心 API 改版 | raw JSON 落库 + 关键词/结构双匹配；快速只改 mapper |
| 风控/验证码 | 失败提示；不自动暴力重试；频率由用户手动控制 |
| Cookie 短命 | 复用现有账号检测；文案引导复登 |
| Flask 开发服务器线程模型 | sync 放 daemon 线程；注意 DB 连接每线程新建 |

---

## 11. 后续扩展点（设计预留，本期不做）

- `platform` 字段已预留多平台
- `content_sync_jobs` 可接定时调度器
- 发布成功可写 `platform_item_id` 占位，便于关联本系统发布记录
- 评论同步可作为 `content_comments` 子表，依赖 `content_works.id`

---

## 12. 文件变更预估清单

**新增**

- `utils/content_schema.py`
- `myUtils/douyin_content_sync.py`
- `myUtils/content_mapper_douyin.py`
- `tests/test_content_mapper_douyin.py`
- `tests/fixtures/douyin_content_list_sample.json`（脱敏）
- `sau_frontend/src/views/ContentWorks.vue`
- `sau_frontend/src/api/content.js`

**修改**

- `sau_backend.py`（路由 + 启动时 schema init）
- `sau_frontend/src/router/index.js`
- `sau_frontend/src/App.vue`（导航）
- 可选：`db/createTable.py` 与 schema 模块保持一致

---

## 13. 结论

第一期以「手动同步 + 本地仓储 + 作品中心只读」交付最小闭环；取数走创作者中心拦截，满足完整数据版与可控风控；表结构按多平台预留，但代码路径仅启用抖音。
