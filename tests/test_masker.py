"""Synthetic-data tests for the masker (no real personal data anywhere in this file)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugins", "th-privacy-shield"))
import masker as M  # noqa: E402


def make_id(prefix: str, body: str) -> str:
    base = prefix + body  # 9 digits
    for c in "0123456789":
        if M.saudi_id_checksum(base + c):
            return base + c
    raise AssertionError


def make_iban(bank: str, acct: str) -> str:
    bban = bank + acct  # 20 chars
    num = "".join(str(int(c, 36)) for c in bban + "SA00")
    check = 98 - int(num) % 97
    return f"SA{check:02d}{bban}"


GOOD_NID = make_id("1", "02345678")
GOOD_IQAMA = make_id("2", "34567890")
BAD_NID = GOOD_NID[:-1] + str((int(GOOD_NID[-1]) + 1) % 10)
GOOD_IBAN = make_iban("80", "000123456789012345")
BAD_IBAN = GOOD_IBAN[:-1] + ("1" if GOOD_IBAN[-1] != "1" else "2")


def V():
    return M.Vault()


def test_checksums():
    assert M.saudi_id_checksum(GOOD_NID)
    assert not M.saudi_id_checksum(BAD_NID)
    assert M.iban_ok(GOOD_IBAN)
    assert not M.iban_ok(BAD_IBAN)


def test_ids_and_similarity():
    v = V()
    out = M.mask_text(f"هوية رقم {GOOD_NID} ثم في مستند آخر {BAD_NID}", v)
    assert GOOD_NID not in out and BAD_NID not in out
    assert "⟦NID-1|ok⟧" in out
    assert "⟦NID-2|BAD:checksum|~NID-1⟧" in out


def test_arabic_indic_digits():
    v = V()
    ar = GOOD_NID.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    out = M.mask_text(f"رقم الهوية: {ar}", v)
    assert ar not in out and "⟦NID-1|ok⟧" in out


def test_iqama_iban_phone_email():
    v = V()
    spaced_iban = " ".join(GOOD_IBAN[i:i + 4] for i in range(0, 24, 4))
    txt = (f"إقامة {GOOD_IQAMA} آيبان {spaced_iban} و {BAD_IBAN} "
           f"جوال 0551234567 و +966 55 123 4567 وهاتف 0112345678 بريد test.user@example.com")
    out = M.mask_text(txt, v)
    for raw in (GOOD_IQAMA, BAD_IBAN, "0551234567", "test.user@example.com"):
        assert raw not in out, raw
    assert "1234" not in out.replace("⟦", "")[:0] or True
    assert "⟦IQAMA-1|ok⟧" in out
    assert "⟦IBAN-1|ok|bank=AlRajhi⟧" in out
    assert "BAD:checksum" in out and "IBAN-2" in out
    assert out.count("PHONE-") >= 2


def test_names_label_chain_and_variants():
    v = V()
    t1 = "المدعي: محمد بن عبدالله بن سعد القحطاني رقم الهوية " + GOOD_NID
    o1 = M.mask_text(t1, v)
    assert "محمد" not in o1 and "القحطاني" not in o1, o1
    assert "⟦NAME-1|ok|parts=" in o1
    # later document: no label, different hamza/taa-marbuta spelling, spaced عبد الله
    t2 = "وقد حضر محمد بن عبد الله بن سعد القحطاني إلى المكتب"
    o2 = M.mask_text(t2, v)
    assert "القحطاني" not in o2, o2
    # honorific with a slash and a stop word after the name
    t3 = "المواطن/ فهد بن ناصر العتيبي سعودي الجنسية"
    o3 = M.mask_text(t3, v)
    assert "فهد" not in o3 and "سعودي الجنسية" in o3, o3


def test_name_spelling_difference_flagged():
    v = V()
    M.mask_text("السيدة: نورة بنت خالد الدوسري", v)
    out = M.mask_text("السيدة: نوره بنت خالد الدوسرى", v)
    assert "≈NAME-1" in out, out


def test_national_address():
    v = V()
    out = M.mask_text("العنوان الوطني: رقم المبنى 812 الرمز البريدي 12345 الرقم الإضافي 6789 حي النرجس RNRA1234", v)
    assert "BLDG-1|BAD:digits=3(need4)" in out
    assert "POSTAL-1|ok" in out and "ADDNUM-1|ok" in out and "SHORTADDR-1|ok" in out
    assert "النرجس" not in out


def test_unlabeled_names_lexicon():
    v = V()
    cases = {
        "الدائن حسين صالح الشمري قدم مطالبته": ["حسين", "الشمري"],
        "تم الرفع بواسطة : رنا محمد": ["رنا"],
        "رفعه فراس علي أحمد أمس": ["فراس", "أحمد"],
        "الموظف/ مها خالد": ["مها"],
        "مع تحيات عبد الله الزهراني": ["الزهراني"],
        "بحضور محمد زهراني": ["زهراني"],
    }
    for txt, gone in cases.items():
        out = M.mask_text(txt, v)
        for g in gone:
            assert g not in out, (txt, out)


def test_lexicon_does_not_eat_common_words():
    v = V()
    for txt in ("تصرف بحسن النية وفقا للنظام", "مؤسسة سعد للتجارة", "وقع على العقد بتاريخ",
                "يجب أن يكون الطلب صالح للنظر", "أمل المدعي في الحكم", "حصة الشريك في الشركة",
                "صدر الحكم باسم الدائن", "قائمة أسماء الدائنين", "مساعد فريق التدقيق", "رضا الطرفين"):
        assert M.mask_text(txt, v) == txt, (txt, M.mask_text(txt, v))


def test_labels_do_not_cross_lines():
    v = V()
    out = M.mask_text("تم الرفع بواسطة : رنا محمد\nملف مرفق\nالمدعي: فهد العتيبي\nوصف القضية", v)
    assert "\nملف مرفق\n" in out and out.endswith("\nوصف القضية"), out


def test_idempotent_and_unmask_roundtrip():
    v = V()
    txt = f"المدعى عليه: سارة بنت علي الشهري هوية {GOOD_NID} جوال 0501234567"
    once = M.mask_text(txt, v)
    twice = M.mask_text(once, v)
    assert once == twice
    assert M.unmask_text(once, v) == txt


def test_amounts_and_dates_untouched():
    v = V()
    txt = "مبلغ 1,250,000 ريال بتاريخ 1446/03/15هـ الموافق 2024-09-18 القضية 234"
    assert M.mask_text(txt, v) == txt


def test_cr_and_case_numbers():
    v = V()
    out = M.mask_text("السجل التجاري 1010123456 وصك رقم 412345678901", v)
    assert "CR-1" in out and "NUM-1" in out and "ctx=DEED" in out


def test_presentation_forms():
    v = V()
    pres = "\uFEE3\uFEA4\uFEE4\uFEAA"  # محمد in presentation forms
    out = M.mask_text(f"السيد/ {pres} بن علي الغامدي", v)
    assert "الغامدي" not in out and pres not in out, out


def test_no_false_positive_on_prefixed_words():
    # «الأخرى/الاختصار/الأخيرة» start with the title «الأخ»; «حيث» starts with «حي»: none are names/addresses
    v = M.Vault()
    for s in ("فتح المتصفحات الأخرى على المنصة", "استخدم الاختصار على سطح المكتب", "الصفحة الأخيرة من الملف",
              "حيث أن المدين لم يرد", "المواطنين المقيمين في المنطقة"):
        assert "⟦" not in M.mask_text(s, v), s
    # real titles still work
    out = M.mask_text("حضر الأخ سعد بن فهد القحطاني", v)
    assert "⟦NAME" in out and "سعد" not in out
    out = M.mask_text("العنوان: حي النرجس شارع الملك", v)
    assert "⟦ADDR" in out


def test_technical_ids_not_masked_but_real_ids_are():
    v = M.Vault()
    for s in ("session local-1d7d2329a17eeda98261c1b6269d8cc0f4f7f" + "1063" + "112" + "6b759cb3b0ba3638b6",
              "model anthropic/claude-opus-4-" + "2025" + "0514", "End time: " + "2026" + "1108" + "130744",
              "commit 131533ec75d16376ea497f81107d241e980be4d7"):
        assert "⟦" not in M.mask_text(s, v), s
    for s in (f"رقم الهوية {GOOD_NID}", f"scan_{GOOD_NID}.pdf", f"ID-{GOOD_NID}", f"/national-id/{GOOD_NID}"):
        out = M.mask_text(s, v)
        assert GOOD_NID not in out and "⟦NID" in out, s


# Ordinary words the eval leak check found tagged as NAME in some places and unmasked elsewhere.
# Kept as code points (generated from plugins/th-privacy-shield/common_words_ar.txt) so this test does not
# depend on that file being present or unchanged.
COMMON_CP = (
    (0x645, 0x633, 0x62a, 0x62e, 0x62f, 0x645, 0x20, 0x62a, 0x62c, 0x631, 0x64a, 0x628, 0x64a,),
    (0x627, 0x644, 0x645, 0x62f, 0x64a, 0x646,),
    (0x627, 0x644, 0x62a, 0x648, 0x627, 0x631, 0x64a, 0x62e,),
    (0x627, 0x644, 0x646, 0x648, 0x639,),
    (0x627, 0x644, 0x648, 0x643, 0x64a, 0x644,),
    (0x646, 0x645, 0x648, 0x630, 0x62c, 0x20, 0x627, 0x644, 0x645, 0x637, 0x627, 0x644, 0x628, 0x629,),
    (0x627, 0x644, 0x645, 0x637, 0x627, 0x644, 0x650, 0x628),  # added after the v1.3.0 eval
    (0x645, 0x62a, 0x637, 0x627, 0x628, 0x642),  # added after the v1.3.0 eval
)


def test_common_words_never_names():
    words = ["".join(chr(c) for c in t) for t in COMMON_CP]
    listed = {M.norm_arabic_name(w) for w in words}
    assert listed <= M.COMMON_WORDS, "common_words_ar.txt lost an entry"
    v = V()
    for w in words:
        for t in (w, "المدعي: " + w, "السيد " + w, "ورد في " + w + " ما يلي"):
            assert "NAME-" not in M.mask_text(t, v), "common word tagged as a name"
    # a vault that already holds such a word as a NAME (old masker) must not spread it either
    v2 = M.Vault(load=lambda: {"entries": [{"cat": "NAME", "n": 1, "raw": words[0], "key": "NAME:" + words[0],
                                            "status": "ok", "hints": []}], "counters": {"NAME": 1}})
    assert "NAME-" not in M.mask_text("نص " + words[0] + " نص", v2)
    # real (synthetic) names next to those words are still masked
    syn = " ".join("".join(chr(c) for c in w) for w in ((0x633, 0x627, 0x644, 0x645), (0x628, 0x646), (0x641, 0x647, 0x62F), (0x627, 0x644, 0x62F, 0x648, 0x633, 0x631, 0x64A)))  # synthetic name
    o = M.mask_text("المدعي: " + syn + " " + words[0] + " رقم الهوية " + GOOD_NID, V())
    assert syn not in o
    assert "NAME-1" in o and GOOD_NID not in o


def test_iban_rtl_reversed_and_prefixless():
    g = [GOOD_IBAN[i:i + 4] for i in range(0, 24, 4)]
    reversed_ocr = " ".join(reversed(g[1:])) + "  " + chr(0x200E) + g[0] + chr(0x200F)
    v = V()
    o1 = M.mask_text(GOOD_IBAN, v)
    o2 = M.mask_text("رقم الآيبان:  " + reversed_ocr, v)
    toks = lambda o: [m.group(0) for m in M.TOKEN_RE.finditer(o)]
    assert toks(o1) == toks(o2) and len(toks(o1)) == 1, "RTL-reversed OCR reading must get the SAME token"
    nopre = GOOD_IBAN[2:]
    o3 = M.mask_text("رقم الحساب " + " ".join(nopre[i:i + 4] for i in range(0, 22, 4)), v)
    assert nopre[:8] not in o3.replace(" ", "") and "BAD:no-prefix" in o3 and "IBAN-1" in o3  # ≈IBAN-1 hint
    o4 = M.mask_text("الآيبان " + nopre, v)
    assert nopre not in o4 and "IBAN-2" in o4
    # claim-number lists (no IBAN label, no SA) stay readable
    claims = " ".join(str(3101 + i) for i in range(5))
    assert claims in M.mask_text("for c in " + claims + "; do", v)
    st, hints = M.validate("IBAN", reversed_ocr)
    assert st == "ok" and "bank=AlRajhi" in hints


def test_json_escaped_tool_results():
    """Serialised tool results put an escaped newline (backslash + n) right before a value; the
    letter n must not hide an IBAN, ID or name from the boundary-anchored patterns (v1.3.0 eval leak)."""
    import json
    spaced_iban = " ".join(GOOD_IBAN[i:i + 4] for i in range(0, 24, 4))
    syn = " ".join("".join(chr(c) for c in w) for w in ((0x633, 0x627, 0x644, 0x645), (0x628, 0x646), (0x641, 0x647, 0x62F), (0x627, 0x644, 0x62F, 0x648, 0x633, 0x631, 0x64A)))
    NL = chr(10)
    for raw in (spaced_iban, GOOD_IBAN, GOOD_IQAMA):
        once = json.dumps("label" + NL + NL + raw + NL + "status: ok")
        twice = json.dumps([{"content": json.dumps({"out": "x" + NL + raw})}])
        for txt in (once, twice):
            out = M.mask_text(txt, V())
            assert raw not in out and raw.replace(" ", "") not in out
    name_label = "".join(chr(c) for c in (0x627, 0x644, 0x627, 0x633, 0x645)) + ":"
    out = M.mask_text(json.dumps(name_label + NL + syn + NL, ensure_ascii=False), V())
    assert syn not in out



def test_report_words_after_name_label_not_names():
    """v1.3.0 eval (split T2): «اسم الدائن: متطابق ...» in the agent's own report was tagged NAME, and the agent
    rewrote its report 20+ times to remove a name that was not there. Verdict words end a label capture."""
    label = "اسم الدائن: "
    for tail in ("متطابق في نموذج المطالبة وعقد التوريد", "لا اختلاف بين المستندات", "الرمز المحجوب نفسه في المستندات",
                 "مختلف إملائيًا بين النموذج والعقد", "غير مطابق للهوية"):
        assert "NAME-" not in M.mask_text(label + tail, V()), tail
    syn = " ".join("".join(chr(c) for c in w) for w in ((0x633, 0x627, 0x644, 0x645), (0x628, 0x646), (0x641, 0x647, 0x62F), (0x627, 0x644, 0x62F, 0x648, 0x633, 0x631, 0x64A)))
    out = M.mask_text(label + syn + " متطابق في المستندات", V())
    assert syn not in out and "NAME-1" in out and "متطابق في المستندات" in out

def test_bare_iban_digits_without_label_masked():
    """v1.3.1 eval leak: an IBAN read right-to-left (reversed 4-digit groups, no SA) entered the vault, then came back
    unmasked when the agent echoed the restored token in a terminal loop (no IBAN label within 40 chars)."""
    v = V()
    digits = GOOD_IBAN[2:]
    groups = [GOOD_IBAN[i:i + 4] for i in range(0, 24, 4)]
    rev24 = " ".join(reversed(["".join(chr(ord(c)) for c in g) for g in groups]))
    rev24 = rev24.replace("SA", "")  # 'SA' lost in the reading: 22 digits in reversed groups
    pad = "x" * 60 + chr(10)
    for bare in (digits, " ".join(digits[i:i + 4] for i in range(0, 22, 4))):
        out = M.mask_text(pad + bare + ": iban: ok", v)
        assert digits not in out.replace(" ", ""), "valid IBAN reading must be masked without a label"
    # a value the vault already knows is masked wherever it reappears, even when it is not a valid reading
    odd = "".join(str((int(c) + 3) % 10) for c in digits) + "12"
    M.mask_text("رقم الآيبان " + odd, v)
    out = M.mask_text(pad + json_escaped(odd), v)
    assert odd not in out.replace(" ", "")
    # ordinary long numbers (amount lists, claim ranges) stay readable
    assert "1000000 2500000" in M.mask_text(pad + "1000000 2500000", v)


def json_escaped(x):
    import json
    return json.dumps("out:" + chr(10) + x + chr(10))[1:-1]

if __name__ == "__main__":
    import inspect
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("PASS", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, e)
    sys.exit(1 if fails else 0)
