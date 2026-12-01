"""Engine policy: which AI models may receive the team's data (see policy.json)."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

_HERE = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def load() -> dict:
    try:
        return json.loads((_HERE / "policy.json").read_text(encoding="utf-8"))
    except Exception:
        return {"families": [], "deny_substrings": [], "handoff_context_ratio": 0.5, "max_tasks_per_session": 2}


def _version(m: re.Match) -> tuple[int, int]:
    major, minor = m.group(1), m.group(2)
    if minor is None and len(major) == 2:  # "gpt-56-sol" style -> 5.6
        return int(major[0]), int(major[1])
    return int(major), int(minor or 0)


def check(model: str) -> tuple[bool, str]:
    """(approved, reason). Unknown / unparseable models are rejected."""
    pol = load()
    name = (model or "").strip().lower()
    if not name:
        return False, "no model"
    for bad in pol.get("deny_substrings", []):
        if bad.lower() in name:
            return False, f"denied variant ({bad})"
    for fam in pol.get("families", []):
        m = re.search(fam["pattern"], name)
        if m:
            ver = _version(m)
            if ver >= tuple(fam["min"]):
                return True, f"{fam['name']} {ver[0]}.{ver[1]}"
            return False, f"{fam['name']} {ver[0]}.{ver[1]} is below minimum {fam['min'][0]}.{fam['min'][1]}"
    return False, "not an approved engine family"


def tier(model: str) -> str:
    """'full' (any task), 'routine' (approved for routine tasks only) or '' (not approved)."""
    ok, _why = check(model)
    if not ok:
        return ""
    name = (model or "").strip().lower()
    for fam in load().get("families", []):
        if re.search(fam["pattern"], name):
            return "routine" if fam.get("routine_only") else "full"
    return ""


def family_name(model: str) -> str:
    name = (model or "").strip().lower()
    for fam in load().get("families", []):
        if re.search(fam["pattern"], name):
            return fam["name"]
    return model or "?"


def full_tier_list() -> str:
    return " / ".join(f"{f['name']} {f['min'][0]}.{f['min'][1]}+" for f in load().get("families", []) if not f.get("routine_only"))


def approved_list_ar() -> str:
    fams = load().get("families", [])
    return " أو ".join(f"{f['name']} {f['min'][0]}.{f['min'][1]} فأعلى" + (" (للمهام الروتينية)" if f.get("routine_only") else "")
                       for f in fams)


def blocked_message(model: str) -> str:
    return (f"⛔ المحرك الحالي ({model or 'غير معروف'}) غير معتمد لعمل الفريق، ولم يُرسل إليه أي محتوى.\n"
            f"المحركات المعتمدة: {approved_list_ar()}.\n"
            "بدّل المحرك بالنقر على اسم النموذج أسفل مربع الكتابة (أو اكتب /model)، ثم أعد إرسال طلبك.")
