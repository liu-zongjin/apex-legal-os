# Public macOS updates and application statistics

> 当前分发方式以源码为准：首次安装使用 AI 辅助，受管客户端的后续应用内源码更新见 [源码稳定更新通道](SOURCE_UPDATE_CHANNEL.md)。下文二进制安装包与 Sparkle 流程为历史记录，不构成新的打包或发布授权。

## 固定发布规则（用户于 2026-10-20 明确确认）

所有迭代、优化、修复和测试默认在本地 Stella 的同一套项目源码中进行，
并在本地生效供用户测试；不长期维护另一套公开版功能源码。
只有用户在本地测试后明确指令“打包并在官网发布最新公开版”时，才制作、
上传或替换公开安装包、增量更新及更新订阅。提交或合并 GitHub 源码、更新
官网功能记录均不等于发布安装包的授权。本次设定规则也不触发打包或发布。
官网为 https://liu-zongjin.github.io/stella-downloads/ 。

获准发布时，以当时已完成本地测试的最新本地版本为准，核对并提交全部预期
变更后冻结该提交，记录源码提交号和版本号；不能使用过期分支，也不能因为
打包工具只读取 Git HEAD 而遗漏已测试但尚未提交的修改。

公开包和更新包不得包含作者本地用户数据，包括一张网预置手机号及账号、
团队律师、客户、对方当事人、案件、联系人、附件、生成文书、数据库、
浏览器登录状态及存储、密钥、令牌和个人配置。还应检查源码及资源中硬编码的
真实默认值、示例和预置资料；只排除数据库并不足够。新用户使用空白初始化
或经确认的虚构示例。应用功能和文书排版仍复用本地实现。

2026-10-22 补充确认：公开版允许移除“个人中心”及其家庭财务同步；该项是
明确的功能例外。除此之外，本地与公开 Mac 版共用功能实现及入口，包括原生
“检查更新…”。不得以清除私人数据为由移除其他功能，也不得长期维护另一套功能源码。

打包在隔离目录进行，不清空或改动作者本地运行数据。发布前检查最终产物的
隐私安全，并使用临时匿名资料验证首次启动、升级及数据保留。增量包只能由
上次实际发布的脱敏完整包与本次脱敏完整包生成，不比较或上传本地运行数据；
升级保留接收用户自己的本地数据和配置，无合适增量时提供完整包更新。

2026-10-29 用户设定：本地安装包只保留最新一个版本，并保留该版本适用的
各平台及架构安装包。用于制作增量更新的原始更新 ZIP 也只保留各 Mac 架构
最新一个正式发布版本，必须保留其原始字节。规则调整不授权打包或发布。

## Boundaries

Public builds require macOS 12 and use Sparkle 2.10.0, pinned to the upstream
SHA-256 in `scripts/distribution/sparkle_tools.py`. The private development app
keeps its existing identity, port and launch behavior. No installed-public-user
transition is supported or required for this first updater-enabled release.

Both native builds compile `ApplicationUpdates.swift` and use the same pinned
Sparkle framework, architecture-specific feed and public verification key.
The update menu is registered unconditionally. A source-connected workspace uses
Sparkle's information probe and reports available official packages without
claiming its source revision is older than the published version. Scheduled checks
can notify once per available build. A delegate blocks package installation before
download for a source-connected or unknown bundle identity: replacing it with a
public binary would switch backend launch, data location and source attachment.
Packaged installations retain Sparkle's user-confirmed full/delta installation.
This guard is a runtime compatibility check in shared code, not a missing feature
entry or separate updater implementation. Local native builds now also require
macOS 12; rebuilding stages/signs first and keeps the prior local app for recovery.

The public identity is `com.stella.public.native`, loopback port 18865. The native
executable owns the packaged Python process. Startup waits for a launch-specific random
marker written after Uvicorn binds successfully. An exclusive runtime lock covers
backup, migration and serving. Quit/update waits up to 30 seconds for normal backend
shutdown; if it has not exited, termination is cancelled rather than killing an
in-progress write. SQLite is backed up with its online backup API before importing
new backend code on an application build change. Numbered migrations retain their
existing backup protocol too. Backups and all cases, attachments, configuration,
WebKit data and preferences stay outside the replaceable application bundle.

`~/Library/Application Support/StellaPublic` is never copied into an update ZIP.
Restoring an earlier binary does not automatically downgrade a migrated database;
recovery requires a compatible binary plus its pre-update database backup. Do not
restore a database while the app/backend is running. User files are not rolled back.

## Six-hour client telemetry (Mac source updated 2026-10-28; Windows implemented 2026-10-23)

