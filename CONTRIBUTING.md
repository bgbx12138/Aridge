# 参与贡献 / Contributing

请先用虚构配对描述问题。提交小范围修改，并添加能在旧版本复现问题的测试。不要上传运行目录、真实对话、凭据、用户名、对话 ID 或本机路径。安全问题按 [安全说明](SECURITY.md) 私下报告。

Use small changes and synthetic chats. Include a regression test that fails before the fix. Never commit live profiles or recordings. Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

```powershell
python -B -X utf8 -m unittest discover -s tests -v
node --check chrome/worker.js
node --check web/app.js
node tests/test_i18n.js
node tests/test_worker.js
```

Windows x64 是当前支持环境。构建见 [发布说明](docs/PUBLISHING.md)。新增文件时更新打包白名单。涉及界面或行为时同步两种语言、权限说明和升级路径。不要更改扩展公开标识。提交前确保没有使用真实配对执行测试。

Windows x64 is the current target. See the [build guide](docs/PUBLISHING.md). Update the packaging allowlist, both languages, permission notes and migration guidance. Keep the extension identity stable. Run all tests against isolated profiles.
