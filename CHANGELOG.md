# Aridge · 版本记录 / Changelog

## 0.8.7

- 修复 Antigravity 正在回复时，中文模型按钮附带的 /btw 提示导致档位丢失的问题。可在当前轮进行时切换下一轮的档位，已提交的消息保持原选择。
- Keep the selected tier when the Simplified Chinese Antigravity button adds a /btw hint during generation. Changes apply to subsequent messages and leave the current submission untouched.

## 0.8.6

- Antigravity 现在支持中文和英文模型按钮。切换模型或档位后，桥只更新当前对话的记录。服务启动时也会尝试读取已显示的对话。
- 修复了模型已识别、查询仍显示旧错误的问题。若上次因无法识别模型而未提交，恢复后可以重新发起，原回执保留，旧稿不会自动重发。
- Aridge recognizes Chinese and English model selectors in Antigravity. Changing the model or tier updates only that chat. The reader also checks for a visible chat on startup.
- Status now reports the detected model. After a model check blocked the first submission, the pair becomes ready again when the selection is recognized. The previous receipt stays in history and no draft is replayed.

## 0.8.5

- Codex 用发信工具发起协作时，优先在当前轮接收答复。工具断开或轮次变化时，未确认的回信改用原队列。Antigravity 仍等待目标对话空闲。
- Return replies to a live Codex sender in the same turn. Unclaimed replies fall back to the original queue. Antigravity still waits for the target chat to become idle.

## 0.8.4

- 智能体指定收件人时，桥不再从聊天用语推断转发限制。停止或取消本轮会使待用的发送凭据失效。
- In agent routing mode, chat wording no longer blocks or redirects delivery. Stopping or cancelling a turn invalidates pending tickets.

## 0.8.3

- 已收件的网页对话长时间读不到回信时，后台只读核对已保存的答复，保留原页和用户草稿。
- Recover stalled replies from saved history in an inactive temporary tab. Preserve the original tab and drafts.

## 0.8.2

- 新增智能体选择收件人工具。按当前配对投递，凭据一次有效，普通插话不会改选目标。Antigravity 等待单对话空闲，生成期间可核对收件。
- Agents can choose destinations within the current pair with a single-use ticket. Steering no longer clears the selected audience. Check Antigravity receipts while waiting for the destination to finish.

## 0.8.1

- 逐步核对网页和桌面回执，管理页显示当前阶段和异常原因。
- Track delivery checkpoints and show stage-specific warnings on the dashboard.

- 网页端在确认未点击时保留原稿和编号，后台重新核对按钮、模型和输入框。已改动的草稿不覆盖，结果不明时只核对回执。
- A confirmed pre-click delay keeps the original draft and message ID. Check the editor, model and button again in the background. Preserve user edits and reconcile uncertain clicks without another submission.

## 0.8.0 · Preview

- 同一发起对话可延续刚完成的三方讨论或网页复核。管理页使用一次性入口，扩展与桌面配对工具分别鉴权。新增中英文安装、兼容性诊断、卸载和可选清除。首次升级后请用 Open-Aridge.cmd 打开管理页，第一次明确一次收件范围。
- Continue a completed team or web review in the original chat. Separate local credentials, a single-use dashboard launcher, bilingual setup, diagnostics, uninstall and optional purge. After upgrading, open Open-Aridge.cmd and specify recipients once.

## 0.7.2

- 回信提交前保存原文和目标。确认没发出时自动补送，客户端超时或回执丢失时仅核对原对话和已有队列。网页丢失时可重开一次只读原回答。
- Persist replies with their destination. Retry only before a confirmed launch. Reconcile uncertain deliveries using existing receipts and queue entries. Reopen a missing answer tab once for readback.

## 0.7.1

- 取消协作正文和网页复核的固定字数限制。超过命令行容量的桌面正文改用本地临时文本，保留原有投递次数和权限检查。
- Removed fixed character caps for tasks and reviews. Oversized desktop messages use temporary local text files. Delivery counts and access checks remain in force.

- 本机安装新扩展后，空闲时自动重载，管理页按实际回报确认版本。防止重复尝试、降级和复制不完整时重载。旧扩展首次升级需手动重新加载一次。
- The unpacked extension reloads when idle after a local update. The dashboard verifies the running version. Each target gets one attempt. Upgrading from 0.7.0 or earlier requires one manual reload.

## 0.7.0

- 每组可单独授权一次按需网页复核，意见先返回邀请者。更换网页对话自动撤销授权。
- 修正启动冲突、跨组阻塞、迟到回信、收件计时、暂停重载、过长合并和损坏状态恢复。网页核对原问题和正式答复首行。升级后重新加载扩展。
- Optional, scoped web reviews return to the requesting desktop for verification. Relinking revokes permission.
- Improved concurrency, receipt timing, recovery, length checks and reply attribution. Reload Chrome extension 0.7.0 after upgrading.

## 0.6.0 · 2026-12-21

- 管理页可切换中文和英文，记住浏览器中的语言偏好，并打开对应语言的使用说明。
- 顶部同时显示 Codex、Antigravity 和 Gemini 网页端。配对详情支持按标题管理网页对话。原有配对、记录、安装路径和 Chrome 扩展 0.5.0 沿用。
- 新增双语 README、安装与使用手册、MIT 许可证、发布检查清单。Windows x64 包含 Python，源码包不含。
- The dashboard now remembers a Chinese or English preference and links to the corresponding guide.
- All three clients appear in the overview. Manage Gemini Web chats by title from pair details. Existing pairs, history, paths and Chrome extension 0.5.0 remain compatible.
- Added bilingual documentation, an MIT license and release instructions. Only the Windows x64 archive bundles Python.

## 0.5.0 · 本地基线 / Local baseline

- 新增按 Gemini 网页侧栏标题查找和按 ID 绑定。重名时先选候选，保留链接与 ID 输入。
- Added Gemini Web sidebar lookup, candidate selection for ambiguous names and ID-based routing. Direct URLs and IDs remain supported.