The Mac source now reserves each consented attempt before networking and persists
its timestamp across restarts, failures and consent changes. The first consented
report is immediate; subsequent attempts wait at least six hours (21,600 seconds).
The scheduler sleeps until due. Existing published Mac installers still use the
old 60-second sender until a new verified package is installed.
Windows 1.1.6 / 2026102301 adds its own opt-in sender: after successful startup the user can agree or refuse, and the toolbar “匿名统计” can change this choice. The first consented report is immediate; the worker reserves attempts on disk under a cross-process lock before HTTP, with a 21,600-second rolling interval. Failures, restarts, upgrades and re-enabling consent do not reset that interval. No case data, credentials, file paths or business content are sent; the exact payload is a random UUID, signed build and `Windows 10.0.<build>` (also used by Windows 11). No report is made before consent. The scheduler sleeps until due and stops with the workspace. A failed report has no immediate retry or disk queue. Mac source now uses the same six-hour policy; existing installers are not changed by source or receiver updates.

## Build and publish

1. Commit reviewed program sources: the builder deliberately freezes Git HEAD,
   never uncommitted files or the live runtime.
2. Generate the release signing key once with the verified SDK:
   `.tmp/sparkle-2.10.0/bin/generate_keys --account stella-public`.
   The private key remains in the login Keychain. Back it up securely using the
   upstream key transfer process; never commit it or put it on GitHub Pages.
3. Build into a new directory (never the running `dist/Stella.app`):

   ```sh
   python3 scripts/build_private_preview.py --output /absolute/new/output \
     --version 1.0.1 --build 2026101901 \
     --metrics-url https://stella-admin.pages.dev/v1/events
   ```

   Build numbers are positive monotonically increasing integers. A release build
   number and its archive bytes must never be reused. Licenses reside inside the
   app; the ZIP contains only Stella.app. The SDK is fetched from official GitHub,
   checksum verified and its symlinks preserved. The current local toolchain has
   an older SDK; missing Swift annotation macros are filled only at compile time.
   No upstream framework headers or runtime code are changed.
4. Keep only the exact original update ZIP for the latest official release of
   each architecture in separate ignored archive folders. After a new release is
   verified, remove older local update ZIPs; never rebuild or modify a retained
   archive. Keep remote assets referenced by published feeds available. Users
   without an eligible delta use the full update fallback. This local retention
   policy was updated by the user on 2026-10-29.
   Place the new ZIP in its architecture archive folder and prepare the next release:

   ```sh
   python3 scripts/distribution/prepare_update.py --archives /absolute/archives \
     --newest /absolute/archives/Stella-macOS-AppleSilicon-v1.0.1-2026101901.zip \
     --notes /absolute/release-notes.md
   ```

   Sparkle generates and signs the feed, full archive enclosures and eligible
   deltas. The script checks identity, minimum OS, unique/increasing build numbers,
   public signing key, byte lengths, signatures and exact GitHub download URLs.
   Inspect `release-plan.json`. Keep the feed between runs: older release URLs
   must retain their original tags. Do not modify immutable published assets.
5. Upload the plan's full ZIP and delta assets to its public GitHub Release tag;
   verify their HTTPS URLs and checksums before copying appcast.xml to the public
   website repository's `docs/`. Update website links/requirements/normal feature
   notes when actually publishing the new package. Never publish private source.
6. On a disposable user profile, test the older app's check/update/relaunch with
   fixture data, and separately verify full-archive fallback with no eligible delta.
   A first release has no earlier updater-enabled archive, so cannot have a delta.

Sparkle handles update checks and native update prompts. Automatic downloading /
installation is disabled; checking is enabled. The app menu also offers manual
“检查更新…”. Sparkle's built-in optional system profiling is disabled. Updates
are Ed25519 signed and verified before extraction; code signing is currently
ad hoc, consistent with existing distribution. Developer ID signing/notarization
is not claimed; those require the publisher's Apple Developer credentials.

## Workers + D1 administration (no Access subscription)

Cloudflare account authentication is required for deployment, but Cloudflare
Access / Zero Trust is **not used**. No card is required by this deployment's
Workers + D1 free-plan flow. Do not activate the separate Zero Trust checkout.
Do not silently upgrade to a paid plan; quota exhaustion must fail explicitly.

Project: `services/public-admin`. Install with `npm ci`, run `npm test` and
`npx wrangler deploy --dry-run` in that directory. Apply D1 migrations before
`npx wrangler deploy`. The remote database is separate from every app's local
case database. Wrangler account credentials remain in its own local config.

Production entrance: https://stella-admin.pages.dev
Telemetry endpoint: https://stella-admin.pages.dev/v1/events

`services/public-admin-entrance` is a small Pages Function bound to the existing
Worker through `ADMIN`. It forwards the original Request directly through the
private Service Binding, preserving origin, body, cookies and responses. It does
not resolve or redirect the client to the unreachable workers.dev hostname. The
Worker remains the only implementation of auth, static assets, D1 access, rate
limiting and scheduled synchronization. The entrance contains no credentials and
no copy of private dashboard data. Failures return an explicit no-store 503.

Deploy from `services/public-admin-entrance` with:

```sh
../public-admin/node_modules/.bin/wrangler pages deploy --branch main
```

