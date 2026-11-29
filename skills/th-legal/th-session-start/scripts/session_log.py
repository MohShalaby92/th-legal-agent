"""Export the REAL transcript of a session (from Hermes's saved history), privacy-masked.

  th session-log [--session <id>] [--out <file.md>]

Default: the most recent session of this PC. Follows compression (parent sessions). Adds the task cards of
the session. Everything written is masked (names, IDs, IBANs, phones -> tokens). The file is saved under
~/TH-Work/session-logs/ and only its path and counts are printed.
"""
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _thsafe import mask  # noqa: E402


def dbs():
    la = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    out = [la / "hermes" / "state.db", *sorted((la / "hermes" / "profiles").glob("*/state.db"))]
    return [p for p in out if p.exists()]


def connect(p):
    return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)


def latest():
    best = None
    for p in dbs():
        try:
            row = connect(p).execute("select id, started_at from sessions order by started_at desc limit 1").fetchone()
        except Exception:
            continue
        if row and (best is None or (row[1] or 0) > best[2]):
            best = (p, row[0], row[1] or 0)
    return best


def find(sid):
    for p in dbs():
        try:
            if connect(p).execute("select 1 from sessions where id=?", (sid,)).fetchone():
                return p
        except Exception:
            continue
    return None


def lineage(con, sid):
    chain, cur = [], sid
    for _ in range(20):
        chain.append(cur)
        row = con.execute("select parent_session_id from sessions where id=?", (cur,)).fetchone()
        if not row or not row[0]:
            break
        cur = row[0]
    return list(reversed(chain))


def short(s, n):
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + f" …[+{len(s) - n} chars]"


def main():
    a = sys.argv[1:]
    if a and a[0] in ("-h", "--help"):
        print(__doc__)
        return
    if "--session" in a:
        sid = a[a.index("--session") + 1]
        db = find(sid)
    else:
        lt = latest()
        db, sid = (lt[0], lt[1]) if lt else (None, None)
    if not db:
        print("NO SESSION FOUND")
        return
    con = connect(db)
    meta = con.execute("select model, source, started_at from sessions where id=?", (sid,)).fetchone() or ("?", "?", 0)
    chain = lineage(con, sid)
    lines = [f"# سجل الجلسة الفعلي (مُصدَّر من سجل Hermes المحفوظ)", "",
             f"- الجلسة: {sid}", f"- المحرك: {meta[0]}", f"- المصدر: {meta[1]}",
             f"- البداية: {time.strftime('%Y-%m-%d %H:%M', time.localtime(meta[2] or 0))}",
             f"- سلسلة الضغط (compression): {len(chain)} جزء", ""]
    st = Path(os.environ.get("LOCALAPPDATA") or "") / "TH-Legal" / "state" / "sessions"
    for s_id in chain:
        sf = st / (__import__("re").sub(r"[^\w.-]", "_", s_id)[:120] + ".json")
        if sf.exists():
            sdata = json.loads(sf.read_text(encoding="utf-8"))
            for tdir in sdata.get("tasks", []):
                card = Path(tdir) / "card.md"
                if card.exists():
                    lines += ["## بطاقة مهمة", card.read_text(encoding="utf-8"), ""]
            break
    n_msgs = 0
    for s_id in chain:
        rows = con.execute("select role, content, tool_name, tool_calls, timestamp from messages where session_id=? order by id",
                           (s_id,)).fetchall()
        for role, content, tool_name, tool_calls, ts in rows:
            n_msgs += 1
            when = time.strftime("%H:%M:%S", time.localtime(ts)) if isinstance(ts, (int, float)) else str(ts or "")
            label = {"user": "👤 المستخدم", "assistant": "🤖 المساعد", "tool": f"🔧 نتيجة أداة ({tool_name})"}.get(role, role)
            lines.append(f"### {when} — {label}")
            if content:
                lines.append(short(content, 4000 if role != "tool" else 1500))
            if tool_calls:
                try:
                    for c in json.loads(tool_calls):
                        fn = c.get("function", {})
                        lines.append(f"- استدعاء أداة: `{fn.get('name')}` {short(fn.get('arguments', ''), 800)}")
                except Exception:
                    lines.append(short(tool_calls, 800))
            lines.append("")
    out = Path(a[a.index("--out") + 1]) if "--out" in a else Path.home() / "TH-Work" / "session-logs" / f"{time.strftime('%Y-%m-%d_%H%M')}_{sid[-8:]}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(mask("\n".join(lines)), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"saved: {out}  (messages: {n_msgs}, parts: {len(chain)}, model: {meta[0]})")


if __name__ == "__main__":
    main()
