"""Find files on THIS PC by words in the file name (Arabic spelling variants match).

  th find <words...> [--in desktop|downloads|documents|work|all] [--ext pdf,docx]

Searches the Desktop (incl. OneDrive Desktop), Downloads, Documents and ~/TH-Work. Prints where each match
is (masked — personal names in paths become tokens; tokens work in later local tool calls).
For Drive use th_tools.drive_search(...) inside browser_exec.
"""
import os
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _thsafe import mask  # noqa: E402

SKIP_DIRS = {"AppData", "node_modules", ".git", "$RECYCLE.BIN", "__pycache__"}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    s = re.sub(r"[ًٌٍَُِّْـ]", "", s)
    s = re.sub(r"[إأآٱ]", "ا", s).replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    return s


def roots(where: str):
    h = Path.home()
    groups = {
        "desktop": [h / "Desktop", *h.glob("OneDrive*/Desktop"), *h.glob("OneDrive*/سطح المكتب")],
        "downloads": [h / "Downloads"],
        "documents": [h / "Documents", *h.glob("OneDrive*/Documents"), *h.glob("OneDrive*/المستندات")],
        "work": [h / "TH-Work"],
    }
    if where == "all":
        return [p for g in groups.values() for p in g if p.exists()]
    return [p for p in groups.get(where, []) if p.exists()]


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return
    where = a[a.index("--in") + 1] if "--in" in a else "all"
    exts = set((a[a.index("--ext") + 1].lower().split(",")) if "--ext" in a else [])
    skip = {i for i, x in enumerate(a) if x in ("--in", "--ext")} | {i + 1 for i, x in enumerate(a) if x in ("--in", "--ext")}
    words = [norm(w) for i, w in enumerate(a) if i not in skip]
    hits = []
    for root in roots(where):
        for dirpath, dirnames, filenames in os.walk(root):
            depth = len(Path(dirpath).relative_to(root).parts)
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".") and depth < 6]
            for f in filenames:
                if exts and Path(f).suffix.lower().lstrip(".") not in exts:
                    continue
                n = norm(f)
                if all(w in n for w in words):
                    p = Path(dirpath) / f
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    hits.append((st.st_mtime, p, st.st_size))
            if len(hits) > 200:
                break
    hits.sort(reverse=True)
    sys.stdout.reconfigure(encoding="utf-8")
    if not hits:
        print(f"NO MATCH for {words} in {where} — ask the user where the file is (platform / Drive / which folder).")
        return
    print(f"{len(hits)} match(es), newest first:")
    import time
    for mt, p, size in hits[:30]:
        print(mask(f"- {p}  ({size // 1024} KB, {time.strftime('%Y-%m-%d', time.localtime(mt))})"))


if __name__ == "__main__":
    main()