The project was created directly on the existing Pages platform. For an already
created project, do not pass `--force` or delegate creation to a new Workers site.
The Pages config remains separate from the Worker's config. All routes, including
static files, pass through the bound Worker's authentication policy. Static fallback
contains only a generic unavailable message. Worker assets set `html_handling` to
`none`; explicit `/login.html` and `/index.html` resolution avoids automatic clean-URL
redirects becoming blank 200 responses. Upstream status codes are preserved.

The old `https://stella-public-admin.cuplsilence.workers.dev` hostname remains a
compatible direct entrance where reachable. It is not the address to give users
or put into new package builds. Earlier ignored candidate bundles using that old
metrics URL are test artifacts and must be rebuilt with the new telemetry URL
before release. No existing public installer was changed in this connectivity fix.

Current-network live checks passed for the new entrance. As with any third-party
hostname, this does not guarantee every network or permanent availability. A future
publisher-owned domain can be added when available without replacing D1 or auth.

Administrator authentication uses an independently generated 256-bit password,
not an application-embedded API key. Only its SHA-256 digest is stored as Worker
secret `ADMIN_PASSWORD_SHA256`. `ADMIN_SESSION_SECRET` is a separate random secret.
The high-entropy generated password is essential: do not replace this scheme with
a weak user-chosen password without adding an appropriate password KDF.
A successful login issues an eight-hour HMAC-signed, Secure/HttpOnly/SameSite=Strict
host-only cookie. Login is rate limited, requires same-origin POST and bounded
JSON; logout is same-origin POST too. All dashboard APIs and content require a
valid session, including workers.dev/preview routes. The public login assets consist of the login screen,
its styles and script, and the Stella wordmark. Content is no-store with a restrictive
CSP. Rotating the session secret invalidates all sessions. Rotating the password
alone does not revoke existing sessions; rotate both after exposure.

Local initial password: `~/.config/stella-admin/credentials.txt` (owner-only file).
Never paste it into a public issue, repository, installer or telemetry payload.
Reset by generating a new random password and rotating both Worker secrets through
Wrangler; keep cleartext only in a password manager or owner-only local file.

## Telemetry contract and honest metrics

Older shipped public apps ask permission for anonymous statistics on first launch.
Current source defaults to enabled without a first-launch prompt (2026-11-05 decision below).
The Mac app menu “匿名使用统计…” and Windows toolbar “匿名统计” allow changing that choice. Refusal sends nothing.
Existing Mac installers still submit every 60 seconds; Windows 1.1.6 uses the persistent six-hour attempt gate described above. Since 2026-10-21 the server
saves each installation at most once per rolling six hours; first reports save
immediately. A conditional D1 upsert and daily-activity insert share one atomic
batch. Duplicate reports write zero rows (indexed reads and HTTP requests remain),
including across Worker restarts and concurrent requests. Version/OS and daily
activity update only on a saved sample; short activity after midnight can be missed
and these are sampled activity counts, not exact daily presence. No new schema.

Accepted payloads carry the random UUIDv4 installation ID, decimal app build number
and OS version as JSON strings. The OS version is a macOS dotted version or
`Windows 10.0.<kernel-build>`. Reports may include a `source` or `package` channel.
Windows submits at most once per rolling six hours. Existing Mac packages submit
every 60 seconds while running, without cookies, credentials or a persistent retry
queue. No cases, filenames, mail, real account identifiers, questions or answers are sent.

The public POST `/v1/events` is size bounded and rate limited. Server timestamps
are authoritative. D1 stores only the installation ID's namespaced SHA-256 hash,
first/last seen time, build, OS version and daily activity. Daily records expire
at 90 days; lifetime installation summaries persist. Cloudflare infrastructure
necessarily sees requests/IPs and may maintain its own security records; the app's
D1 tables and Worker application logging do not retain IP addresses. Rate limiting
uses an ephemeral IP key. The endpoint is public: spoofed installations cannot be
fully prevented without a trusted enrollment system. Counts are operational estimates.

- Downloads: current GitHub full ZIP/DMG release asset counters; include repeated
  requests and full-package update requests. They are not unique users or proof of
  completed file transfers. Delta/help-file requests are excluded. Snapshot sync
  is every ten minutes. Failures keep the previous snapshot and show stale status.
- First launches: unique reporting installation IDs that reached backend readiness
  and allowed statistics. Not a count of drag-to-Applications actions or people.
- Daily active: distinct installation IDs with a saved sample since midnight in
  Asia/Shanghai. A short session across midnight can be missed by six-hour sampling.
  The legacy `online` API field remains available; the dashboard no longer labels it
  as daily activity. Version/OS changes may take six hours to appear.
- 30-day active: distinct IDs seen in the last thirty days. Offline/opted-out users
  are absent; resetting preferences can produce a new ID. Daily UTC trend records
  are independently deduplicated.

