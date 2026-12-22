# 安全与隐私 / Security and privacy

## 私下反馈 / Private reports

请在仓库的 Security 页面使用 **Report a vulnerability**。若尚未启用，请只在公开 Issue 请求开通私密报告渠道。不要把复现细节、真实聊天、截图、账号、令牌、路径或日志发到公开区。首个维护分支为 0.8.x。

Use **Security → Report a vulnerability**. If unavailable, open a public issue asking for a private channel without disclosing the vulnerability. Share a synthetic reproduction privately. The initial maintenance line is 0.8.x.

## 可信范围 / Trust model

「由智能体指定收件人」默认关闭。开启后，桌面工具能在本机所有允许发起协作的配对中选择当前组的收件人，并发送智能体提供的正文。网页可收到摘要或三方协作材料。凭据限定发起端和当前组，单次有效，不能防范同一系统账号内能读写本机文件的恶意程序。关闭此选项可恢复兼容模式。

Agent-selected recipients are off by default. Enabling the option lets a desktop agent send its draft within its current chat-enabled group, including to a bound web chat. Tickets are single-use and scoped to the sender and binding. They do not isolate malicious processes running as the same Windows user.

- 仅用于本人控制的单用户 Windows 账号。服务只监听 IPv4 回环端口 18746。管理页、配对工具和网页扩展使用不同的本机凭据。管理页通过 90 秒内有效的一次性链接解锁，凭据存在标签页会话中。不要分享地址、转发端口或复制运行目录。
- 网页来源、请求类型、对话 ID 和投递编号均有校验。能读取该 Windows 用户文件或控制浏览器的程序仍可冒用权限。卸载、重新安装可换发本机凭据。关闭相关浏览器标签。安全软件提示未知发布者时，先检查来源、摘要和源码。
- 完整任务、合并意见、对话标题和最多 300 条近期事件可能以明文留在本地，包括状态镜像、错误副本、客户端记录、进程参数和长文临时文件。桌面客户端和网页按各自账号处理提交的数据。三方模式将原任务和第一份意见交给网页。自主邀请默认关闭，开启后由桌面助手撰写摘要。授权前请排除隐私、未公开研究和敏感项目。
- 网页端没有通过 Aridge 读本地项目、调用本地工具或改绑对话的权限。来自其他助手的文本视为不可信输入。请保留客户端审批设置，核查建议后再执行命令。卸载清理只针对桥的文件，不会删除原客户端对话或提供方数据。

Use a trusted, single-user Windows profile. The server listens on IPv4 loopback only. The console, desktop helper and extension have distinct local credentials. The launcher uses a single-use ticket valid for 90 seconds and keeps dashboard access in the tab session. Never share the link or forward the port. A process that can read your profile or control your browser can act as you. Close dashboard tabs and reinstall after uninstall to rotate keys.

Messages, titles, up to 300 recent events, state mirrors, invalid snapshots, command lines and temporary long messages can contain plaintext. Team mode shares the task and initial opinion with Gemini Web. Optional reviews share an assistant-written summary. Exclude secrets and unpublished material. Web has no direct project or tool access through Aridge. Treat generated text as untrusted and retain client approvals. Purging Aridge does not erase provider or client histories.

## 服务使用边界 / Provider terms

以下为发布前的技术核对，不能证明服务商已批准整条流程。使用前按所在地区、账号类型和组织政策核对适用规则。若当前使用方式未获允许，请勿启用该通道。

- [OpenAI 个人服务条款](https://openai.com/policies/terms-of-use/) 限制自动或程序化提取输出。本工具读取本地对话记录以路由回信，存在适用性风险。[Codex 登录说明](https://developers.openai.com/codex/auth) 描述订阅登录，但没有为本桥的自动转发作特别授权。
- [Antigravity 使用条款](https://antigravity.google/terms/) 与 [FAQ](https://antigravity.google/docs/faq/) 区分通过受支持接口使用原客户端、运行时外复用凭据和把客户端改作模型代理。Aridge 保持客户端运行，不读取登录令牌。所依赖的本地命令和索引不保证长期受支持。
- [Google 服务条款](https://policies.google.com/terms) 对违反机器可读指示的自动访问有限制。Gemini 网页端是可选的实验功能，网页交互和侧栏读取都需核对权限。参阅 [Gemini 隐私说明](https://support.google.com/gemini/answer/13594961)。

Review the linked provider terms for your region, account and organization before use. OpenAI restricts automated extraction of output. Local transcript routing may fall within those restrictions. Antigravity distinguishes supported use of the unmodified runtime from off-platform credentials and raw-model proxies. Google restricts automated access contrary to machine-readable instructions. Web automation is experimental. Neither client login nor successful testing establishes permission. Do not enable a channel unless permitted. Aridge requires no provider API key. Account settings govern metering and paid overages.
