"""Action gates: risky tool calls run only inside an approved plan step of the right kind.

Checked in pre_tool_call (after the shield restores local values). Reading is never blocked.
What is covered (and what is not) is listed in docs/GATES.md.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Optional

from . import tasks as T

# browser code patterns -> action class
BROWSER_RULES = [
    (re.compile(r"ilovepdf\.com|#processTask|processTask|#pickfiles", re.I), "ilovepdf"),
    (re.compile(r"setFileInputFiles|input\[type=.?file", re.I), "upload"),
    (re.compile(r"uploadFilesToGroup|uploadAttachments|addFilesToGroup|saveStep|addChecklistItem|deleteAttachment|"
                r"wire:click[^\n]{0,80}(save|update|store|delete|destroy|remove|create|submit|upload|approve)", re.I), "platform_save"),
    (re.compile(r"\$wire\.(call|set|\$set|\$call)|Livewire\.(find|first|all)\(", re.I), "platform_save"),
    (re.compile(r"method\s*:\s*['\"](POST|PUT|PATCH|DELETE)['\"]", re.I), "http_write"),
    (re.compile(r"\.submit\(\)|requestSubmit\(", re.I), "form_submit"),
    (re.compile(r"/upload/drive|drive/v\d/files[^\n]{0,80}(PATCH|DELETE|trash)|files\.(update|delete|create)\(", re.I), "drive_write"),
]
RAW_INPUT = re.compile(r"click_at_xy|Input\.dispatchMouseEvent|Input\.dispatchKeyEvent|Input\.insertText|fill_input\(", re.I)
CLASS_KINDS = {
    "ilovepdf": {"ilovepdf"},
    "upload": {"platform_upload", "drive_upload", "ilovepdf"},
    "platform_save": {"platform_save", "platform_upload"},
    "http_write": {"platform_save", "platform_upload", "drive_upload", "ilovepdf"},
    "form_submit": {"platform_save", "platform_upload", "drive_upload", "ilovepdf"},
    "drive_write": {"drive_upload"},
    "local_write": {"write_local_copy", "edit_original"},
    "local_destructive": {"edit_original"},
}
DESTRUCTIVE_CMD = re.compile(r"(?<![\w-])(rm|del|erase|rmdir|rd|mv|move|ren|rename|unlink|shred)(?![\w-])|Remove-Item|Move-Item|Rename-Item|"
                             r"os\.remove|os\.unlink|shutil\.(move|rmtree)|\.unlink\(|\.rename\(|\.replace\(", re.I)
CLASS_AR = {
    "ilovepdf": "رفع/معالجة ملف على iLovePDF", "upload": "رفع ملف", "platform_save": "حفظ/تعديل على المنصة",
    "http_write": "إرسال تعديل إلى موقع", "form_submit": "إرسال نموذج", "drive_write": "تعديل على Drive",
    "local_write": "كتابة ملف خارج مجلد العمل", "local_destructive": "حذف/نقل/إعادة تسمية ملف خارج مجلد العمل",
}


def _work_paths() -> list[str]:
    roots = [str(T._work_root())]
    la = os.environ.get("LOCALAPPDATA")
    if la:
        roots += [os.path.join(la, "hermes", "cache"), os.path.join(la, "TH-Legal"), os.path.join(la, "Temp")]
    return [os.path.normcase(os.path.abspath(r)) for r in roots]


def _in_work(path: str) -> bool:
    try:
        p = os.path.normcase(os.path.abspath(os.path.expanduser(path)))
    except Exception:
        return False
    return any(p == r or p.startswith(r + os.sep) for r in _work_paths())


def classify(tool_name: str, args: dict) -> list[str]:
    a = args or {}
    if tool_name == "browser_exec":
        code = str(a.get("code") or "")
        hits = [cls for rx, cls in BROWSER_RULES if rx.search(code)]
        if "ilovepdf" in hits:  # iLovePDF upload/process/delete is one approved kind
            hits = ["ilovepdf"]
        if RAW_INPUT.search(code):
            hits.append("raw_input")
        return hits
    if tool_name in ("browser_click", "browser_type", "browser_fill"):
        return ["raw_input"]
    if tool_name in ("write_file", "patch"):
        p = str(a.get("path") or "")
        return [] if (not p or _in_work(p)) else ["local_write"]
    if tool_name == "terminal":
        cmd = str(a.get("command") or "")
        if DESTRUCTIVE_CMD.search(cmd) and "TH-Work" not in cmd:
            return ["local_destructive"]
    return []


def check(tool_name: str, args: dict, session_id: str) -> Optional[str]:
    """None = allowed, else an (Arabic+English) block message for the model."""
    classes = classify(tool_name, args)
    if not classes:
        return None
    s = T.session(session_id or T.last_session_id())
    t = T._active(s)
    if classes == ["raw_input"]:
        if t and t["mode"] == "read_only":
            return ("BLOCKED by TH gate: raw mouse/keyboard input is disabled in read-only tasks. Read pages with "
                    "th_tools (platform_text / drive_list) or js() reads, never clicks/typing. "
                    "| محجوب: لا نقر ولا كتابة في مهام القراءة فقط.")
        classes = []
    classes = [c for c in classes if c != "raw_input"]
    if not classes:
        return None
    what = "، ".join(CLASS_AR.get(c, c) for c in classes)
    if not t:
        return (f"BLOCKED by TH gate: this would change something ({', '.join(classes)}) but there is no active task. "
                f"Create the task card first (th_task create) and get the user's /approve. | محجوب: {what} يتطلب مهمة معتمدة.")
    if t["mode"] == "read_only":
        return (f"BLOCKED by TH gate: task {t['id']} is READ-ONLY; this would change something ({', '.join(classes)}). "
                f"Record it in the report under «الإجراءات المطلوبة» instead. | محجوب: المهمة للقراءة فقط ({what}).")
    if not t.get("card_approved") or not t["plan"].get("approved"):
        return ("BLOCKED by TH gate: the card and plan must be approved by the user (/approve) before any change. "
                f"| محجوب: {what} قبل اعتماد البطاقة والخطة.")
    st = next((x for x in t["plan"]["steps"] if x["id"] == t.get("current_step")), None)
    if not st:
        return ("BLOCKED by TH gate: no plan step is in progress. Call th_task start_step with the approved step that "
                f"covers this action. | محجوب: لا توجد خطوة معتمدة جارية لـ {what}.")
    for c in classes:
        if st["kind"] not in CLASS_KINDS.get(c, set()):
            return (f"BLOCKED by TH gate: current step {st['id']} is '{st['kind']}', which does not allow '{c}'. "
                    f"If this action is really needed, propose a new plan (set_plan) and ask the user to /approve. "
                    f"| محجوب: الخطوة {st['id']} لا تشمل {CLASS_AR.get(c, c)}.")
    return None


def on_pre_tool_call(tool_name: str = "", args: Any = None, session_id: str = "", **_: Any):
    if tool_name == "th_task":
        return None
    try:
        msg = check(tool_name, args if isinstance(args, dict) else {}, session_id)
    except Exception as exc:  # fail closed only for clearly risky calls
        msg = f"BLOCKED by TH gate: gate error ({type(exc).__name__}); not executing a possibly-changing action."
        if not classify(tool_name, args if isinstance(args, dict) else {}):
            return None
    if msg:
        return {"action": "block", "message": msg}
    return None