While the selected section is visible, website analytics refreshes every two
minutes and application statistics every thirty seconds. Switching sections or
hiding the dashboard pauses those refreshes. A GitHub download count is available
after the first successful sync. Test data must stay in local Miniflare D1.

## Public system messages

The dashboard's “系统消息” panel lets an administrator enter a title (80 characters)
and body (6000 characters), preview the exact plain text, and explicitly confirm
publication to all supported public apps. HTML/Markdown/links are not interpreted.
Published content is immutable; withdraw and publish a new message to correct it.
The confirmation sheet explains withdrawal. Admin history uses 50-row pages;
no more than 100 announcements can remain active concurrently. All content is
public: do not publish case details, credentials or personal data. Do not publish
test announcements into production; use Miniflare fixtures.

- `GET /api/messages?offset=0`: authenticated history, `{messages, has_more}`.
- `POST /api/messages` accepts authenticated same-origin bounded JSON `{title, body}`.
  A new publication returns 201 with its UUID, title, body and Unix `published_at`.
  The optional `Idempotency-Key` header takes a lowercase UUIDv4. Retrying the same
  key and normalized text returns 200 and the original record. Reusing a key for
  different text returns 409, as does a new publication at the active-message limit.
- `POST /api/messages/{id}/withdraw` requires authentication and the same origin.
  Repeating a withdrawal succeeds. A missing message returns 404.
- `GET /v1/messages`: public CORS feed `{messages: [{id,title,body,published_at}]}`,
  newest first, max 100, no-store; no login, cookies or installation identifier.

Apply `0002_messages.sql` after exporting a D1 backup to an owner-only ignored
local file, then deploy the Worker. Pages automatically forwards the new routes
through its existing private Service Binding. It needs no redeployment or new
secrets. The existing installations/download tables are not modified.

The canonical homepage used by local, public and PWA editions includes the same
versioned message assets and `https://stella-admin.pages.dev/v1/messages` meta tag.
No public-only UI injection is required. Use the current
`https://stella-admin.pages.dev/v1/events` metrics URL when building.

The toolbar bell opens a styled, keyboard-accessible message panel. Opening the
message panel marks the current list read only on that device; messages fetched
while it remains open are also considered read. Bounded localStorage keys
`stella.system-messages.v1` and `stella.system-messages.read.v1` store only public
message text and read IDs. They do not touch case files or app databases. Fetches
occur at startup, foreground return, network reconnect, panel opening and every
five minutes while visible; hidden pages abort requests and stop timers. Ten-second
request and 2.6 MB response limits bound failure handling. Offline/failure preserves
last-known content with an explicit sync-status label; successful synchronization
replaces the entire active set, removing withdrawals. No delivery/read receipts
are collected, and the backend cannot claim that every device has received a
message. Statistics opt-out does not disable system messages.

This is foreground polling rather than APNs/background push. A closed or offline
app receives current active messages the next time it starts/connects. Installers
without this code cannot gain a message button remotely; release a new package
before expecting users to receive messages. This source/deployment change does
not itself publish or replace an installer. Test actual packaged WebKit/network
behavior in the next public-release workflow.


## Unified local/public personalization and API setup

The local app is the source UI for future public builds. `GET/PUT /api/appearance`
uses the existing `app_preferences` table under key `stella.appearance.v1`;
new runtimes default to “新用户” and blank firm identity/logo. Existing configured
profiles are not reset. Settings → 外观与体验 edits the greeting name, firm name,
firm logo, document abbreviation and optional firm contact details. The application
brand logo remains a separate setting. Sidebar greeting defaults hidden unless the
user has opted to show it. The same name updates ordinary and case-context AI
welcomes without clearing chat history. Form drafts survive foreground refresh.

Only PNG/WebP logos up to 1.5 MB / 4096 pixels are accepted and re-encoded as PNG.
Browser previews and all standalone/bundle/case-save DOCX paths use the same profile
without changing existing page/table typography and geometry. Missing firm identity
leaves those fields empty and shows a settings shortcut inside the form column.
No installation copies Stella branding into the law-firm logo slot. A document
abbreviation entered with a trailing “函字第”/“律字第” is normalized to avoid repetition.

Meeting-room and quick-approval entries display the same customization notice in
all editions, then allow explicit `?experience=1` navigation to the original tool.
“知悉以上情况，不再提示” persists only a shared per-browser acknowledgment. No vendor
credentials are fabricated and the actual tools still require corresponding access.

AI API management exposes independent `judicial_messages` and `hearing_notice`
purpose models. SMS's existing settings UI mirrors the central purpose preference.
Custom API setup supports Chat Completions and Responses, with OpenAI and
Kimi address/protocol presets; model IDs are user-entered rather than guessed from
an account's entitlements. Custom providers get stable `custom_*` IDs and appear in
AI enhancement and all purpose selectors. The existing request/streaming adapters
are shared. Responses requests replay local history with `store:false`.

