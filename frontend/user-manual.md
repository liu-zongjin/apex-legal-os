# Stella 使用说明书

## 1. 从工作台开始

第一次使用，可以打开[新手引导](/?manual=guide)跟着图示操作。已有资料时，从下面三个入口开始。

- **收录资料**　打开[添加知识](/?manual=add_knowledge)，粘贴网页链接或上传文档。保存后，在[全部知识](/?manual=all_knowledge)搜索标题。
- **办理案件**　打开[新建案件](/?manual=case.new)，录入当事人并绑定材料文件夹。随后在[案件中台](/?manual=case_workflows)选案，整理时间轴或分析材料。
- **查资料、问问题**　在[知识中心](/?manual=center)按争点查已核验的结论，或打开 [AI 增强](/?manual=ai.ask)选择检索来源和文件。

[返回首页](/?manual=home)会保留首页原有筛选。[效率中心](/?manual=tools)按案件系统、文书、AI、工具和邮件组织入口，可调整分组和顺序。打开多个页面后，用[页面总览](/?manual=pages)按分类找回页面，或展开顶部的标签组切换。

从本页打开功能后，可在顶部「设置」标签组中选「使用说明书」继续阅读。关闭本页后，可在[设置](/?manual=settings)顶部重新打开。

## 2. 安装与服务配置

