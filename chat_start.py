"""Observe only newly appended, explicit turns in pairs that opt into chat launch."""
import hashlib
import json
import re
import time
from datetime import datetime
from adapters import Gate, LABEL, OTHER, need, full_content

CALL = re.compile(r"^@(?:双向桥|threadduet|aridge)(?:\s+|[：:，,]\s*)(.+)$", re.I | re.S)
PEER = {
    "codex": r"(?:gemini|antigravity)",
    "gemini": r"codex",
}
REQUEST = (r"^(?:那|现在|接下来|然后|麻烦|我想让|我允许)?\s*(?:请|让)?\s*"
           r"(?:你(?:现在)?(?:可以|去|先|再|也可以|直接|有必要的话)?|帮我|可以)?\s*(?:去|直接|先|再|试着)?\s*"
           r"(?:(?:跟|和|与|找|去找|联系)\s*{peer}\s*(?:一起|再|也|先|来|去|直接|互相|深入|详细|好好|交流后)*"
           r"(?:聊|商量|讨论|沟通|交流|对接|确认|核对|复核|协作|合作|研究|探讨|核实|对照|分析)"
           r"|(?:问问|问一下|问下|询问|请教|咨询|告诉|让|委托|请)\s*{peer}(?![A-Za-z]))")
# In 识别、区别 etc. 别 is part of the word, not an instruction to stop.
# Keep ambiguous cases such as “这部分别发给他” blocked.
NEGATIVE_BIE = r"(?<![识辨鉴判区差类级性])别"
DENIAL = re.compile(r"不要|" + NEGATIVE_BIE + r"|暂不|不用|无需|不必|不想|不许|不能|不可|禁止|取消|并不|没让|没有让|不需要|不跟|不和|不发|不联系|不讨论|不允许|暂缓|先等等|停止|拒绝|不可以|先不|不要发")
EXAMPLE = re.compile(r'示例|例如|比如|用法|举例|假如|如果|能不能|可不可以|能否|会不会|可以吗|可以么|怎么用|是什么意思|这句话|这条指令|是否|[?？]|吗[。！\s]*$|[“”「」『』"‘’\x60]|(?:过|之前|上次|刚才|昨天|已经|还没|之后|以后|完)的|聊过|讨论过|的意思|的结果|的内容|聊了吗')


# Legacy compatibility mode only. Agent-selected delivery bypasses these checks.
VETO = re.compile(
    r"^(?:先等等|先等一下|等一下|停一下|算了|不用了|取消|停止|别发|暂缓|示例|例如|比如|举例)"
    r"|^(?:不要|不行|不用|不发|别|先不|暂不|不可以|先别|不需要)[吧了。！!\s]*$"
    r"|(?:不要|" + NEGATIVE_BIE + r"|不用|无需|不必|暂不|不想|不许|不能|不可|禁止|不需要|不允许|先不|不再|不用再)"
    r"[^，。！？,\n]{0,16}(?:发|转|联络|联系|找|询问|问他|问她|问对|跟|和|讨论|沟通|交流|协作|聊|委托)"
    r"|(?:发过去|发出去了|发给.{0,12}了|收到|送达|投递|回复了|回信了)(?:了)?(?:吗|么|没|没有)"
    r"|怎么用双向桥|怎么配对|是否送达|有没有收到|发送状态|投递状态"
    r"|^(?:你|我们)(?:和|与|跟).{1,24}(?:讨论|交流|聊|联系)过的.{0,32}(?:有什么问题|是什么|怎么样)[?？]?$"
    r"|\b(?:do not|don't|never)\s+(?:send|forward|contact|relay|ask)\b", re.I
)
LEGACY_HINT = re.compile(
    r"讨论|交流|对接|沟通|协作|商量|聊聊|聊一下|请教|探讨|委托|征求|问问|转达|转交|发给|转给|对面|对方|另一边"
    r"|gemini|antigravity|codex", re.I)