Custom configuration including keys stays in owner-only ignored
`local_ai_custom_providers.json` under the runtime config directory. API responses
return masked keys only. New writes require the app origin, endpoint URLs must be
HTTPS without userinfo/query secrets, and redirects are not followed with keys.
Removing providers/models resets invalid saved selections; unknown custom IDs
cannot accidentally route to another provider. Deleting a provider does not delete
AI chats, memories or case records.

Official transport references checked during implementation:
- https://developers.openai.com/api/docs/quickstart
- https://platform.kimi.com/docs/api/chat

The Cloudflare announcement UI/feed was deployed after an owner-only D1 export
and additive `0002_messages.sql`. No production test message was published and no
public installer was replaced. Main-source/native visual verification is separate
from a future complete Sparkle GUI install/update validation.

## Intel Mac packaging

Intel and Apple Silicon packages use the same source and `StellaPublic` data format, but require different binaries. Run `scripts/build_private_preview.py --arch x86_64` under an x86_64 Mac Python with isolated x86_64 dependencies (on Apple Silicon, `arch -x86_64 /path/to/intel-venv/bin/python`). The builder uses that exact interpreter, passes the PyInstaller target architecture, builds both Swift executables for that target, and checks every nested Mach-O before signing. Do not reuse the Apple Silicon site's compiled dependencies.

Intel archives use `Stella-macOS-Intel-...zip`, metadata `StellaArchitecture=x86_64` and `/appcast-intel.xml`; Apple Silicon retains `/appcast.xml`. Keep architecture archives in separate directories when preparing feeds/deltas. Older packages without architecture metadata are the existing Apple Silicon family. This prevents an Intel installation from accepting an arm64-only update. Feed generation and publication still require their existing explicit release authorization; creating a local Intel installer does not publish the Intel update channel.


## 官网访问统计与后台导航（2026-10-21）

后台使用 `#website` / `#application` / `#messages` 三个导航标签；首次进入默认官网访问。
未选中的标签不定时请求数据。官网 `analytics-20261021.js` 向独立的
`POST /v1/website-events` 发送 pageview / section / download 事件，既有应用
`/v1/events` 与系统消息接口保持兼容。网站统计不依赖应用内的匿名统计开关。

官网统计不使用 Cookie 或指纹。localStorage 保存随机访客 UUID 和退出偏好，
sessionStorage 保存标签页会话 UUID（闲置 30 分钟后新建）；服务端只保存访客与会话
的命名空间 SHA-256 哈希。存储不可用时仅在当前页面内去重，关闭统计即停止采集并删除
本地标识；遵循 DNT / GPC。只上报事件 ID、随机访客/会话 ID、允许的区块/下载平台和
来源域名；不会上报完整 URL、查询参数或页面内容。Worker 根据请求归类设备、系统、
浏览器与 Cloudflare 国家/地区代码，不保存 IP 或原始 User-Agent。公开接口存在伪造、
拦截、网络失败和浏览器去重偏差，不能据此认定真实人数或下载完成。

`GET /api/website?days=30&device=all` 需要原有管理员会话。days 支持 1/7/30/90，
device 支持 all/desktop/mobile/tablet。以北京时间自然日为界，提供 PV、去重访客、
会话、下载点击及点击访客、每日趋势、小时分布、来源/国家/地区/设备/系统/浏览器、
区块浏览、入口锚点及下载版本分布（各维度最多 20 行）。访客/会话计数包含范围内的
区块和点击事件；各维度中的来源/设备等按 PV 汇总，区块和下载分别按自身事件汇总。
后台支持导出当前范围的 CSV。采集从首次成功事件起算，不能恢复历史数据。

新增独立限流绑定 WEBSITE_LIMITER（每 IP 每分钟 60 次，仅瞬时使用 IP）；
仅允许 `https://liu-zongjin.github.io` 来源，严格校验字段、2048 字节上限、
UUID 事件幂等，忽略已知爬虫。CORS 并非可信设备认证。定时清理保留今天及之前 89 个
北京时间自然日；首次采集时间独立保留。上线前导出 D1 备份再应用 `0003_website.sql`，
部署 Worker 后更新官网静态脚本；Pages Service Binding 无须修改。回滚官网脚本可停止
新采集；数据库为增量表，回滚 Worker 时保留表即可。此操作不更换任何安装包或更新源。

### 下载点击按安装包系统展示（2026-10-21）

官网关键指标下方直接展示 macOS · Apple 芯片、macOS · Intel、Windows 三行下载统计，
分别显示点击次数、同一版本内去重访客和点击占比；未点击版本显示 0。分类来自已采集的
`target=arm/intel/windows`，不以浏览器系统替代下载目标；跨版本访客可能重复计入，
不能将各版本访客之和视为总去重人数或已安装用户。沿用既有日期和访问设备筛选；
CSV 同步补全三行。只调整后台展示，不增加采集字段、数据库写入或查询次数。