Mac 使用桌面工作台，Windows 使用本机浏览器。首次安装请按[官网安装指引](https://liu-zongjin.github.io/stella-downloads/download.html)选择系统，把对应的源码安装指令交给本机 AI 助手。带更新器的版本可用「检查更新」查看稳定版，确认前先核对[备份文件](/?manual=setting.backup-files)。

### 接入模型、搜索和扩展

收录本地文档、登记案件可以先做。需要在线服务时，打开[设置中的「AI 与扩展功能」](/?manual=group.ai-extensions)，按用途配置。

- [AI API 管理](/?manual=ai-api)　选择服务商，填写并保存密钥，点「检测」。连接成功后，选择默认服务和模型，也可以为不同业务指定模型。
- [搜索引擎 API](/?manual=search-api)　配置联网检索服务。在 AI 增强的「检索来源」中选择「联网搜索」和引擎，搜索词会发送给所选服务商。
- [OCR 配置与测试](/?manual=ocr)　配置文字识别并测试连接。处理扫描件时，留意所选模型能否直接读取图片，以及页面是否提示授权使用云端 OCR。
- [MCP 服务管理](/?manual=mcp)　查看外部数据服务和授权状态，配置后测试连接。在问答中按需选择服务。
- [Skill 管理](/?manual=skills)　查看本机技能的说明、文件和使用情况。提问时通过「Skill」选用。
- [WorkBuddy 连接器](/?manual=workbuddy)　仅在本机配置。连接前逐项选择允许访问的资料，之后可修改权限或撤销连接。

### 邮箱配置

选择要配置的账号类型，直接打开[QQ 邮箱](/?manual=mail.qq_mail)、[腾讯企业邮箱](/?manual=mail.qq_exmail)或[网易企业邮箱](/?manual=mail.netease_exmail)的表单。按指引取得客户端授权码或专用密码，填写完整邮箱地址，保存并检测连接。然后到[电子邮箱](/?manual=qq_mail)查收邮件。

## 3. 收录、检索与阅读

### 网页、文档与录音

- [网页链接](/?manual=add.url)　粘贴文章网址，收录后检查标题、正文和来源。点「打开正文」可直接阅读，从该文章再点「添加知识」可回到收录结果。
- [上传文档](/?manual=add.file)　拖入或选择 PDF、Word（.docx）、Excel（.xlsx）或 TXT，单个文件不超过 20 MB。[本地路径](/?manual=add.localpath)可导入本机可访问的 PDF、.docx、TXT 和无后缀文本文件。
- [空白文档](/?manual=add.blank)　先填标题，再撰写正文。编辑时可以插入表格。导入的 Excel 可在表格页编辑，切换工作表或翻页前先点「保存修改」，再导出已保存的表格。保留原件，核对公式和格式。
- [会议录音](/?manual=recording)　可以录音或上传音频。首次录音需允许使用麦克风。核对转写中的人名、日期和数字，再保存整理结果。

### 法规收录与更新

在[国家法规库](/?manual=add.national-law)输入法规名称，检查公布机关、版本和收录状态。已有记录可直接打开正文。核对效力和施行日期时，请查看对应的官方记录。

打开[更新检测](/?manual=add.check)，选择要比对的法规后点「检测选中法规」，也可点「检测全部法规」。逐项查看匹配结果和正文差异，确认后再点「更新选中项」。

### 搜索与目录管理

在[首页搜索框](/?manual=search)输入关键词，按标题、正文、摘要、作者、标签或笔记缩小范围。可在[搜索设置](/?manual=setting.search)调整默认范围。在「全部知识」或[法律法规](/?manual=laws)用「全部」「标题」「正文」搜索而本地未命中时，联网状态下还可自动查询国家法规库和权威官网。

左侧「搜索目录」可按目录名称或已收录的法规标题查找。点「管理」可以分别整理[法规分类](/?manual=directory.laws)、[专业领域](/?manual=directory.domain)、[自定义库](/?manual=directory.customLib)和[作者](/?manual=directory.author)。法规分类可拖动排序，仲裁规则在「法律法规 → 仲裁规则」中查看。

在[待确认建议](/?manual=directory.suggestions)查看新主题。点「查看全部」核对相关文章、主题出现的位置和已有的同名分类，点文章标题可预览正文。

打开[重新分类](/?manual=directory.history)，点「开始检查」可按本地规则找出可补充的分类，勾选并确认后只新增分类。「复核原分类」默认保留原有关联，只移除勾选并确认的项目。「全库自动归类」会重新计算，可能移除旧的自动分类并调用 AI。

### 阅读、笔记与回收站

打开文章后，用左侧目录定位章节，在正文中选中文字添加笔记。右侧可查看笔记，打开关联知识可回到对应依据。编辑正文后请保存。稍后可从[最近阅读](/?manual=recent_workspace)找回文章。

在[我的笔记](/?manual=notes)按来源、月份、【标记】或 #标签 筛选。搜索时可选「笔记」「摘录」「来源」或「含关联正文」。点「打开原文」定位摘录，知识库笔记还可以关联案件。法答网笔记点「打开答问」回到原文编辑。

星标和待复习标记保存在当前设备。可随机回顾，也可导出 Markdown 或纯文本。默认导出当前结果，进入批量选择后只导出勾选项。

误删的文章可在[回收站](/?manual=trash)中查看和恢复，保留期为 30 天。单独删除笔记会永久移除该笔记及其案件关联，请在确认前核对。

## 4. AI 增强与材料分析

### 选择来源，带入材料

1. 打开 [AI 增强](/?manual=ai.ask)，选择模型。若从文章、目录或案件进入，先看顶部的「回答范围」。也可从首页[基于当前结果问答](/?manual=ask_results)，最多带入当前列表前 10 篇文章。
2. 打开[检索来源](/?manual=ai.sources)，按需选择知识库、法答网、公开案例或联网搜索。普通问答中，手选「MCP 来源」只查所选服务。「自动 MCP」使用本地知识库和自动匹配的服务，法答网和文件不参与。案件中台可把 MCP 作为案件材料的补充来源。
3. 在[添加文件](/?manual=ai.files)中选择本地文件或案件文件。需要遵循既定写作或检索步骤时，打开 [Skill](/?manual=ai.skill) 选择技能。
4. 写清问题、资料范围和希望得到的结果。按 Enter 发送，Shift + Enter 换行。支持思考深度的模型可在发送前选快速、轻度、深度或最深，深度会影响耗时和费用。

> 即使只检索本地知识库，在线模型也可能接收问题和附带材料。发送前请核对所选服务、文件及保密要求。

### 保存搭配与核对引用

常用的模型、来源、思考深度和 Skill 可在[固定搭配](/?manual=ai.preset)中命名保存。再次应用时，请另行核对当前文章范围、文件和搜索引擎。

在[对话设置](/?manual=ai.options)中查看长期记忆、上下文和策略总览。「暂停跨对话记忆」会暂停长期记忆和跨对话召回，当前对话的上下文仍会使用。可在[历史问答](/?manual=ai.history)中搜索旧对话。

点击回答中的引用，核对文章段落、PDF 原页或裁判文书。留意引文属于当事人陈述、法院认定还是裁判理由。若提示未定位、仅有片段或案号待核实，请先查阅全文。

跨案件查进展和一张网记录，可用[案件 AI 管理](/?manual=case_ai)。要分析一组指定材料，进入案件中台的[材料分析](/?manual=flow.tasks)，选择案件，添加文件或粘贴文字，写明任务，再提交并复核引文。

## 5. 案件管理与系列案

### 建档和查找案件

在[案件管理](/?manual=case_manager)的「案件信息」中按案名、当事人或案号检索。找不到时，展开归档和垃圾站继续查找。可从[委托人管理](/?manual=case.clients)和[对方管理](/?manual=case.opponents)维护常用主体。

[新建案件](/?manual=case.new)时可手工录入，也可点「选择案件材料」，选定本地文件夹并勾选起诉状、答辩状或合同，让 AI 辅助填写。逐项核对委托人、其他当事人、案由和名称，确认后保存。

点击案名下方的分区导航，可直达案号、联系与备忘、待办等记录。在案号表点「查看日期」，对照各审级立案和判决送达时间。

在「案件文件夹与文书」中绑定本机文件夹。点路径可复制完整地址，点「案件中台」旁的「＋」可带入本案办理合同、文书合集、案卷归档或自动化立案。案件台账、备忘录及阅读笔记在案件详情中查阅。

### 提醒和日历

- [待办事项](/?manual=case.todos)可单独创建，也可关联案件。登记[开庭提醒](/?manual=case.hearings)时请核对案号、时间和地点。
- 在[财产保全](/?manual=case.preservations)核对被保全人、财产和续封安排。在[上诉/异议期](/?manual=case.appeals)核对送达日期、期限和提醒。
- [案件日历](/?manual=case.caseCalendar)可按事项类型查看日程。[首页提醒中心](/?manual=reminders)按类别汇总近期事项，点击分类可展开列表。[案件可视化](/?manual=case-stats)可查看整体统计。

### 系列案工作台

[新建系列案件](/?manual=case.series)时先填写共同当事人和系列案件名称，可上传电子表格生成首批子案。已有系列案从[案件信息](/?manual=case_manager)中打开，在「系列操作」里设置默认打开的页面。

- **系列案中台**　查看逾期、今天和未来七天的事项，点记录回到子案。选中多个子案后可用 AI 比对共同点、差异和待核查事项，点引文核对记录。
- **子案信息主表**　直接搜索子案，在「数据」中按阶段筛选。使用「材料收案」或 Excel 导入时，先按案号查重，检查新增及补充内容。批量操作前再次确认勾选范围。
- **系列案公共信息**　按目录定位共同字段，可原位修改一项或集中编辑。更改共同信息前先核对适用的子案。

## 6. 一张网、司法短信与立案

### 连接法院服务

在[一张网的登录、同步与下载设置](/?manual=court-settings)里配置账号，保存后按官网提示完成身份核验。回到[一张网](/?manual=court_online_service)，可按以下分类查看同步结果。

- [待办](/?manual=court.todo)、[消息](/?manual=court.message)和[电子送达](/?manual=court.delivery)可按关键词查找记录，核对案号、法院和关联案件。单击文书图标或名称可预览，按 Esc 退出。预览本身不会签收、归档或标为已读。
- [我的案件](/?manual=court.cases)和[立案预约](/?manual=court.layy)可按审判、执行或破产分类查看。[开庭扫描](/?manual=court.hearings)可核对开庭信息。
- 在[在线阅卷](/?manual=court.readings)查看阅卷状态，按授权范围浏览或下载卷宗。在[卷宗下载进度](/?manual=court_downloads)查看文件数和进度，部分失败时按提示重试。

[法院通讯录](/?manual=court_directory)可按法院、部门和承办人查找联系方式。

### 司法短信和送达归档

在[司法短信](/?manual=case.judicialMessages)查看通知，核对识别出的案号、日期和对应案件。Mac 用户可在[司法短信设置](/?manual=case.sms-settings)调整读取间隔，并检查「信息」同步与权限。Windows 用户可按页面提示导入文本或截图。

在[电子送达自动归档](/?manual=setting.judicial-delivery)选择只处理此后新送达、近一个月及此后新送达，或所有时间。筛选依据为一张网的送达时间或短信接收时间。核对案件关联及文件夹路径后，再检查归档结果。

### 自动化立案

打开[自动化立案](/?manual=automated_filing)，选择「申请执行」或「一审民商事诉讼」，指定本案的「网上立案」文件夹或子目录。只想先核对内容时，选「仅识别材料」。需要更新案由时，到[自动化立案设置](/?manual=setting.automated-filing)查看或更新官网案由目录。

> 「识别并写入官网草稿」在资料齐全时会上传材料并写入法院官网。生成确认书时可能使用官网已保存的签名。操作前请核对法院、当事人、代理关系、请求、收款账户和附件。写入后查看执行记录，回到官网复核并由本人最终提交。

## 7. 案件中台与案卷归档

在[案件中台](/?manual=case_workflows)顶部搜索案名或案号，先确认当前案件。若已经在案件详情中，直接点「案件中台」即可带入该案。

- [案件时间轴](/?manual=flow.timeline)　选择诉辩材料或证据，按日期查看事件。点击引文对照原页，核对我方、对方和待确认材料的归属，再保存复核结果或导出。
- [诉讼可视化](/?manual=flow.visualization)　选择材料生成图稿，对照依据核对人物、关系和时间，保存修改后再复核或导出。
- [材料分析](/?manual=flow.tasks)　交办分析任务，查看处理进度、结果和原文依据。可从历史记录重新打开任务。
- [案件关联知识](/?manual=flow.knowledge)　用案件材料或研究问题查找知识库中的相关文章，核对匹配理由和引文后再关联。
- [核对文书事实](/?manual=flow.fact)　选择待核对文书和依据材料，逐项查看事实与出处。已有时间轴时，可沿用同案材料。
- [按文书编排证据](/?manual=flow.evidence)　选定文书和证据，检查证明事项与材料对应关系，调整顺序并保存。
- [案件研究](/?manual=flow.research)　围绕当前案件提出研究问题，查阅历史问答和导出结果。

### 生成电子案卷

在[案卷归档工作台](/?manual=case_archive)选择已绑定文件夹的案件，给材料分类并核对目录。先「保存归档清单」，再生成电子案卷。默认输出到案件文件夹下的「Stella案卷归档」。

[案件文件夹命名](/?manual=setting.case-folder-names)可调整归档等六类输出目录的名称。「保存并应用」也会更新可访问的已绑定案件文件夹。若有未完成的重命名，恢复访问后再重试。

## 8. 知识中心、法答网与探索

[知识中心](/?manual=center)围绕可以追溯到原文的法律结论组织资料。[今日](/?manual=center.today)可查看收藏和最近使用的知识。在[查知识](/?manual=center.search)输入争点、案情或法条，打开结论查看适用条件与来源。[5 分钟复习](/?manual=center.review)可按领域回顾，[治理](/?manual=center.governance)用于审核和整理结论。合并前请对照原文。

在[法答网](/?manual=fada)按问题、答案、法律依据或笔记检索精选答问。先看核心结论，再核对原文、发布日期和引用依据。阅读中可记笔记，也可将答问带入 AI 增强。

[探索](/?manual=explore)提供三种查找外部资料的方式。

- [法律检索](/?manual=explore.search)　选择检索来源和时间范围，输入关键词，查看原文后按需收录。
- [企业尽调](/?manual=explore.enterprise)　输入企业名称或统一社会信用代码，选择查询方案和项目，逐项核对主体与信息来源。
- [动态监测](/?manual=explore.monitor)　查看关注主题和企业的更新，管理监测任务与简报。可用来源和推送方式取决于服务配置。

[今日推荐](/?manual=recommendations)可浏览推荐文章，[知识库统计](/?manual=kb_stats)可查看来源、领域分布和收录情况。

## 9. 文书、计算与日常工具

### 生成文书

单份文书可选[所函](/?manual=suohan)、[授权委托书](/?manual=power_attorney)、[法定代表人的证明书](/?manual=rep_identity)或[业务审批表](/?manual=business_approval)。同一案件要出多份文书时，使用[文书合集](/?manual=document_bundle)，核对带入的主体、案号、授权范围和落款，查看预览后导出。

在[品牌标识](/?manual=setting.brand)中维护律所名称、文号简称、联系方式和律所 Logo。办理委托代理合同时，可以先检查[委托代理合同模板](/?manual=setting.contract-template)，再从案件详情进入合同页面。

### 计算工具

- [利息计算](/?manual=calc.interest)　填写本金、起止日期、利率和还款情况，逐段核对计算明细。使用 AI 提取参数时，请与原文对照。
- [诉讼仲裁费计算](/?manual=calc.fee)　选择费用类别、机构及案件类型，填入金额后查看分段结果。
- [风险代理律师费计算](/?manual=calc.risk)　输入标的金额，核对各档金额和计算依据。需要留存时，可将结果关联到案件备忘录。

### 团队事务

[团队费用管理](/?manual=team_expenses)用于查看团队收支、垫付和备用金。[快速报批](/?manual=quick_approval)和[会议室预定](/?manual=mingsi_meeting)需要相应的办公系统支持，请先阅读入口提示，提交前核对资料和时间。

## 10. 邮件、发票、扫描件和下载

在[电子邮箱](/?manual=qq_mail)点击邮箱名称切换账号或设置默认邮箱。点「查收」刷新，向下滚动查看更早的邮件。写信时核对发件账号、收件人和附件后再发送。

单击邮件附件名可预览。PDF 支持翻页、跳页和缩放，图片可放大，Word 和 Excel 提供文字预览。按 Esc 或点击窗口外侧退出。需要保存时点「下载原件」。

[发票中心](/?manual=invoice_center)会带入当前邮箱。核对账号与起止日期，选择扫描范围，筛选并归集票据。使用自动归集前，请确认邮箱连接和任务设置。

[打印机扫描盘](/?manual=scanner_inbox)可连接局域网扫描信箱，查看扫描件，再选择案件归档或下载。在[下载中心](/?manual=download_center)按来源查看记录、状态和保存位置。保存到案件时请核对目标文件夹，清理前看清提示涉及哪些文件。

## 11. 设置、备份与迁移

[设置](/?manual=settings)顶部可以搜索设置项的名称和说明，输入不连续的关键字也能匹配。点击结果会定位到相应选项。

- [AI 与扩展功能](/?manual=group.ai-extensions)　配置模型、搜索、OCR、邮箱、MCP、Skill 和本机连接器。
- [工作空间](/?manual=group.workspace)　在[侧边栏](/?manual=setting.work-sidebar)中决定收起后是否保留图标。可查看[离线缓存管理](/?manual=setting.offline-cache)、[储存管理](/?manual=setting.storage)，调整案件目录和送达归档。
- [工作效率](/?manual=group.productivity)　调整[目录展开方式](/?manual=setting.directory)、[默认搜索范围](/?manual=setting.search)、[页面总览调出方式](/?manual=setting.open-pages)和[快捷键](/?manual=setting.shortcuts)。
- [外观与体验](/?manual=group.appearance)　在[首页工作台](/?manual=setting.home-workbench)选择展示内容、顺序、背景和快捷按钮。也可调整[主题与配色](/?manual=setting.color)、[启动与动效](/?manual=setting.launch)和[品牌标识](/?manual=setting.brand)。
- [账户与安全](/?manual=group.security)　在[登录与会话](/?manual=setting.login-user)管理登录方式。提供[个人中心](/?manual=personal_center)的版本可在[个人中心保护](/?manual=setting.personal-center)单独设置访问密码或指纹验证。
- [系统与支持](/?manual=group.system)　打开[使用说明](/?manual=setting.support)，或在[性能诊断](/?manual=setting.performance)查看资源使用情况和智能页面休眠设置。
- [备份管理](/?manual=group.backup)　查看备份计划和已有文件。可用选项取决于本机安装方式。

### 备份与换机

1. 在安装了 Mac 定时备份服务的设备上，打开[自动备份计划](/?manual=setting.backup)，设置数据库备份周期、时间和保留天数。上传文件按周单独存档。
2. 在[备份文件](/?manual=setting.backup-files)检查各类副本的日期。另行备份案件绑定的外部文件夹，并确认新设备上能重新配置账号、服务密钥和钥匙串凭据。
3. 复制或恢复数据前停止相关服务。换机后抽查文章、附件和案件文件夹，路径改变时重新绑定。请勿用运行中的数据库互相覆盖来同步两台设备。

## 12. 快捷键与常见问题

### 默认快捷键

Mac 上 Alt 对应 Option（⌥）。在[快捷键设置](/?manual=setting.shortcuts)点选键帽，搜索执行动作，选择组合键并保存。自定义后以设置页显示为准。

| 默认按键 | 功能 |
| --- | --- |
| Alt + 1 | [全部知识](/?manual=all_knowledge) |
| Alt + 2 | [添加知识](/?manual=add_knowledge) |
| Alt + 3 | [AI 增强](/?manual=ai.ask) |
| Alt + 4 | [案件管理](/?manual=case_manager) |
| Alt + 6 | [知识中心](/?manual=center) |
| Alt + 7 | [法答网](/?manual=fada) |
| Alt + 8 | [计算工具](/?manual=interest) |
| Alt + 9 | [所函生成](/?manual=suohan) |
| Alt + 0 | [授权委托书](/?manual=power_attorney) |
| Alt + Q | 聚焦当前页面的搜索框，例如[首页搜索](/?manual=search) |
| Alt + W | [基于当前结果问答](/?manual=ask_results) |
| Alt + E | [探索](/?manual=explore) |
| Alt + R | [今日推荐](/?manual=recommendations) |
| Alt + T | [我的笔记](/?manual=notes) |
| Alt + Y | [法定代表人证明](/?manual=rep_identity) |
| Alt + U | [知识库可视化统计](/?manual=kb_stats) |
| Alt + I | [页面总览](/?manual=pages) |
| Alt + O | [设置](/?manual=settings) |
| Alt + P | [效率中心](/?manual=tools) |

### 常见问题

- **AI 没有回答**　先在 [AI API 管理](/?manual=ai-api)检测连接，再检查[检索来源](/?manual=ai.sources)、回答范围和附件。使用外部工具时核对 [MCP 服务状态](/?manual=mcp)。
- **法院或邮箱连接失败**　按所用账号检查[一张网](/?manual=court-settings)、[QQ 邮箱](/?manual=mail.qq_mail)、[腾讯企业邮箱](/?manual=mail.qq_exmail)或[网易企业邮箱](/?manual=mail.netease_exmail)的配置，按提示重新授权或登录。
- **找不到案件文件**　在[案件管理](/?manual=case_manager)打开案件详情，核对绑定路径和访问权限。另存的材料可在[下载中心](/?manual=download_center)查找。
- **页面卡顿**　在[性能诊断](/?manual=setting.performance)查看已加载页面和内存占用。通过[页面总览](/?manual=pages)关闭暂时不用的页面，或启用智能页面休眠。

本说明按 2026 年 12 月 15 日的本机版整理。安装和版本信息可查阅 [Stella 官网](https://liu-zongjin.github.io/stella-downloads/)。
