"""Task boundaries for the TH review agent.

State lives on disk, not in the model's memory:
  %LOCALAPPDATA%\\TH-Legal\\state\\sessions\\<session_id>.json   which tasks belong to a chat session
  ~/TH-Work/<date>_<Mn>_<slug>/task.json                         the task card, plan, progress

Rules enforced here (not by the model):
  * at most N tasks per session (policy.json: max_tasks_per_session), one active at a time
  * the card and the plan are approved ONLY by the user, with /agree (the model cannot run commands)
  * every turn the active card is injected into the request (pre_llm_call), so compression can't erase it
  * every reply gets a task header; a handoff notice is appended once context > handoff ratio
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional

from . import policy

_LOCK = threading.RLock()

STEP_KINDS = {
    "read": "قراءة/فحص", "download": "تنزيل نسخة عمل", "extract": "استخراج نص محلي", "check": "تدقيق ومطابقة",
    "write_report": "كتابة التقرير في مجلد المهمة", "write_local_copy": "إنشاء نسخة معدّلة محليًا (لا تمس الأصل)",
    "edit_original": "تعديل/نقل/حذف ملف أصلي على الجهاز", "platform_save": "حفظ/تعديل على المنصة",
    "platform_upload": "رفع ملف إلى المنصة", "drive_upload": "رفع ملف إلى Drive", "ilovepdf": "رفع ملف إلى iLovePDF ومعالجته",
}
WRITE_KINDS = {"write_local_copy", "edit_original", "platform_save", "platform_upload", "drive_upload", "ilovepdf"}
VAGUE = ["تنظيم", "نظم", "ترتيب", "رتب", "تجهيز", "جهز", "معالجة", "عالج", "تعديل", "عدل", "تحسين", "حسن",
         "إصلاح", "اصلاح", "اصلح", "تنسيق", "نسق", "ضبط", "اضبط", "مراجعة عامة", "تحديث", "حدث"]
MODE_AR = {"read_only": "قراءة فقط", "edit": "تعديل مسموح"}
TASK_TYPES = {"routine": "روتينية", "complex": "مركّبة (تتضمن رأيًا قانونيًا)"}
TYPE_GUIDE = (
    "routine = proofreading, document/range checks, platform reading, sorting/listing, missing-documents checks; "
    "complex = identity/ownership determinations, power-of-attorney/standing validity, penalty/compensation, "
    "or ANY accept/reject legal opinion")


# ----------------------------------------------------------------------------- paths / io
def _state_dir() -> Path:
    base = os.environ.get("TH_STATE_DIR") or os.path.join(os.environ.get("LOCALAPPDATA") or str(Path.home()), "TH-Legal", "state")
    p = Path(base) / "sessions"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _work_root() -> Path:
    p = Path(os.environ.get("TH_WORK_DIR") or (Path.home() / "TH-Work"))
    p.mkdir(parents=True, exist_ok=True)
    return p


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _safe_sid(sid: str) -> str:
    return re.sub(r"[^\w.-]", "_", sid or "nosession")[:120]


def _parent_session(sid: str) -> str:
    """Hermes rotates the session id on compression; follow parent_session_id in its state.db."""
    try:
        from hermes_constants import get_hermes_home
        homes = {Path(get_hermes_home())}
    except Exception:
        homes = set()
    la = os.environ.get("LOCALAPPDATA")
    if la:
        homes |= {Path(la) / "hermes", *Path(la, "hermes", "profiles").glob("*")}
    for h in homes:
        db = h / "state.db"
        if not db.exists():
            continue
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2)
            row = con.execute("select parent_session_id from sessions where id=?", (sid,)).fetchone()
            con.close()
            if row and row[0]:
                return str(row[0])
        except Exception:
            continue
    return ""


def session(sid: str, *, create: bool = True) -> dict:
    with _LOCK:
        p = _state_dir() / f"{_safe_sid(sid)}.json"
        s = _read(p, None)
        if s is None:
            s = {"session_id": sid, "created": time.strftime("%Y-%m-%d %H:%M"), "tasks": [], "active": None,
                 "ctx": {}, "handoff": None}
            parent = _parent_session(sid) if sid else ""
            if parent:
                ps = _read(_state_dir() / f"{_safe_sid(parent)}.json", None)
                if ps:
                    s.update(tasks=ps.get("tasks", []), active=ps.get("active"), handoff=ps.get("handoff"),
                             parent=parent)
            if create:
                _write(p, s)
        return s


def save_session(s: dict) -> None:
    with _LOCK:
        _write(_state_dir() / f"{_safe_sid(s['session_id'])}.json", s)
        _write(_state_dir().parent / "last_session.json", {"session_id": s["session_id"], "t": time.time()})


def last_session_id() -> str:
    return (_read(_state_dir().parent / "last_session.json", {}) or {}).get("session_id", "")


def load_task(task_dir: str) -> Optional[dict]:
    if not task_dir:
        return None
    return _read(Path(task_dir) / "task.json", None)


def save_task(t: dict) -> None:
    _write(Path(t["dir"]) / "task.json", t)
    (Path(t["dir"]) / "card.md").write_text(card_text(t), encoding="utf-8")


# ----------------------------------------------------------------------------- rendering
def card_text(t: dict) -> str:
    rules = "\n".join(f"  - {r['id']}: {r['text']}" for r in t.get("rules", [])) or "  - (لا توجد)"
    locs = "\n".join(f"  - {x}" for x in t.get("locations", [])) or "  - (غير محدد)"
    steps = "\n".join(
        f"  - {s['id']} [{STEP_KINDS.get(s['kind'], s['kind'])}] {s['text']} — {'✅ تم' if s.get('done') else ('▶ جارٍ' if t.get('current_step') == s['id'] else '…')}"
        for s in t.get("plan", {}).get("steps", [])) or "  - (لا خطة بعد)"
    vague = t.get("vague_terms") or []
    return (
        f"# بطاقة المهمة {t['id']} — {t['title']}\n"
        f"- الحالة: {t['status']} · البطاقة: {'معتمدة ✅' if t.get('card_approved') else 'بانتظار موافقة المستخدم (/agree)'}"
        f" · الخطة: {'معتمدة ✅' if t.get('plan', {}).get('approved') else 'غير معتمدة'}\n"
        f"- الوضع: {MODE_AR.get(t['mode'], t['mode'])} · نوع المهمة: {TASK_TYPES.get(t.get('task_type') or 'complex')}\n"
        f"- المُخرَج المطلوب (واحد فقط): {t['deliverable']}\n"
        + (f"- توضيح المصطلحات العامة ({'، '.join(vague)}): {t.get('clarification') or '⚠️ مطلوب قبل الاعتماد'}\n" if vague else "")
        + f"- مكان الملفات:\n{locs}\n- النطاق: {t.get('range') or '(غير محدد)'}\n"
        f"- المصادر: {'، '.join(t.get('sources', [])) or '(غير محدد)'}\n- القواعد:\n{rules}\n- الخطة:\n{steps}\n"
        f"- مجلد المهمة: {t['dir']}\n"
    )


def header(t: Optional[dict]) -> str:
    if not t:
        return "[لا توجد مهمة نشطة]"
    step = t.get("current_step") or "-"
    steps = t.get("plan", {}).get("steps", [])
    done = sum(1 for s in steps if s.get("done"))
    return f"[{t['id']} · {t['title'][:40]} · {MODE_AR.get(t['mode'], t['mode'])} · الخطوة {step} · {done}/{len(steps) or '-'}]"


# ----------------------------------------------------------------------------- operations
def _slug(s: str) -> str:
    s = re.sub(r"[^\w\u0600-\u06FF]+", "-", s).strip("-")
    return s[:40] or "task"


def _err(msg: str, **extra) -> str:
    return json.dumps({"ok": False, "error": msg, **extra}, ensure_ascii=False)


def _ok(**data) -> str:
    return json.dumps({"ok": True, **data}, ensure_ascii=False)


def _active(s: dict) -> Optional[dict]:
    return load_task(s.get("active")) if s.get("active") else None


def _max_tasks() -> int:
    return int(policy.load().get("max_tasks_per_session", 2))


def _new_session_hint(s: dict) -> str:
    return ("وصلت الجلسة إلى الحد الأقصى للمهام. اطلب من المستخدم فتح محادثة جديدة (زر «محادثة جديدة») "
            "وكتابة المهمة الجديدة هناك. لا تبدأ أي عمل على المهمة الجديدة في هذه الجلسة.")


def op_create(sid: str, a: dict) -> str:
    s = session(sid)
    if len(s["tasks"]) >= _max_tasks():
        return _err(f"max {_max_tasks()} tasks per session reached", user_message_ar=_new_session_hint(s))
    if s.get("handoff"):
        return _err("session is in handoff state (context too full) — no new tasks here",
                    user_message_ar="الجلسة ممتلئة؛ يجب فتح محادثة جديدة.")
    missing = [k for k in ("title", "deliverable", "mode") if not a.get(k)]
    locs = a.get("locations") or []
    if not locs:
        missing.append("locations")
    if missing:
        return _err("missing fields: " + ", ".join(missing),
                    hint="ask the user for these before creating the card")
    if a["mode"] not in MODE_AR:
        return _err("mode must be read_only or edit")
    task_type = a.get("task_type") if a.get("task_type") in TASK_TYPES else "complex"
    bad_locs = [x for x in locs if not re.match(r"^(platform|drive|local)\s*:", str(x).strip(), re.I)]
    if bad_locs:
        return _err("each location must start with platform: / drive: / local: and name the exact place", bad=bad_locs)
    prev = _active(s)
    if prev and prev["status"] != "closed":
        prev["status"] = "paused"
        prev["current_step"] = None
        save_task(prev)
    n = len(s["tasks"]) + 1
    tid = f"M{n}"
    tdir = _work_root() / f"{time.strftime('%Y-%m-%d')}_{tid}_{_slug(a['title'])}"
    for sub in ("in", "out", "evidence"):
        (tdir / sub).mkdir(parents=True, exist_ok=True)
    text = f"{a['title']} {a['deliverable']}"
    vague = [w for w in VAGUE if re.search(rf"(?<![\u0600-\u06FF]){w}(?![\u0600-\u06FF])", text)]
    t = {
        "id": tid, "dir": str(tdir), "session_id": sid, "title": a["title"].strip(), "deliverable": a["deliverable"].strip(),
        "locations": [str(x).strip() for x in locs], "range": (a.get("range") or "").strip(),
        "sources": [str(x).strip() for x in (a.get("sources") or [])], "mode": a["mode"], "task_type": task_type,
        "rules": [{"id": f"{tid}-R{i + 1}", "text": str(r).strip()} for i, r in enumerate(a.get("rules") or []) if str(r).strip()],
        "vague_terms": vague, "clarification": (a.get("clarification") or "").strip(),
        "status": "draft", "card_approved": False, "plan": {"steps": [], "approved": False}, "current_step": None,
        "created": time.strftime("%Y-%m-%d %H:%M"), "log": [],
    }
    save_task(t)
    s["tasks"].append(str(tdir))
    s["active"] = str(tdir)
    save_session(s)
    return _ok(task=tid, dir=str(tdir), card=card_text(t), vague_terms=vague,
               next="Show the card to the user in Arabic and ask them to type /agree to approve it."
                    + (" The card has vague terms: get a precise clarification first (th_task update_card clarification=...)." if vague and not t["clarification"] else "")
                    + ("" if a.get("task_type") in TASK_TYPES else " task_type was not given, so it is 'complex'; correct it with update_card task_type=routine if it is routine (" + TYPE_GUIDE + ")."))


def op_update_card(sid: str, a: dict) -> str:
    s = session(sid)
    t = _active(s)
    if not t:
        return _err("no active task")
    for k in ("title", "deliverable", "range", "clarification"):
        if a.get(k):
            t[k] = str(a[k]).strip()
    if a.get("locations"):
        t["locations"] = [str(x).strip() for x in a["locations"]]
    if a.get("sources"):
        t["sources"] = [str(x).strip() for x in a["sources"]]
    if a.get("rules"):
        t["rules"] = [{"id": f"{t['id']}-R{i + 1}", "text": str(r).strip()} for i, r in enumerate(a["rules"]) if str(r).strip()]
    if a.get("mode") in MODE_AR:
        t["mode"] = a["mode"]
    if a.get("task_type") in TASK_TYPES:
        t["task_type"] = a["task_type"]
    t["card_approved"] = False
    t["plan"]["approved"] = False
    t["status"] = "draft"
    save_task(t)
    return _ok(card=card_text(t), next="Card changed: the user must approve it again with /agree.")


def op_set_plan(sid: str, a: dict) -> str:
    s = session(sid)
    t = _active(s)
    if not t:
        return _err("no active task")
    steps_in = a.get("steps") or []
    if not steps_in:
        return _err("steps required: [{text, kind}]")
    steps = []
    for i, st in enumerate(steps_in, 1):
        kind = (st.get("kind") or "").strip()
        if kind not in STEP_KINDS:
            return _err(f"step {i}: kind must be one of {sorted(STEP_KINDS)}")
        if t["mode"] == "read_only" and kind in WRITE_KINDS:
            return _err(f"step {i} ({kind}) changes something, but the task is read-only. Record it under «الإجراءات المطلوبة» in the report instead.")
        steps.append({"id": f"S{i}", "text": str(st.get("text") or "").strip(), "kind": kind, "done": False, "note": ""})
    t["plan"] = {"steps": steps, "approved": False}
    t["current_step"] = None
    save_task(t)
    return _ok(plan=card_text(t), next="Show the plan to the user in Arabic and ask them to type /agree.")


def op_start_step(sid: str, a: dict) -> str:
    s = session(sid)
    t = _active(s)
    if not t:
        return _err("no active task")
    if not t.get("card_approved") or not t["plan"].get("approved"):
        return _err("card and plan must both be approved by the user (/agree) before work starts")
    sid_ = a.get("step")
    st = next((x for x in t["plan"]["steps"] if x["id"] == sid_), None)
    if not st:
        return _err(f"unknown step {sid_}; the plan has: {[x['id'] for x in t['plan']['steps']]}. A new step needs a new plan + approval.")
    t["current_step"] = st["id"]
    t["status"] = "active"
    t["log"].append({"t": time.strftime("%H:%M"), "start": st["id"]})
    save_task(t)
    return _ok(step=st)


def op_done_step(sid: str, a: dict) -> str:
    s = session(sid)
    t = _active(s)
    if not t:
        return _err("no active task")
    st = next((x for x in t["plan"]["steps"] if x["id"] == a.get("step")), None)
    if not st:
        return _err("unknown step")
    st["done"] = True
    st["note"] = str(a.get("note") or "")[:500]
    if t.get("current_step") == st["id"]:
        t["current_step"] = None
    t["log"].append({"t": time.strftime("%H:%M"), "done": st["id"]})
    save_task(t)
    left = [x["id"] for x in t["plan"]["steps"] if not x.get("done")]
    return _ok(remaining=left)


def op_status(sid: str, a: dict) -> str:
    s = session(sid)
    t = _active(s)
    others = [load_task(d) for d in s["tasks"] if d != s.get("active")]
    return _ok(tasks_in_session=f"{len(s['tasks'])}/{_max_tasks()}", active=card_text(t) if t else None,
               other_tasks=[{"id": o["id"], "title": o["title"], "status": o["status"]} for o in others if o],
               context=s.get("ctx", {}).get("ratio"), handoff=bool(s.get("handoff")))


def op_switch(sid: str, a: dict) -> str:
    s = session(sid)
    target = next((d for d in s["tasks"] if (load_task(d) or {}).get("id") == a.get("task")), None)
    if not target:
        return _err("that task is not part of this session")
    cur = _active(s)
    if cur and cur["status"] != "closed":
        cur["status"] = "paused"
        cur["current_step"] = None
        save_task(cur)
    s["active"] = target
    t = load_task(target)
    if t and t["status"] == "paused":
        t["status"] = "active" if t["plan"].get("approved") else ("approved" if t.get("card_approved") else "draft")
        save_task(t)
    save_session(s)
    return _ok(active=card_text(t))


def op_pause(sid: str, a: dict) -> str:
    s = session(sid)
    t = _active(s)
    if not t:
        return _err("no active task")
    t["status"] = "paused"
    t["current_step"] = None
    save_task(t)
    return _ok(paused=t["id"], resume_text=resume_text(t))


def op_close(sid: str, a: dict) -> str:
    s = session(sid)
    t = _active(s)
    if not t:
        return _err("no active task")
    left = [x["id"] for x in t["plan"]["steps"] if not x.get("done")]
    if left and not a.get("reason_for_open_steps"):
        return _err(f"steps not done: {left}. Finish them, or close with reason_for_open_steps (shown in the report).")
    t["status"] = "closed"
    t["current_step"] = None
    t["closed"] = {"t": time.strftime("%Y-%m-%d %H:%M"), "summary": str(a.get("summary") or "")[:1000],
                   "open_steps": left, "reason": str(a.get("reason_for_open_steps") or "")}
    save_task(t)
    s["active"] = None
    save_session(s)
    can_more = len(s["tasks"]) < _max_tasks()
    return _ok(closed=t["id"], more_tasks_allowed_here=can_more,
               next=("The user may start ONE more task in this session." if can_more else _new_session_hint(s)))


def resume_text(t: dict) -> str:
    return f"استئناف المهمة: {t['dir']}"


def op_resume(sid: str, a: dict) -> str:
    s = session(sid)
    d = str(a.get("task_dir") or "").strip().strip('"')
    t = load_task(d)
    if not t:
        return _err("no task.json in that folder")
    if d in s["tasks"]:
        return op_switch(sid, {"task": t["id"]})
    if len(s["tasks"]) >= _max_tasks():
        return _err("max tasks per session reached", user_message_ar=_new_session_hint(s))
    cur = _active(s)
    if cur and cur["status"] != "closed":
        cur["status"] = "paused"
        save_task(cur)
    t["session_id"] = sid
    t["status"] = "active" if t.get("card_approved") else "draft"
    t["current_step"] = None
    t["log"].append({"t": time.strftime("%H:%M"), "resumed_in": sid})
    save_task(t)
    s["tasks"].append(d)
    s["active"] = d
    save_session(s)
    ho = Path(d) / "handoff.md"
    return _ok(card=card_text(t), handoff_notes=ho.read_text(encoding="utf-8")[:4000] if ho.exists() else "",
               next="Show the card in Arabic, confirm with the user where to continue, then continue the plan (use the ledger).")


def op_handoff(sid: str, a: dict) -> str:
    s = session(sid)
    t = _active(s)
    if not t:
        return _err("no active task")
    write_handoff(s, t, notes=str(a.get("notes") or ""))
    return _ok(handoff_file=str(Path(t["dir"]) / "handoff.md"), resume_text=resume_text(t))


def write_handoff(s: dict, t: dict, notes: str = "") -> None:
    t["status"] = "paused" if t["status"] == "active" else t["status"]
    t["current_step"] = None
    save_task(t)
    ledger = Path(t["dir"]) / "ledger.json"
    lstat = ""
    if ledger.exists():
        L = _read(ledger, {})
        items = L.get("items", {})
        counts: dict[str, int] = {}
        for v in items.values():
            counts[v.get("status", "?")] = counts.get(v.get("status", "?"), 0) + 1
        lstat = "، ".join(f"{k}: {v}" for k, v in counts.items())
    prev = (Path(t["dir"]) / "handoff.md").read_text(encoding="utf-8") if (Path(t["dir"]) / "handoff.md").exists() else ""
    text = (f"# تسليم الجلسة — {t['id']} ({time.strftime('%Y-%m-%d %H:%M')})\n\n"
            f"للمتابعة: افتح محادثة جديدة والصق السطر التالي:\n\n    {resume_text(t)}\n\n"
            f"## حالة السجل (ledger)\n{lstat or 'لا يوجد سجل بعد'}\n\n"
            + (f"## ملاحظات المساعد\n{notes}\n\n" if notes else "")
            + card_text(t)
            + (f"\n\n---\n{prev}" if prev and notes else ""))
    (Path(t["dir"]) / "handoff.md").write_text(text, encoding="utf-8")
    s["handoff"] = {"t": time.strftime("%H:%M"), "task": t["id"], "file": str(Path(t["dir"]) / "handoff.md")}
    save_session(s)


OPS = {"create": op_create, "update_card": op_update_card, "set_plan": op_set_plan, "start_step": op_start_step,
       "done_step": op_done_step, "status": op_status, "switch": op_switch, "pause": op_pause, "close": op_close,
       "resume": op_resume, "handoff": op_handoff}

TOOL_SCHEMA = {
    "name": "th_task",
    "description": (
        "Task boundaries for this session (TH review team). EVERY piece of work belongs to a task card. "
        "Actions: create (new card: title, deliverable — ONE output, locations — each 'platform:/drive:/local:' + exact place, "
        "range, sources, mode read_only|edit, task_type routine|complex (" + TYPE_GUIDE + "), rules[], clarification), update_card, set_plan (steps:[{text, kind}], kinds: "
        + ", ".join(STEP_KINDS) + "), start_step(step), done_step(step, note), status, switch(task), pause, "
        "close(summary[, reason_for_open_steps]), resume(task_dir), handoff(notes). Only the USER approves cards and plans "
        "(they type /agree). Max " + str(policy.load().get('max_tasks_per_session', 2)) + " tasks per session."),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(OPS)},
            "title": {"type": "string"}, "deliverable": {"type": "string"},
            "locations": {"type": "array", "items": {"type": "string"}}, "range": {"type": "string"},
            "sources": {"type": "array", "items": {"type": "string"}},
            "mode": {"type": "string", "enum": ["read_only", "edit"]},
            "task_type": {"type": "string", "enum": list(TASK_TYPES)},
            "rules": {"type": "array", "items": {"type": "string"}}, "clarification": {"type": "string"},
            "steps": {"type": "array", "items": {"type": "object", "properties": {"text": {"type": "string"}, "kind": {"type": "string"}}}},
            "step": {"type": "string"}, "note": {"type": "string"}, "task": {"type": "string"},
            "summary": {"type": "string"}, "reason_for_open_steps": {"type": "string"},
            "task_dir": {"type": "string"}, "notes": {"type": "string"},
        },
        "required": ["action"],
    },
}


def tool_handler(args: dict, session_id: str = "", **_: Any) -> str:
    sid = session_id or last_session_id()
    fn = OPS.get((args or {}).get("action", ""))
    if not fn:
        return _err(f"action must be one of {list(OPS)}")
    try:
        return fn(sid, args)
    except Exception as exc:
        return _err(f"{type(exc).__name__}: {exc}")


# ----------------------------------------------------------------------------- user commands
def cmd_approve(raw_args: str = "", session_id: str = "", **_: Any) -> str:
    sid = session_id or last_session_id()
    s = session(sid)
    t = _active(s)
    if not t:
        return "لا توجد مهمة نشطة للموافقة عليها."
    what = (raw_args or "").strip().lower()
    out = []
    if not t.get("card_approved") and what in ("", "card", "all", "البطاقة", "الكل"):
        if t.get("vague_terms") and not t.get("clarification"):
            return (f"لا يمكن اعتماد البطاقة: فيها مصطلحات عامة ({'، '.join(t['vague_terms'])}) دون توضيح. "
                    "اطلب من المساعد توضيح المقصود بدقة أولًا.")
        t["card_approved"] = True
        t["status"] = "approved"
        t["log"].append({"t": time.strftime("%H:%M"), "user_approved": "card"})
        out.append(f"✅ اعتُمدت بطاقة المهمة {t['id']}.")
        what = "card-done"
    if what in ("", "plan", "all", "الخطة", "الكل") and t["plan"].get("steps") and not t["plan"].get("approved"):
        if not t.get("card_approved"):
            return "اعتمد البطاقة أولًا: /agree card"
        t["plan"]["approved"] = True
        t["log"].append({"t": time.strftime("%H:%M"), "user_approved": "plan"})
        out.append(f"✅ اعتُمدت الخطة ({len(t['plan']['steps'])} خطوات).")
    save_task(t)
    if not out:
        return "لا يوجد شيء بانتظار الموافقة." if t.get("card_approved") else "لا يوجد شيء للموافقة."
    return " ".join(out) + " (اعتماد من المستخدم — محفوظ محليًا)"


def cmd_task(raw_args: str = "", session_id: str = "", **_: Any) -> str:
    sid = session_id or last_session_id()
    s = session(sid)
    t = _active(s)
    lines = [f"مهام الجلسة: {len(s['tasks'])}/{_max_tasks()}"]
    r = (s.get("ctx") or {}).get("ratio")
    if r is not None:
        lines.append(f"امتلاء ذاكرة الجلسة: {round(r * 100)}%")
    lines.append(card_text(t) if t else "لا توجد مهمة نشطة.")
    return "\n".join(lines)


def cmd_handoff(raw_args: str = "", session_id: str = "", **_: Any) -> str:
    sid = session_id or last_session_id()
    s = session(sid)
    t = _active(s)
    if not t:
        return "لا توجد مهمة نشطة."
    write_handoff(s, t)
    return f"حُفظ ملف التسليم. افتح محادثة جديدة والصق:\n\n{resume_text(t)}"


# ----------------------------------------------------------------------------- hooks
def on_post_api_request(session_id: str = "", usage: Any = None, context_length: Any = None, **_: Any):
    if not session_id or not context_length:
        return None
    try:
        u = usage or {}
        prompt = u.get("prompt_tokens") or ((u.get("input_tokens") or 0) + (u.get("cache_read_tokens") or 0) + (u.get("cache_write_tokens") or 0))
        if not prompt:
            return None
        ratio = float(prompt) / float(context_length)
        s = session(session_id)
        s["ctx"] = {"prompt_tokens": int(prompt), "context_length": int(context_length), "ratio": round(ratio, 3),
                    "t": time.strftime("%H:%M")}
        thr = float(policy.load().get("handoff_context_ratio", 0.5))
        if ratio >= thr and not s.get("handoff"):
            t = _active(s)
            if t:
                save_session(s)
                write_handoff(s, t)
                return None
            s["handoff"] = {"t": time.strftime("%H:%M"), "task": None, "file": None}
        save_session(s)
    except Exception:
        pass
    return None


def engine_advice(model: str, t: Optional[dict]) -> list:
    """Split policy: routine-only engines (e.g. Claude Sonnet) for routine tasks; complex tasks -> recommend a
    full-tier engine (e.g. Claude Opus) before any opinion. Advice only; unapproved engines are blocked elsewhere."""
    tier = policy.tier(model)
    if not tier:
        return []
    fam = policy.family_name(model)
    ttype = (t or {}).get("task_type") or ("complex" if t else "")
    if tier == "routine":
        if ttype == "complex":
            return [f"ENGINE ADVICE: task {t['id']} is COMPLEX, but the current engine ({fam}) is approved for ROUTINE "
                    "tasks only. BEFORE giving any legal opinion or accept/reject conclusion, recommend in Arabic that "
                    f"the user switch to {policy.full_tier_list()} with /model (or the model name under the chat box) - "
                    "the task card, plan and files are kept. Mechanical steps (reading, extraction, listing) may continue. "
                    "If the user declines, proceed and state in the report which engine produced the opinion."]
        return [f"ENGINE NOTE: {fam} is approved for ROUTINE tasks only. Set task_type on every card ({TYPE_GUIDE}); "
                "for a complex task recommend switching to a full-tier engine (/model) before the opinion."]
    if ttype == "routine":
        return ["ENGINE TIP (optional, at most once per task): this is a ROUTINE task; Claude Sonnet 5.5+ is approved for "
                "routine work at about half the cost - you may mention that the user can switch with /model. Do not insist."]
    return []


INJECT_HEAD = "[TH-SESSION-STATE — written by the local TH plugin from files on disk; authoritative over your memory]"


def on_pre_llm_call(session_id: str = "", model: str = "", **_: Any):
    try:
        s = session(session_id)
        t = _active(s)
        ok, why = policy.check(model)
        lines = [INJECT_HEAD, f"engine: {model} — {'approved' if ok else 'NOT APPROVED: ' + why}",
                 f"tasks in this session: {len(s['tasks'])}/{_max_tasks()}",
                 "approval command for cards/plans: the USER types /موافق (or /agree). NOT /approve — that is a "
                 "different Hermes command. Handoff command: /newchat (or /تسليم)."]
        if t:
            steps = t["plan"].get("steps", [])
            lines += [
                f"ACTIVE TASK {t['id']}: {t['title']} | mode: {t['mode']} | type: {t.get('task_type') or 'complex'} | card {'APPROVED' if t.get('card_approved') else 'NOT approved'}"
                f" | plan {'APPROVED' if t['plan'].get('approved') else 'NOT approved'} | current step: {t.get('current_step') or '-'}",
                f"deliverable: {t['deliverable']}" + (f" | clarification: {t['clarification']}" if t.get("clarification") else ""),
                f"locations: {'; '.join(t['locations'])} | range: {t.get('range') or '-'}",
                f"TASK FOLDER: {t['dir']} - write EVERY file of this task (report, evidence, copies) inside it only. A "
                "relative path in the request or deliverable (e.g. out/report.md) means <TASK FOLDER>/out/report.md, and "
                "the final report is <TASK FOLDER>/out/report.md. Never write or copy files to the home folder, the current "
                "directory, ~/out or ~/TH-Work/out.",
                "rules: " + "; ".join(f"{r['id']} {r['text']}" for r in t.get("rules", []))[:900],
                "plan: " + "; ".join(f"{x['id']}[{x['kind']}]{'✓' if x.get('done') else ''} {x['text'][:80]}" for x in steps)[:900],
                "BOUNDARIES: do only what this card and its approved plan say. A request outside the deliverable/range/"
                "locations is a NEW task: don't do it — say so, and either (tasks < max) offer to pause/close this one and "
                "create a new card, or (tasks = max) ask the user to open a new chat. Never add, skip or change plan steps "
                "silently: changes need set_plan + the user's /agree. Never invent page contents, files or results.",
            ]
            others = [load_task(d) for d in s["tasks"] if d != s.get("active")]
            if others:
                lines.append("other tasks (NOT active, don't use their rules/files): " + ", ".join(
                    f"{o['id']} {o['title'][:30]} ({o['status']})" for o in others if o))
        else:
            lines.append("NO ACTIVE TASK. Before any work: collect the task details from the user and call th_task create. "
                         "(Session-start checks and questions are fine.)")
        lines += engine_advice(model, t)
        if s.get("handoff"):
            lines.append("HANDOFF REQUIRED: the session context is over the limit. Do NOT start new steps or items. Finish "
                         "the current item only, save results, call th_task handoff with short notes, then tell the user "
                         "to open a new chat and paste the resume line. No new tasks in this session.")
        return {"context": "\n".join(lines)}
    except Exception:
        return None


WHATS_NEW_VERSION = "1.3.0"
WHATS_NEW = (
    "\n\n---\n🆕 **الجديد في الإصدار 1.3.0:**\n"
    "- تُقرأ ملفات PDF من طبقتها النصية مباشرة، ولا تُستعمل القراءة الضوئية إلا للصفحات الممسوحة؛ فتقل الملاحظات غير الصحيحة.\n"
    "- فحص آلي دقيق لأرقام الهوية والإقامة والآيبان بالأمر `th check`، بدلًا من الحساب اليدوي.\n"
    "- اعتُمد Claude Sonnet 5.5 فأعلى للمهام الروتينية، وتبقى المهام المركّبة والآراء القانونية على Claude Opus؛ "
    "وسيقترح عليك المساعد التبديل عند الحاجة.\n"
    "- ضوابط أوضح للاقتباس، ولتحديد هوية الأطراف برقم الهوية، ولإثبات ملكية الحساب البنكي."
)


def _whats_new_once() -> str:
    """The 'what's new' note, shown once per PC after an update (marker in the state dir)."""
    try:
        mark = _state_dir() / "whats_new_seen.txt"
        if mark.exists() and mark.read_text(encoding="utf-8").strip() == WHATS_NEW_VERSION:
            return ""
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(WHATS_NEW_VERSION, encoding="utf-8")
        return WHATS_NEW
    except Exception:
        return ""


def on_transform_llm_output(response_text: str = "", session_id: str = "", model: str = "", **_: Any):
    try:
        ok, _why = policy.check(model)
        if not ok:
            return policy.blocked_message(model)
        s = session(session_id, create=False)
        t = _active(s)
        out = response_text or ""
        h = header(t)
        if not out.lstrip().startswith("[") or h not in out[:200]:
            out = f"{h}\n\n{out}"
        ho = s.get("handoff")
        if ho:
            r = round(((s.get("ctx") or {}).get("ratio") or 0) * 100)
            tail = (f"\n\n---\n⚠️ **امتلأ أكثر من نصف ذاكرة هذه الجلسة ({r}%).** لضمان الدقة وعدم الخلط، أكمل في محادثة جديدة: "
                    "افتح «محادثة جديدة» والصق السطر التالي:\n\n")
            tail += f"`استئناف المهمة: {Path(ho['file']).parent}`" if ho.get("file") else "واكتب مهمتك من جديد."
            if "امتلأ أكثر من نصف ذاكرة" not in out:
                out += tail
        out += _whats_new_once()
        return out if out != response_text else None
    except Exception:
        return None