### 同步独立下载指引与渠道统计（2026-10-27）

以当前官网 `download.html` 为准，新增 `download-guide` 访问落点/区块，保留首页
旧锚点。旧版脚本曾将下载指引访问归为 home/download，无法回溯拆分。
下载事件新增可选 `channel=quark/github`；旧脚本继续接受，缺失渠道归为 unknown。
`0004_website_channels.sql` 仅增加带默认值的 channel 列；上线前导出 D1 备份。
先应用迁移、部署后台，再发布官网 v4 采集脚本，避免新事件被旧校验拒绝。
后台新增下载渠道面板和 CSV 维度，同一日期/设备筛选生效，渠道内访客独立去重。
不采集分享链接、文件名、版本号、完整 URL 或查询参数。

官网 Windows 完整离线 ZIP 的夸克点击、Mac 两渠道和 Windows GitHub 在线安装器
分别记入点击统计；GitHub 快照补计 `Stella-Windows*-setup.exe`，仍排除组件 ZIP、
增量包和说明文件。夸克无法获取实际文件下载次数，后台明确 GitHub 请求数不含夸克，
点击不能证明传输完成。此更新只涉及官网统计与后台，不更换任何安装包或更新源。

### 介绍视频与 AI 源码安装互动（2026-10-31）

以当前官网为准，官网新增介绍视频页 `watch.html` 和下载页 AI 源码安装区
`#agent-install`，下载页同时提供 Windows 测试版提示和 1.1.9 在线安装器。
`analytics-20261031.js` 保留既有 pageview / section / download 事件，并新增
匿名互动事件：`copy`（mac / windows）、`tab`（arm / intel / windows，含页内系统跳转）、
`video`（play）、`chapter`（00–07）、`assistant`（workbuddy / doubao / qwen /
lingma / trae）。只上报控件类别、公开编号与粗分类，不上报页面文字、章节标题、
复制内容、完整 URL、查询参数、文件名或账号。视频播放每次打开页面最多计一次；
系统标签只在切换时计；章节使用按钮上的公开编号。复制点击不证明复制成功或已安装；
AI 助手入口只表示点击了外链，不记录后续页面或对话；Windows 测试版提示为自动展示，
不单独采集。

`website_interactions` 为独立增量表（`0005_website_interactions.sql`），不修改
既有 `website_events` 或历史分类；90 天清理同时覆盖两表。后台 `/api/website` 在原有
字段上增加 `copies`、`tabs`、`video_plays`、`chapter_seeks`、`assistant_clicks`
及 `copy_targets`、`tab_targets`、`chapter_targets`、`assistant_targets`，
并增加 `interaction_trend` 每日互动次数；日期和设备筛选、CSV 导出、空状态与零值行一致生效。新增区块
`watch` / `agent-install` / `film` / `chapters` 计入内容关注或首次落点。

发布顺序：先导出 D1 备份，应用 `0005` 迁移，再部署 Worker，最后发布官网脚本；
旧版脚本继续兼容。互动数据从新脚本上线后开始，不能补采。章节标题仅保存在后台
展示映射中，官网只上报编号；章节调整时同步后台映射，未知编号显示为“章节 NN”。


## Statistics coverage correction (2026-11-05)

Managed source launchers (Mac source app and Windows source host/server) enable
`STELLA_SOURCE_STATISTICS=1` after preparing their independent runtime. The shared
settings panel reads/writes `/api/source-statistics`; PUT requires same-origin and
strict boolean settings. Current source defaults to enabled without a prompt,
preserving existing explicit opt-out. The sender reuses
the Windows installation state/transport with a source channel and the same random
UUID across upgrades. Public runtimes do not enable this second sender.

Successful Mac/Windows/source reports retain the rolling six-hour interval.
Failures reserve a persistent retry delay of 5 minutes, doubling to at most one
hour; a successful 204 restores six hours. Existing installers require an explicitly
authorized future release to gain the new sender behavior. Source users need to
update and restart to adopt the default-on behavior (previous opt-out stays off). No historical usage can be recovered
from installations that never reported.

Migrations 0006 and 0007 are additive: preserve the old UTC daily_activity table,
add installation channel (unknown for historical reports), timestamped application
samples, and a separate clipboard-success table. Shanghai daily counts use actual
new samples; dates before sample history are uncollected. Thirty-day totals still
use existing installations.last_seen, preserving historical reported devices.
Back up D1 before applying these migrations, then deploy Worker before the website.

Website copy counts retain their historical meaning as click attempts. New
copy_success events only follow successful Clipboard API/execCommand results.
Visitor/session/recent/daily identity counts include interaction-only traffic;
pageviews and download clicks retain their event-specific definitions. Keyboard,
click and history platform changes emit one event when selection actually changes.
Website delivery retries reuse event UUIDs for D1 idempotence, at most three tries
with a 40-event memory queue; no persistent offline queue; opt-out clears retries.
CSV distinguishes attempts from successes. Historical clicks cannot be relabeled
as clipboard success. Browser privacy preferences remain honored.

