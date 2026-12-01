"""Check a report against the evidence on disk, and the plan against what was done.

  th verify <task_dir> [report.md]

* every quote written as «…» in the report must appear in the task's evidence (evidence/**/*.txt|md,
  searched recursively; text saved by `th extract --save <task_dir>` and th_tools.platform_text(..., save_to=task_dir)).
  Quotes are masked with the same privacy masker before comparing (evidence holds tokens; a report may hold
  real values), and token hints are ignored («NID-3» matches «NID-3|ok»).
  «» is for verbatim source text only — corrections, headers and proposed wording go without guillemets.
* every rule id cited (M1-R2 …) must exist on the task card
* every planned step must be done (or explained)
Writes out/verify.md and prints a short summary. Unverified quotes must be marked «غير مُثبت» in the report.
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _thsafe import mask  # noqa: E402
import masker as M  # noqa: E402  (on sys.path after _thsafe)

_DIG = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).translate(_DIG)
    s = re.sub(r"[ًٌٍَُِّْـ]", "", s)
    s = re.sub(r"[إأآٱ]", "ا", s).replace("ة", "ه").replace("ى", "ي")
    s = re.sub(r"[\"'“”«»()\[\]،,:؛;.\-–—]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tok_norm(s: str) -> str:
    """Privacy tokens compared by id only (hints such as |ok|bank=… may be omitted in a report)."""
    return TOKEN_RX.sub(lambda m: f"<{m.group(1)}-{m.group(2)}>", s)


TOKEN_RX = M.TOKEN_RE  # the masker's own token pattern


def evidence_files(tdir: Path) -> list:
    ev = tdir / "evidence"
    if not ev.exists():
        return []
    return sorted(p for p in ev.rglob("*") if p.is_file() and p.suffix.lower() in (".txt", ".md"))


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return
    tdir = Path(a[0]).expanduser()
    task = json.loads((tdir / "task.json").read_text(encoding="utf-8")) if (tdir / "task.json").exists() else {}
    rep = Path(a[1]).expanduser() if len(a) > 1 else next(
        (p for p in (tdir / "out" / "report.md", tdir / "report.md") if p.exists()), None)
    if rep is None:
        cands = sorted((tdir / "out").glob("*.md")) if (tdir / "out").exists() else []
        rep = cands[-1] if cands else None
    if rep is None:
        print("NO REPORT FOUND in the task folder.")
        return
    text = rep.read_text(encoding="utf-8")
    ev_files = evidence_files(tdir)
    corpus = {str(p.relative_to(tdir)): norm(tok_norm(p.read_text(encoding="utf-8", errors="ignore"))) for p in ev_files}
    quotes = [q.strip() for q in re.findall(r"«([^«»]{6,400})»", text)]
    ok, missing = [], []
    for q in quotes:
        forms = {norm(tok_norm(q)), norm(tok_norm(mask(q)))} - {""}
        src = next((n for n, c in corpus.items() for f in forms if f in c), None)
        (ok if src else missing).append((q, src))
    rule_ids = {r["id"] for r in task.get("rules", [])}
    cited = set(re.findall(r"\bM\d+-R\d+\b", text))
    bad_rules = sorted(cited - rule_ids) if rule_ids else []
    steps = task.get("plan", {}).get("steps", [])
    open_steps = [s["id"] for s in steps if not s.get("done")]
    lines = [f"# التحقق من التقرير — {task.get('id', '?')} {task.get('title', '')}", "",
             f"- ملف التقرير: {rep.name}", f"- ملفات الأدلة: {len(ev_files)}",
             f"- الاقتباسات: {len(quotes)} — مُثبتة: {len(ok)} — غير مُثبتة: {len(missing)}",
             f"- القواعد المذكورة: {len(cited)} — غير موجودة في البطاقة: {', '.join(bad_rules) or 'لا شيء'}",
             f"- خطوات الخطة: {len(steps)} — غير منجزة: {', '.join(open_steps) or 'لا شيء'}", ""]
    if missing:
        lines.append("## اقتباسات غير مُثبتة (لم تُوجد في الأدلة المحفوظة)")
        lines += [f"- «{q}»" for q, _ in missing]
    if not ev_files:
        lines.append("⚠️ لا توجد أدلة محفوظة: استخدم `th extract <ملف> --save <مجلد المهمة>` و platform_text(..., save_to=...).")
    lines.append("")
    lines.append("## الخطة مقابل المنفَّذ")
    lines += [f"- {s['id']} [{s['kind']}] {s['text']} — {'✅' if s.get('done') else '❌ لم تُنفَّذ'}" + (f" ({s.get('note')})" if s.get("note") else "") for s in steps]
    out = tdir / "out" / "verify.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    verdict = "PASS" if not missing and not bad_rules and not open_steps and ev_files else "ATTENTION"
    print(mask(f"{verdict}: quotes {len(ok)}/{len(quotes)} verified; unknown rule ids: {bad_rules or 'none'}; "
               f"open steps: {open_steps or 'none'}; evidence files: {len(ev_files)}. Details: {out}"))
    for q, _ in missing[:15]:
        print(mask(f"  NOT FOUND: «{q[:120]}»"))


if __name__ == "__main__":
    main()