RESEND = re.compile(r"重发|(?:重新|再)(?:给.{1,8}?)?(?:发|转发|发送|投递|送出)|发一遍|发过去|转过去")


def is_stop(text):
    if text.startswith(("    ", "\t")):
        return False
    command = CALL.fullmatch(text.strip())
    return bool(command and command[1].strip().rstrip("。!！").lower() in ("停止", "结束", "stop"))


WEB = re.compile(r"gemini\s*(?:app|web\b|网页)|网页(?:版|端)?\s*gemini|网页版|网页端|\bweb (?:chat|reviewer)\b", re.I)
TEAM = re.compile(r"三方|三端|三个人一起|\ball three\b|\bthree-way\b", re.I)
LOCAL = re.compile(r"(?:仅|只)(?:限|供|在)?(?:本机|本地)|不外发|不要外传|\blocal(?:ly)? only\b|\bonly (?:on this (?:device|computer)|locally)\b", re.I)
NO_WEB = re.compile(r"(?:不要|不许|别|禁止|无需|不能|不用|不让|不发|不去|不问|不希望|不需要|排除|不包括).{0,12}(?:网页|gemini\s*(?:app|web))|(?:仅|只)(?:限|用|要)?(?:两个)?(?:桌面|双向|两端|双方)|(?:仅|只)(?:限|问|让|和|跟|发给|找|交给)\s*(?:Antigravity|Codex)|\b(?:desktop only|no web|without (?:gemini )?web|do not (?:ask|contact|invite) (?:gemini )?web)\b", re.I)
WEB_ONLY = re.compile(r"(?:仅|只|单独)(?!是).{0,10}(?:网页|gemini\s*(?:web|app))|(?:web|web reviewer) only|only (?:ask |invite )?(?:gemini )?web", re.I)

def scope(text):
    if LOCAL.search(text):
        return "local"
    if NO_WEB.search(text):
        return "desktop"
    if (WEB.search(text) and re.search(r"必要时|如有需要|酌情|自行决定|按需|if (?:needed|necessary)|at your discretion", text, re.I)
            and not WEB_ONLY.search(text)):
        return "optional"
    if WEB_ONLY.search(text):
        return "web"
    if TEAM.search(text) or (WEB.search(text) and re.search(
            r"(?:请|让|找|问|给|交给|和|跟)\s*(?:对方|Antigravity|Codex).{0,40}(?:再|也|然后|同时|并)(?:请|让|问|给|交给)?\s*(?:网页|Gemini\s*(?:App|Web|网页))",text,re.I)
            and not DENIAL.search(text)):
        return "team"
    if WEB.search(text):
        return "web"
    return "default"


def allows_continuation(text):
    # The originating assistant interprets context. No phrase is required. A
    # narrower audience, a question about routing or an example must not expand.
    return not (VETO.search(text) or re.search(
        r"仅限|不要再|不必再|不要外|自己做|自己处理|不继续|别继续|独立完成|换个话题|新话题|另一个项目|仅你|只有你|只要你|你自己|单独|只给|只发|不分享|不共享|本地处理|仅限本地|举例|示例|是什么意思|怎么用|有没有发|发了没|发出去没|发成功|[?？]\s*$|\b(?:alone|private|offline|instead|don't|stop|cancel|only|new topic)\b",
        text.strip(), re.I))