`python3 scripts/metrics/snapshot_source_traffic.py` uses owner-authorized `gh api`
to refresh the protected source-traffic.json snapshot. It contains the available
14-day UTC clone/view window with a fetch timestamp; it is a snapshot, not an
automatically refreshed live counter. Clone sources may include automation,
updates and repeats, and are never imported into active-device counts. GitHub
traffic older than the available window is unavailable without prior archives.

Rollback: restore prior Worker/website revisions and leave additive tables intact.
Do not remove or rewrite existing installations or historical website events.


## Default-on usage statistics (2026-11-05 user decision)

The owner explicitly selected default-on basic usage statistics without a
first-launch consent prompt. Source and future Windows/Mac builds report on first
successful runtime startup unless the installation has explicitly disabled reporting.
The existing setting remains available to turn reporting off/on. Existing false
preferences are preserved; corrupt/symlinked Python state fails closed rather than
silently replacing an identity. New Python preferences are initialized under the
same cross-process lock as reports, preserving identity and six-hour gating.

The settings API/bridge retain their existing `allowed` field and legacy storage
keys for compatibility. The source/Windows settings panel opens only when clicked;
Mac's settings menu also opens only when chosen. No additional fields, business
data, account IDs, fingerprint, cookies or raw IP storage are introduced. Successful
reports retain six-hour sampling and failure backoff. Website collection remains
at its existing default-on behavior, honoring website opt-out and DNT/GPC.

Backend labels now describe successfully reported installations, without implying
all installed/running users are covered. Source updates take effect after users
update and restart; existing public binaries keep their prior behavior until a
separately authorized installer release. This source/admin change publishes no
installer, update archive or feed, and cannot backfill unreported historical use.


## 管理后台改版（2026-11-23，已获确认部署）

后台当前有效指标优先：累计成功上报安装标识、六小时活跃、近 30 天设备、系统分类、每日趋势与上报版本。
GitHub 源码仓库流量仍每天北京时间 10:17 尝试同步，不是停止更新的历史指标；最近窗口总数与日历史分开展示，不累加每日 uniques。
旧安装包渠道仍可能增加请求或点击，官网点击按 90 日滚动保留，不标为冻结累计。旧 UTC 每日记录折叠并保留原口径，服务端仍会写入，不标为冻结数据。

`GET /api/summary` 增量增加 `systems`，范围与 active_month 相同，按 received_at 回退 last_seen 筛选滚动 30 天。
分类依据：Windows 前缀；source + 协议号 2026110501 + 非零三段数字，已核对源码发送端使用 platform.mac_ver；
其余为 unknown。不根据版本相近、官网访问系统或 User-Agent 猜测设备平台，不回写历史记录。
非零数字格式仅对已审计的 source 协议适用，不扩展到未知渠道。客户端平台不是可信硬件认证。
后台不保存原始 UA，现有源端和 Windows 端共用 UA，因此 UA 无法用于历史拆分。
版本区注明源码协议号不是产品版本；后续若需产品语义版本、提交号和明确平台，需独立客户端协议升级。

本次只更改独立管理服务及其测试、说明；无数据库迁移、不改变客户端上报或六小时采样。
保持 Pages Service Binding、登录鉴权、消息发布确认与 Worker 定时任务，生产上线需用户确认。

用户确认后已部署源码提交 225643d 至 stella-public-admin；生产版本 854432eb-eb56-4990-acf3-85c45a78a6ca。Pages 入口通过既有 Service Binding 生效，无需重复部署入口。正式域名鉴权后 HTML、导航资源、summary、website 与 source-traffic 接口均返回 200，系统分类总和与 active_month 一致。无数据库迁移或生产数据改写。


## Statistics integrity and daily activity (2026-11-30)

The application dashboard uses distinct saved installation samples since midnight
in Asia/Shanghai for `today_active`. The existing `online` and rolling `active_day`
fields remain available for older consumers; they are not the calendar-day metric.
The six-hour save gate is unchanged. A session ending soon after midnight can be
missed; the value is sampled activity, not people or exact daily presence.

Successful duplicate reports within the gate no longer write `telemetry_receipts`
or increment a health counter. The new health outcome `sampled` counts saved
samples; historical `accepted` counts requests and must not be added to it.
Reject/error diagnostics continue to count observed errors. Historical receipt
timestamps are retained and compared with `last_seen` when calculating rolling
activity, so a stale legacy receipt cannot mask a later saved sample.

GitHub Actions runners, explicit disposable-profile verification, and Mac test
auto-quit launches must not contact the production application telemetry endpoint.
Historical records are not deleted: they can contain both real and test identities
and cannot be safely separated using the retained anonymous data. The dashboard
warns about this for cumulative, rolling, system and historical daily figures.

