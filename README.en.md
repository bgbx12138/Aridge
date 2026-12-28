# <img src="docs/logo.svg" width="42" alt=""> Aridge · Agent Bridge

[简体中文](README.md) · English　|　Windows x64 · v0.8.7 · [MIT](LICENSE)

> Preview · Enable “Let agents choose recipients” to let agents choose the other desktop, bound web chat or both after pairing. No repeated chat titles are needed. Use only where permitted. Review [permissions and provider terms](SECURITY.md) first.

Pair an existing **Codex** chat with an **Antigravity** chat on the same PC. Invite **Gemini Web** when you want another opinion. Start and finish in your original chat, even with the dashboard closed.

> Ask the other desktop assistant to check this calculation. Then invite Gemini Web to review it and summarize where they disagree.

| Task | Route |
| --- | --- |
| Discuss or delegate | Codex ↔ Antigravity |
| Ask the web reviewer | Initiator → Gemini Web → initiator |
| Ask all three | Initiator → other desktop assistant → Gemini Web → initiator |

Find chats by title and route by ID. Desktop discussions stay between the two desktops by default. You can join in, check receipts or stop further deliveries. Stopping cannot recall a submitted message.

**0.8.7** reads model and tier changes in both the Simplified Chinese and English Antigravity interfaces. Keep the chat visible for about a second after switching. The dashboard shows the new selection for that chat without an extra message or changes to other chats. You can also choose the next tier while a reply is in progress.

## See the workflow

![Aridge](docs/dashboard-en.jpg)

<details>
<summary>▶ GIF · Where the messages go</summary>

![Demo](docs/demo-en.gif)

Recorded with synthetic chats and an isolated service. The extension is optional for desktop discussions.

</details>

### Where the messages go

```mermaid
flowchart LR
  A[Codex chat] <--> B[Local bridge by chat ID]
  B <--> C[Antigravity chat]
  B <-. optional background tab .-> D[Gemini Web review]
```

### Independent review

After linking a web chat, optionally enable **Let assistants request a web review** for that pair. The receiving desktop assistant can submit a short summary once per run and verify the response locally. Allow at least four deliveries. The web reviewer has no local project access through Aridge.

**Same-turn replies** · When Codex starts a collaboration with --send-to, the tool stays open to receive the reply in that turn. Codex presents the findings in chat and the dashboard records the full reply without a second user message. If the tool disconnects before confirming, the turn ends, or another entry point initiated the task, Aridge uses the original chat queue. Antigravity still waits for the specific target chat to become idle.

**Reply recovery** · Aridge saves replies before forwarding. Only confirmed pre-submission failures are retried. An uncertain delivery is checked against its original receipt. A missing answer tab can reopen once for readback.

**Automatic extension reload** · Upgrading from 0.7.0 or earlier requires a one-time reload at `chrome://extensions`. Future local upgrades reload the extension after sessions and chat lookups finish. Check its running version on the dashboard.

## Quick start

1. Open Codex desktop and Antigravity App under the same Windows user. Sign in with your subscriptions and select a Gemini model in Antigravity. Create a test chat in each client and finish one exchange in each.
2. Download `Aridge-0.8.7-Windows-x64.zip` from **Releases**, extract the entire folder and run `setup.cmd`. Python is included. No administrator access is needed. GitHub's source archives omit the runtime.
3. Run `Open-Aridge.cmd` to unlock the local dashboard. Select **English** at the top, then **New pair**. Alternatively ask Codex to pair this chat with the Antigravity chat named “Project review”. Use the exact title. Wait for confirmation before requesting a discussion.
4. Optional third participant. Sign in to Gemini in Chrome. Open `chrome://extensions`, enable Developer mode and choose **Load unpacked**. Select `%LOCALAPPDATA%\ThreadDuet\Chrome`. In the pair details, choose **Add web chat**, pick the title and leave that tab in the background.

**Installing with an assistant** · Give your assistant this request and replace the example title.

> Follow the Aridge setup guide for Gemini Web. Check the local service and installed extension folder first. Keep existing pairings intact. If I need to sign in or load the extension in Chrome, give me the steps and the full local folder path. Once connected, link “Review test” only to my designated desktop test pair. Ask me to choose if titles match more than once. Report the extension version, chat title and binding status without sending a message.

See “Setup and verification for an installing agent” in the [Gemini Web guide](ARIDGE.en.md).

The dashboard remembers your language in this browser. For English setup, run `setup.cmd -Lang en`. Client errors can retain the original language.

## Operation and privacy

Keep the clients running and signed in. Aridge uses the clients and the Gemini website without requiring a model API key. Account settings determine usage and charges. To stay within your subscriptions, disable paid overages and remove any custom keys. Participants receive the task text, so decide what can be shared first.

Use a trusted personal computer. The local service listens on `127.0.0.1:18746` with separate credentials for the dashboard, helper and extension. Pairings and recent messages are stored locally. Do not forward the port or publish runtime data. Client updates or site changes may interrupt delivery. This project is independent of OpenAI and Google.

[User guide and troubleshooting](ARIDGE.en.md) · [中文说明](ARIDGE.md) · [Changelog](CHANGELOG.md) · [Build and publish](docs/PUBLISHING.md)

[Compatibility](docs/COMPATIBILITY.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