def intent(host, text):
    if text.startswith(("    ", "\t")) or LOCAL.search(text):
        return None
    text = text.strip()
    # Bridge prompts, pasted examples and contextual system instructions are not commands.
    if not text or text.startswith(("【双向桥", "<", "#", ">", "——", "\x60")):
        return None
    if text.startswith(("“", "「", "『", '"', "'")) and re.search(r'[”」』"\x27](?:是什么意思|怎么用)?[。?？!！]*$', text):
        return None
    # Pair management belongs to the local skill. Never forward it as a task.
    if (re.match(r"^(?:@(?:双向桥|threadduet|aridge)[：:，,\s]+)?(?:请|帮我|请帮我)?(?:用双向桥)?(?:配对|绑定|解绑|换绑|建立连接|对方的?对话是|对面的?对话是)", text, re.I)
            or re.search(r"(?:对话|聊天窗口|会话).{0,20}(?:配对|绑定|建立连接)", text)):
        return None
    if re.match(r"^(?:please\s+)?(?:pair|link|unlink|unpair|bind|unbind)\s+(?:this\b|the\b|my\b|gemini\b|codex\b|antigravity\b)", text, re.I):
        return None
    command = CALL.fullmatch(text)
    if command:
        task = command[1].strip()
        if is_stop(text):
            return "stop"
        if not task or VETO.search(task) or re.match(r"停止|结束|不要|不发|别|禁止|取消|暂不|怎么用|如何使用|用法|示例", task):
            return None
        return "start"
    if VETO.search(text) or "[[DUET" in text:
        return None
    if re.search(r"gemini\s*(?:app|web\b|网页)|网页(?:版|端)\s*gemini|三方|\ball three\b|\bthree-way\b", text, re.I):
        # Never let the older two-party drafting fallback reroute a web invitation.
        if scope(text) not in ("desktop", "optional"):
            return "external"
    peer = r"(?:" + PEER[host] + r"|另一个(?:模型|客户端|助手|智能体)?|另外一个(?:模型|客户端|助手|智能体)?|另一边|对方|对面)"
    # Only use the conservative older patterns for the optional local drafting
    # prompt. Free-form requests never cause an extra model turn by themselves.
    if len(text) <= 1500 and not DENIAL.search(text) and not EXAMPLE.search(text):
        if re.match(REQUEST.format(peer=peer), text, re.I):
            return "start"
    # A retry still requires a fresh model response. Never retrieve or replay an old draft.
    if RESEND.search(text) and not re.search(r"能否|能不能|会不会|是否|怎么|如果|示例|[?？吗]|了没|没发|没让", text):
        return "legacy"
    return "legacy" if LEGACY_HINT.search(text) and not EXAMPLE.search(text) else "context"


def draft_signal(host, mode, content):
    marker, _, body = content.strip().partition("\n")
    marker, body = marker.strip(), body.strip()
    # Outside a running exchange, never deliver a numbered reply as-is.
    if marker.startswith("[[SEND "):
        if mode in ("legacy", "start") and re.fullmatch(r"\[\[SEND [0-9a-f]{12}\]\]", marker) and body:
            return "redraft", ""
        return "blocked", "回复编号已失效，请在原对话重新发起。"
    if marker.startswith("[[DONE "):
        return None
    if not marker.startswith("[[DUET"):
        return ("start", "") if mode == "start" else None
    if mode is None:
        return "blocked", "未确认本轮允许联系对方。"
    if marker.casefold() in ("[[duet app]]", "[[duet team]]"):
        if not body or "\0" in body:
            return "blocked", "正文为空或格式异常。"
        return ("web" if marker.casefold() == "[[duet app]]" else "team"), body
    if mode == "external":
        return "blocked", "请由发起端明确选择 Gemini App 或三方协作，未改送另一桌面端。"
    expected = f"[[DUET {LABEL[OTHER[host]]}]]"
    if marker == "[[DUET]]":
        if mode == "context":
            return "blocked", "旧版草稿没有指明接收方，请让助手按新版技能重新起草。"
    elif marker.casefold() != expected.casefold():
        return "blocked", "草稿接收方或格式与配对不符。"
    if not body or "\0" in body:
        return "blocked", "正文为空或格式异常。"
    return "start", body


