"""Deterministic checks of a Saudi ID or IBAN. Prints ONLY the verdict, never the value.

  th check id <value or privacy token>     national ID (starts 1) / Iqama (starts 2):
                                           10 digits, prefix, checksum (Luhn-style)
  th check iban <value or privacy token>   Saudi IBAN: "SA" prefix, 24 characters, mod-97, bank code

Pass the privacy token exactly as you see it in the text: terminal arguments are restored to the
real value on this PC before the command runs, so the check sees the real value and you don't.
Output: `ok` or `BAD:<reason>` (+ ID type / bank name). Always use this instead of computing a
checksum yourself, and quote its verdict in the report.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _thsafe import mask  # noqa: E402  (fail-closed if the shield is missing)
import masker as M  # noqa: E402  (on sys.path after _thsafe)

TOKEN_MARKS = (chr(0x27E6), chr(0x27E7), "[[", "]]")
BANK_AR = {
    "10": "البنك الأهلي السعودي", "20": "بنك الرياض", "30": "البنك العربي الوطني", "45": "البنك السعودي الأول",
    "55": "البنك السعودي الفرنسي", "60": "بنك الجزيرة", "65": "البنك السعودي للاستثمار", "80": "مصرف الراجحي",
    "05": "مصرف الإنماء", "15": "بنك البلاد",
}


def check_id(value: str) -> str:
    v = M.digits_view(value)
    compact = re.sub(r"[\s\-\.]", "", v)
    if not compact.isdigit():
        return "BAD:not-digits"
    if len(compact) != 10:
        return f"BAD:length={len(compact)} (need 10)"
    kind = {"1": "NID / هوية وطنية", "2": "IQAMA / إقامة"}.get(compact[0])
    if kind is None:
        return "BAD:prefix (must start with 1 or 2)"
    return ("ok" if M.saudi_id_checksum(compact) else "BAD:checksum") + f" · {kind}"


def check_iban(value: str) -> str:
    canon, note = M.iban_canonical(value)
    extra = []
    if note == "rtl-reversed":
        extra.append("read right-to-left (groups reordered)")
    if note == "prefix-misread":
        extra.append("first two characters read as digits instead of SA")
    if not re.fullmatch(r"SA\d+", canon):
        return "BAD:format (Saudi IBAN = SA + 22 digits)"
    if len(canon) != 24:
        return f"BAD:length={len(canon)} (need 24)"
    code = canon[4:6]
    bank = f"bank={M.SA_BANKS.get(code, 'unknown')} ({BANK_AR.get(code, 'رمز بنك غير معروف')}, code {code})"
    good = M.iban_ok(canon)
    if note == "no-prefix":
        verdict = "BAD:no-prefix (written without SA; with SA the checksum " + ("passes" if good else "FAILS") + ")"
    else:
        verdict = "ok" if good else "BAD:checksum"
    return " · ".join([verdict, bank, *extra])


def main():
    a = sys.argv[1:]
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if len(a) < 2 or a[0] not in ("id", "iban"):
        print(__doc__)
        sys.exit(2)
    value = " ".join(a[1:]).strip().strip('"').strip("'")
    if any(m in value for m in TOKEN_MARKS):
        print(f"{a[0]}: BAD:unresolved-token (this token is not in this PC's privacy vault — check the source file)")
        return
    out = check_id(value) if a[0] == "id" else check_iban(value)
    print(mask(f"{a[0]}: {out}"))


if __name__ == "__main__":
    main()
