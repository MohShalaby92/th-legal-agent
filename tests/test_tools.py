"""Tests for the th helper scripts: PDF text layer vs OCR and `th check` (synthetic data only)."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

os.environ["TH_PRIVACY_DIR"] = tempfile.mkdtemp(prefix="th-tools-priv-")  # never the real vault
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS = ROOT / "skills" / "th-legal" / "th-local-docs" / "scripts"
TH = ROOT / "skills" / "th-legal" / "th.py"
sys.path.insert(0, str(HERE))
from test_masker import GOOD_NID, BAD_NID, GOOD_IQAMA, GOOD_IBAN, BAD_IBAN  # noqa: E402

FONT = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf"


def _load_extract():
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("extract_text_t", SCRIPTS / "extract_text.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _presentation_text(n_letters: int = 60) -> str:
    """Arabic letters written as presentation forms (U+FE70..U+FEFC), as many PDF generators store them."""
    forms = [chr(c) for c in range(0xFE80, 0xFEFC)
             if len(unicodedata.normalize("NFKC", chr(c))) == 1 and 0x0621 <= ord(unicodedata.normalize("NFKC", chr(c))) <= 0x064A]
    words = []
    for i in range(0, n_letters, 5):
        words.append("".join(forms[(i + k) % len(forms)] for k in range(5)))
    return " ".join(words)


def _make_pdf(path: Path, text: str) -> None:
    import pymupdf as fitz
    doc = fitz.open()
    page = doc.new_page()
    kw = {"fontfile": str(FONT), "fontname": "F0"} if FONT.exists() else {}
    for i in range(0, len(text), 40):
        page.insert_text((40, 60 + i), text[i:i + 40], fontsize=12, **kw)
    doc.save(str(path))


def test_presentation_form_pdf_uses_text_layer_not_ocr():
    et = _load_extract()
    calls = []
    et.ocr_local.ocr_page = lambda page: calls.append(1) or "OCR TEXT"
    pdf = Path(tempfile.mkdtemp(prefix="th-tools-pdf-")) / "forms.pdf"
    text = _presentation_text()
    _make_pdf(pdf, text)
    import pymupdf as fitz
    raw = fitz.open(str(pdf))[0].get_text("text")
    base_raw = sum(1 for c in raw if 0x0621 <= ord(c) <= 0x064A)
    assert base_raw < 10 and len(raw.strip()) > 30, "precondition: text layer holds presentation forms"
    out = list(et.pdf(pdf, "auto"))
    assert not calls, "OCR must not run on a page with a usable text layer"
    assert "[OCR]" not in out and not any(x.startswith("[NO TEXT") for x in out)
    body = "\n".join(out[1:])
    assert sum(1 for c in body if 0x0621 <= ord(c) <= 0x064A) >= 40, "output must be NFKC-normalised base letters"
    assert not et._poor(raw)


def test_blank_page_still_ocrd_and_text_layer_preferred():
    et = _load_extract()
    import pymupdf as fitz
    d = Path(tempfile.mkdtemp(prefix="th-tools-pdf-"))
    blank = d / "blank.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(str(blank))
    calls = []
    et.ocr_local.ocr_page = lambda page: calls.append(1) or ("ن" * 30)
    out = list(et.pdf(blank, "auto"))
    assert calls and "[OCR]" in out
    # OCR that reads fewer letters than a weak text layer does not replace it
    et.ocr_local.ocr_page = lambda page: "x"
    weak = d / "weak.pdf"
    _make_pdf(weak, "ab 12")
    out = list(et.pdf(weak, "auto"))
    assert "[OCR]" not in out


def _th(*args) -> str:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(TH), *args], capture_output=True, text=True, encoding="utf-8", env=env)
    return r.stdout.strip() + r.stderr.strip()


def test_th_check_id_and_iban_print_only_verdicts():
    g = [GOOD_IBAN[i:i + 4] for i in range(0, 24, 4)]
    cases = {
        ("id", GOOD_NID): "id: ok", ("id", BAD_NID): "id: BAD:checksum", ("id", GOOD_IQAMA): "id: ok",
        ("id", GOOD_NID[:9]): "id: BAD:length=9", ("id", "3" + GOOD_NID[1:]): "id: BAD:prefix",
        ("iban", GOOD_IBAN): "iban: ok", ("iban", BAD_IBAN): "iban: BAD:checksum",
        ("iban", " ".join(g)): "iban: ok", ("iban", GOOD_IBAN[2:]): "iban: BAD:no-prefix",
        ("iban", GOOD_IBAN[:-1]): "iban: BAD:length=23",
        ("iban", " ".join(reversed(g[1:])) + " " + g[0]): "iban: ok",
        ("iban", chr(0x27E6) + "IBAN-99" + chr(0x27E7)): "iban: BAD:unresolved-token",
    }
    for (kind, value), want in cases.items():
        out = _th("check", kind, *value.split())
        assert out.startswith(want), (kind, want, out[:80])
        digits = "".join(c for c in value if c.isdigit())
        assert len(digits) < 8 or digits not in out.replace(" ", ""), "the value must never be printed"
    assert "bank=AlRajhi" in _th("check", "iban", GOOD_IBAN)
    assert "IQAMA" in _th("check", "id", GOOD_IQAMA)
    assert "check id|iban" in _th("help")


def test_extract_save_same_name_in_two_folders_keeps_both():
    """v1.3.0 eval: every claim folder has the same file names; `--save` overwrote the first claim's evidence with
    the second's (agents re-extracted with prefixes, verify failed meanwhile)."""
    root = Path(tempfile.mkdtemp(prefix="th-ev-"))
    task = root / "task"
    for claim, word in (("3101", "alpha"), ("3102", "bravo")):
        d = root / "claims" / claim
        d.mkdir(parents=True)
        (d / "form.txt").write_text("text " + word, encoding="utf-8")
        r = subprocess.run([sys.executable, str(SCRIPTS / "extract_text.py"), str(d / "form.txt"), "--save", str(task)],
                           capture_output=True, text=True, encoding="utf-8", env=dict(os.environ))
        assert r.returncode == 0, r.stderr[-500:]
    ev = sorted((task / "evidence").glob("*.txt"))
    texts = " ".join(x.read_text(encoding="utf-8") for x in ev)
    assert len(ev) == 2 and "alpha" in texts and "bravo" in texts, [x.name for x in ev]
    # re-extracting the SAME file updates its own evidence instead of adding a third file
    subprocess.run([sys.executable, str(SCRIPTS / "extract_text.py"), str(root / "claims" / "3101" / "form.txt"),
                    "--save", str(task)], capture_output=True, text=True, encoding="utf-8", env=dict(os.environ))
    assert len(list((task / "evidence").glob("*.txt"))) == 2

if __name__ == "__main__":
    import inspect
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as e:
                import traceback
                fails += 1
                print("FAIL", name, type(e).__name__, e)
                traceback.print_exc(limit=3)
    sys.exit(1 if fails else 0)