def event(host, row):
    if host == "codex":
        p = row.get("payload", {})
        if row.get("type") == "response_item" and p.get("role") == "user":
            parts = [x["text"] for x in p["content"] if x.get("type") == "input_text"]
            if parts:
                text = parts[-1].replace("\r\n", "\n")
                if text.lstrip("\n").startswith("# Files pasted by the user:\n"):
                    # Only the request section may authorize a send.
                    fields = text.split("\n## My request:\n")
                    text = fields[1] if len(fields) == 2 else ""
                return "user", text
        if row.get("type") == "event_msg" and p.get("type") == "task_complete":
            return "reply", p.get("last_agent_message") or ""
        if row.get("type") == "event_msg" and p.get("type") == "turn_aborted":
            return "cancel", ""
    elif row.get("type") == "USER_INPUT" and row.get("source") == "USER_EXPLICIT":
        text = row["content"].replace("\r\n", "\n").removeprefix("<USER_REQUEST>\n")
        return "user", text.partition("\n</USER_REQUEST>")[0]
    elif row.get("type") == "PLANNER_RESPONSE" and row.get("source") == "MODEL" and row.get("status") == "DONE":
        if not str(row.get("model", "")).lower().startswith("gemini"):
            return "cancel", ""
        return "reply", row.get("content", "")
    return None, ""


def confirmed_draft(path, turn, digest):
    """Explicit recovery only. Never take message content from the caller."""
    active = False
    mode = draft = None
    with path.open("rb") as stream:
        for line in stream:
            need(line.endswith(b"\n"), "会话正在更新，请稍后核对")
            if b'task_started' not in line and not active:
                continue
            row = json.loads(line)
            payload = row.get("payload", {})
            if row.get("type") == "event_msg" and payload.get("type") == "task_started":
                active = payload.get("turn_id") == turn
                mode = draft = None
                continue
            if not active:
                continue
            kind, text = event("codex", row)
            if kind == "user":
                mode, draft = intent("codex", text), None
            elif kind == "cancel":
                active, draft = False, None
            elif kind == "reply":
                need(payload.get("turn_id") == turn and not payload.get("error")
                     and hashlib.sha256(text.encode()).hexdigest() == digest, "原稿已变化或执行失败")
                need(mode and mode != "stop" and text.startswith("[[DUET Gemini]]\n"),
                     "未找到明确发给 Gemini 的原稿")
                signal = draft_signal("codex", mode, text)
                need(signal and signal[0] == "start" and signal[1], "原稿格式不正确")
                draft = signal[1]
    need(draft, "该轮已被新消息取代或没有完整原稿")
    return draft


