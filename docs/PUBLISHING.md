# Aridge · 构建与发布 / Build and publish

## 首次发布 / First publication

0.8.6 为 Windows 预览版。发布前启用私密漏洞报告，在干净电脑完成三端试用并核对服务条款。不要把预览标为稳定版。自动检查仅上传构建附件，不创建发布。仓库首页的 GIF 与 JPEG 均为合成对话，禁止替换为个人资料。
Mark 0.8.6 as a pre-release. Enable private vulnerability reporting, check provider terms and validate with fresh test chats on a clean PC. CI uploads build artifacts only. Use synthetic demo media only.

只在独立源码仓库执行操作。GitHub 端新建空仓库 Aridge，不初始化 README、许可证或 .gitignore。将下方 OWNER 换成实际所有者，先核对远程地址与权限。以下命令会公开或上传代码，仅在确认发布时执行。

Use the dedicated source repository. Create an empty Aridge repository on GitHub without generated files. Replace OWNER below. Verify the destination and visibility before pushing. See [GitHub's local repository guide](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github).

```powershell
git status --short
git log -1 --oneline
git tag --points-at HEAD
git remote -v
git remote add origin https://github.com/OWNER/Aridge.git
git remote -v
git push -u origin main
git push origin v0.8.6
```

已有 origin 时跳过添加步骤。只推当前发布标签，勿覆盖远程历史。Do not add origin twice or overwrite existing remote history.

## 从干净副本构建 / Clean build

在 Windows x64 使用 Python 3.9+ 和较新的 Node.js。先核对版本号、两份 README、两份使用说明、技能和更新记录。Chrome 扩展单独编号。改动扩展文件时必须递增 chrome/manifest.json 中的版本号，且保留原公开标识。准备运行时会下载固定版本的 CPython 嵌入包并校验 SHA-256，已有通过校验的 runtime 时可以跳过。运行时只使用标准库。

Use Windows x64 with Python 3.9+ and a current Node.js. Keep plugin.json, bridge.py, wake.py, both READMEs, both guides, the skill and CHANGELOG in sync. Bump chrome/manifest.json for every extension change and keep the public key stable. The first step downloads the pinned CPython embeddable distribution and checks its SHA-256. Skip it if the verified runtime is already present.

```powershell
python -B tools/prepare_runtime.py
python -B -X utf8 -m unittest discover -s tests
node --check web/app.js
node --check chrome/worker.js
node tests/test_i18n.js
node tests/test_worker.js
python -B tools/package.py
python -B tools/verify_release.py
Get-FileHash .\dist\*.zip -Algorithm SHA256
git status --short
```

## 发布检查 / Release checklist

- 核对两份 ZIP 内容和 SHA256SUMS.txt。完整解压 Windows 包，在桌面客户端已安装的电脑运行 `.\setup.cmd -Check`。实机收发测试仅使用专门的测试对话。Compare both hashes, inspect both archive lists and run the extracted Windows launcher's dependency check. Use dedicated test chats for any live checks.
- 仓库仅包含白名单源码、测试和文档。禁止加入真实对话、账号信息、日志、本机配置、个人路径、真实截图、凭据或数据库。Chrome 清单里的 key 为扩展公开标识。Keep local data and runtime files out of Git. The manifest key identifies the extension and is public.
- 新版本先创建提交与版本标签，再推送。已有 v0.8.6 本地标签时不重复创建。Create a commit and tag for each new release. Never silently move a published tag.
- 在 [GitHub Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository) 选择对应标签，先存草稿，复制 CHANGELOG 的中英文说明，附上以下五个文件，核对无误再发布。Draft a release for the existing tag, include the bilingual changelog entry and attach all five assets. Verify before publishing.

| 文件 / Asset | 用途 / Purpose |
| --- | --- |
| `Aridge-0.8.6-Windows-x64.zip` | 普通用户，含 Python 及其许可 / Ready to install with Python and its license |
| `Aridge-0.8.6-Source.zip` | 白名单源码和测试 / Allowlisted sources and tests |
| `Aridge-0.8.6-Guide-zh-CN.md` | 中文说明，复制自 ARIDGE.md / Chinese guide |
| `Aridge-0.8.6-Guide-en.md` | 英文说明，复制自 ARIDGE.en.md / English guide |
| `SHA256SUMS.txt` | 两份 ZIP 的校验值 / Checksums for both ZIP files |

GitHub 自动生成的源码压缩包不含 Python。发布说明应把普通用户引向 Windows-x64.zip。Direct Windows users to the bundled asset, since GitHub-generated source archives omit Python.