`APPLICATION_CLEAN_SINCE` is an optional Unix timestamp in seconds. Leave it unset
until the test-isolation fix is active in the source used by all relevant CI jobs
and older unisolated jobs have stopped. After verification, record the non-secret
cutoff in `services/public-admin/wrangler.jsonc` under `vars` as a persistent string,
and deploy that exact configuration. Do not claim the cutoff is active while it is
unset or in the future. On its first Shanghai day, `today_active` and the trend
exclude samples before the cutoff; prior calendar days remain available with the
contamination warning. This does not authenticate real devices or retroactively
clean lifetime/30-day figures. Retain the cutoff in every subsequent deployment.

Website changes prevent the homepage's embedded guide from adding another pageview
or section view, retain its genuine interactions, and ignore browser automation
when identifiable. Landing pages now mean the first recorded pageview per session
within the selected range. Codex and all current film chapters use explicit public
identifiers; legacy chapter codes remain visible. Deploy the backend allowlist
before the website script. Historic website events are retained; this cannot
retroactively distinguish automated or embedded pageviews.

No database migration, data deletion, installer, Sparkle archive, update feed,
or source-stable promotion is part of this work. Backend and website deployment
remain separate from the local preview and require the applicable review.

Configured clean-sample cutoff: 2026-11-30 01:56:15 Asia/Shanghai (Unix 1795974975).

### Production verification (2026-11-30)

The user approved deployment. Worker source `88ebdd6` was deployed as version
`5de32106-5b25-4ce9-bea3-7746591ce2d6`, retaining the existing D1 binding,
secrets and schedules. The authenticated production dashboard, summary, website
statistics and source-traffic endpoints returned successfully; the daily count
matched the preserved D1 samples after the configured cutoff. The production
website was published from `stella-downloads` commit `5ed1c86`; GitHub Pages
reported a successful build and the public homepage, download guide, video page
and analytics script served the revised version. An automated browser verified
the dashboard and site without sending website telemetry. No historical records
were deleted, and no installer, update archive, feed or stable source ref changed.

## 管理后台易用性改版（2026-12-02）

官网访问、应用统计和系统消息按使用任务分区。常用指标标明统计范围、数据来源和计数方法。官网每日浏览、每小时浏览和应用每日活跃图支持鼠标悬停、触摸或键盘查看数值，也可以展开数据表。官网 CSV 使用当前筛选条件，日期明细保留已采集的零值并标出尚未采集的日期。读取失败时，页面会提示是否仍显示上次数据。

应用总量、系统分类和诊断明细使用同一批 D1 查询，使系统分类与近 30 天上报量采用同一时点的数据。上报通过请求预检和限流后才计入诊断，六小时内成功收到的重复上报仍跳过写入。旧诊断记录保留原有口径。

GitHub 源码流量在展开明细时读取，可手动刷新。最新快照保留 GitHub 分别返回的浏览与获取源码记录，日期不齐全时仍会更新。长期逐日历史只写入两项都返回的日期，已有历史值继续可查，缺值显示为「—」。

公告沿用撰写、预览和确认发布流程。发布结果不明时，可以在同一窗口重试原内容。后台随请求复用发布编号，服务端利用已有消息主键查回首次结果。页面向下滚动时，章节导航固定在顶部。点击章节后，目标标题停在导航下方。图表提示框打开时调整窗口宽度，提示框会重新定位。

### 生产部署（2026-12-02）

北京时间 19:07 部署已获用户确认的源码提交 `a4785a5`。Worker 版本 `41dbba2d-9c6d-4536-99e3-64fe9ad805ad` 承载全部生产流量，沿用现有 Pages 入口、D1 数据库及定时任务。此次无数据库迁移。

正式域名已验证登录限制、后台页面与构建资源、统计接口和公告只读接口。桌面及手机宽度验证了章节导航吸顶和跳转，三张图的提示值与明细表一致，窗口缩窄时提示框仍在图内。后台 39 项测试全部通过。

### 生产部署（2026-12-26）

经用户确认，北京时间 23:05 从本地管理服务发布响应式界面、统计图表与公告流程修复。Cloudflare 已确认 `stella-public-admin` 版本 `251b3c61-9244-405f-a952-9589fd237c3f`（部署标签 `admin-ui-20261226`）承载 100% 生产流量。上一版本为 `41dbba2d-9c6d-4536-99e3-64fe9ad805ad`。沿用 Pages 服务绑定、D1、限流和两项定时任务，无数据库迁移。

后台 54 项测试通过。正式域名核对了未登录跳转和统计接口访问限制、管理员登录、12 个静态文件与本地内容一致性、官网两组筛选、应用统计及系统分类合计、仓库流量和公告列表。线上未发布或撤回公告。验收时本机网络出现间歇性连接超时，使用已有本地代理完成文件和接口复核，未修改系统代理设置。随后隔离 Chromium 直连正式域名成功，验证桌面图表切换、390 像素宽度的章节跳转、应用统计、系统消息和公告预览。