class Tail:
    def __init__(self, path, host):
        self.path, self.host = path, host
        self.offset = path.stat().st_size
        self.watermark = time.time()
        self.skip_through = None
        self.next_check = 0
        self.retry_until = None
        self.requested = False
        self.audience = "default"
        self.revoke = False
        self.inherited = None
        self.turn_id = None
        self.mode = None
        self.cancelled = False
        self.invalidate_ticket = False
        self.answer = None

    def follow(self, path):
        if path == self.path:
            return
        # A new rollout may already contain the first turn, or a copied history.
        self.path, self.offset = path, 0
        self.skip_through = self.watermark
        # The same verified thread can roll over between prompt and reply.

    def poll(self, enabled, idle, on_usage=None, previous=None, *, directed=False):
        size = self.path.stat().st_size
        if size < self.offset:
            raise Gate("本地会话记录已轮换，请重新打开对话发起开关")
        if not enabled:
            self.requested, self.answer = False, None
        stop = False
        busy_request = False
        restrict_review = False
        if size != self.offset:
            with self.path.open("rb") as f:
                f.seek(self.offset)
                for _ in range(500):
                    line = f.readline(32 * 1024 * 1024)
                    if not line or not line.endswith(b"\n"):
                        need(len(line) < 32 * 1024 * 1024, "会话记录过大，请检查原对话")
                        break
                    self.offset = f.tell()
                    if stop:
                        continue
                    row = json.loads(line)
                    if self.host == "codex":
                        stamp = row.get("timestamp")
                        if not stamp and self.skip_through is not None:
                            continue
                        if stamp:
                            ts = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
                            if self.skip_through is not None and ts <= self.skip_through:
                                continue
                            self.watermark = max(self.watermark, ts)
                    if self.host == "codex" and on_usage:
                        on_usage(row)
                    kind, content = event(self.host, row)
                    if not enabled:
                        # During a relay, leave all conversation to the local model.
                        # Only the dedicated stop control is for the bridge itself.
                        stop = kind == "user" and is_stop(content)
                        if not directed and kind == "user" and not content.strip().startswith("【双向桥"):
                            restrict_review |= scope(content) in ("desktop", "local")
                        if kind == "reply" and content.strip().casefold().startswith("[[duet "):
                            busy_request = True
                        continue
                    # A research turn can take hours. Bind the draft to the
                    # live task instead of discarding its request after 30 min.
                    if self.host == "codex" and row.get("type") == "event_msg":
                        payload = row["payload"]
                        if payload.get("type") == "task_started":
                            self.turn_id = payload.get("turn_id")
                            self.cancelled = False
                            self.requested, self.answer = False, None
                            continue
                        if kind == "reply" and self.turn_id and payload.get("turn_id") != self.turn_id:
                            continue
                    if directed:
                        # Only lifecycle events and explicit controls affect routing.
                        if kind == "cancel":
                            self.requested, self.answer = False, None
                            self.cancelled = self.invalidate_ticket = True
                        elif kind == "user":
                            stop = is_stop(content)
                            self.cancelled = stop
                            self.invalidate_ticket |= stop
                            self.requested = not stop and not content.lstrip().startswith("【双向桥")
                            self.answer = None
                        elif kind == "reply" and self.requested:
                            if self.host == "gemini" and content.lstrip().startswith("[[DUET"):
                                content = full_content(self.path, row)
                            if self.host != "codex" or not payload.get("error"):
                                self.answer = draft_signal(self.host, "context", content)
                            if self.host == "codex":
                                self.requested = False
                        continue
                    if kind in ("user", "cancel"):
                        what = intent(self.host, content) if kind == "user" else None
                        audience = scope(content) if kind == "user" else "default"
                        # A live Codex turn may contain several steering messages.
                        # Keep an explicit destination through unrelated notes, never
                        # through another task, a cancellation or a change of scope.
                        if (self.host == "codex" and self.turn_id and self.requested
                                and self.audience in ("team", "web", "desktop", "local")
                                and audience == "default" and what in ("context", "legacy")
                                and not re.search(PEER[self.host] + r"|对方|对面|另一边", content, re.I)
                                and allows_continuation(content.rstrip(" \r\n?？"))):
                            continue
                        self.requested = kind == "user" and what != "stop"
                        self.audience = audience
                        # Only a new, explicitly addressed model draft can continue the last
                        # confirmed audience. A follow-up cannot add a new recipient.
                        if self.audience in ("desktop", "local") or what == "stop":
                            self.revoke = True
                        self.inherited = (previous if previous and not self.revoke and self.audience == "default"
                                          and what in ("context", "legacy") and allows_continuation(content)
                                          else None)
                        self.mode = what
                        self.answer = None
                        stop = what == "stop"
                    elif self.requested and kind == "reply":
                        if self.host == "gemini" and content.lstrip().startswith("[[DUET"):
                            content = full_content(self.path, row)
                        if content.strip():
                            self.answer = draft_signal(self.host, self.mode, content)
                            if self.answer and self.answer[0] != "blocked":
                                route = self.answer[0]
                                inherited = (self.inherited == route == previous and not self.revoke)
                                if ((route in ("web", "team") and route != self.audience and not inherited)
                                        or (self.audience in ("web", "team") and route != self.audience)):
                                    self.answer = ("blocked", "收件范围与用户要求不一致，未发送")
                                elif self.audience == "desktop" and route == "start":
                                    self.answer = ("desktop", self.answer[1])
                        if self.host == "codex":  # task_complete ends this turn.
                            self.requested = False
                            if payload.get("error"):
                                self.answer = None
        if stop:
            return "stop", ""
        if restrict_review:
            return "restrict", ""
        if busy_request:
            return "busy", ""
        if self.answer is None or self.offset < size or not idle():
            return None
        signal = self.answer
        self.requested, self.answer = False, None
        return signal
