# 兼容性与验收 / Compatibility and acceptance

| 组件 / Component | 0.8.6 范围 / Scope |
| --- | --- |
| Windows | x64，单人账号，中文或英文。Single-user profile, bundled CPython 3.14.11. |
| Codex Desktop | 需要本地 queue 命令、线程与消息参数、state_5.sqlite 和对话记录。Requires desktop queue flags and the local thread index. |
| Antigravity App | 需要 send-message、--as-user、本地对话索引与插件宿主。支持简体中文与英文模型按钮。Simplified Chinese and English model selectors. App only. IDE untested. |
| Chrome | MV3 开发者模式，Gemini 可选。Unpacked MV3 extension. Web layout may change. |
| 其他 / Other | macOS、Linux、ARM 和多用户服务器未验证。Other platforms and shared hosts unverified. |

安装器按客户端能力检查兼容性。The installer checks client capabilities at setup.

## 更新后排障 / After an update

1. 在解压目录运行 `setup.cmd -Check` 查看路径和命令，再运行 `setup.cmd -Diagnose` 检查两个索引的表结构。只读结构，不读取正文，不发任务。若路径有歧义，按使用说明显式指定。诊断会显示本机路径，分享前脱敏。
2. 用 `Open-Aridge.cmd` 打开管理页。如果页面上锁，重新运行它。浏览器需允许会话存储才能在刷新后保持解锁。若扩展离线，检查 Chrome 登录和扩展目录，必要时重新加载。遇到网页版式变化、登录验证或模型不可用，请等待恢复，勿重复提交。
3. 新建三个不含个人资料的测试对话。先测试两端，再绑定网页并让三方各核对一次简单算式。检查原对话编号、发送次数、选定模型和汇总。再用「按这个方向继续推进」测试同组续聊，用「只在本地」验证限制。
4. 确认所有轮次已结束，退出 Antigravity 后用 `setup.cmd -Uninstall` 卸载，重新安装应保留配对。仅在合成资料环境测试 `-Uninstall -Purge`。回退前备份本机状态，关闭扩展并按旧版说明重装；旧版没有新版访问控制，不要把运行目录提交到仓库。

Run `setup.cmd -Check -Lang en` and `setup.cmd -Diagnose -Lang en`. The second command checks schema only. Redact local paths. Open the console with `Open-Aridge.cmd`. Check the extension folder, account, model and layout. Use three fresh test chats only. Verify a two-client exchange, a three-party arithmetic review, a follow-up and a local-only instruction. Compare routing IDs and counts. Wait for idle, exit Antigravity and test removal and reinstallation. Test purge only with disposable data. Back up private state and disable the extension before reverting. Older releases lack the new access controls.
