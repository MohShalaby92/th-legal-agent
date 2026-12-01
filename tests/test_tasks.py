"""Tests for engine policy, task boundaries, gates, aux masking and the handoff trigger (synthetic data only)."""
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(__file__)
os.environ["HERMES_HOME"] = tempfile.mkdtemp(prefix="th-tasks-home-")
os.environ["TH_PRIVACY_DIR"] = tempfile.mkdtemp(prefix="th-tasks-priv-")
os.environ["TH_STATE_DIR"] = tempfile.mkdtemp(prefix="th-tasks-state-")
os.environ["TH_WORK_DIR"] = tempfile.mkdtemp(prefix="th-tasks-work-")
sys.path.insert(0, HERE)
from test_masker import GOOD_NID  # noqa: E402

PKG = os.path.join(HERE, "..", "plugins", "th-privacy-shield")
spec = importlib.util.spec_from_file_location("th_privacy_shield_t", os.path.join(PKG, "__init__.py"),
                                              submodule_search_locations=[PKG])
P = importlib.util.module_from_spec(spec)
sys.modules["th_privacy_shield_t"] = P
spec.loader.exec_module(P)


class Ctx:
    def __init__(self):
        self.mw, self.hooks, self.tools, self.cmds = {}, {}, {}, {}

    def register_middleware(self, k, f): self.mw[k] = f
    def register_hook(self, k, f): self.hooks[k] = f
    def register_tool(self, name, **kw): self.tools[name] = kw
    def register_command(self, name, f, **kw): self.cmds[name] = f
    def register_system_prompt_section(self, *a, **k): pass


ctx = Ctx()
P.register(ctx)
TASK = ctx.tools["th_task"]["handler"]
T = sys.modules["th_privacy_shield_t.tasks"]
G = sys.modules["th_privacy_shield_t.gates"]
POL = sys.modules["th_privacy_shield_t.policy"]


def call(sid, **a):
    return json.loads(TASK(a, session_id=sid))


CARD = dict(title="تدقيق المطالبة 2006", deliverable="تقرير ملاحظات على مستندات المطالبة 2006",
            locations=["platform: القضية 234 / المطالبة 2006"], range="المطالبة 2006", sources=["المنصة"],
            mode="read_only", rules=["مطابقة المستندات", "رصد النواقص"])


# ----------------------------------------------------------------------------- engine gate
def test_engine_policy():
    for m in ("claude-opus-5-5", "anthropic/claude-opus-5.5", "claude-opus-6", "gpt-5.6-sol", "gpt-6-sol", "openai-gpt-56-sol", "claude-sonnet-5-5", "anthropic/claude-sonnet-5.6"):
        assert POL.check(m)[0], m
    for m in ("upstage/solar-mini4:free", "claude-opus-4.6", "claude-opus-5", "gpt-5.5-sol", "gpt-6-sol-mini", "claude-sonnet-5-4", "claude-haiku-5-5", "claude-sonnet-5-5-mini", ""):
        assert not POL.check(m)[0], m


def test_unapproved_engine_gets_no_content():
    secret = f"هوية {GOOD_NID} — نص مستند سري"
    for req in ({"model": "x", "system": "sys " + secret, "messages": [{"role": "user", "content": secret}], "tools": [{"name": "t"}]},
                {"model": "x", "messages": [{"role": "system", "content": secret}, {"role": "user", "content": secret}]},
                {"model": "x", "instructions": secret, "input": [{"role": "user", "content": secret}]}):
        out = ctx.mw["llm_request"](request=req, model="upstage/solar-mini4:free")["request"]
        s = json.dumps(out, ensure_ascii=False)
        assert "سري" not in s and GOOD_NID not in s and "tools" not in out and "غير معتمد" in s
    # final reply is replaced deterministically
    assert "غير معتمد" in ctx.hooks["transform_llm_output"](response_text="hello", session_id="sX", model="solar-mini4")


def test_aux_calls_masked_in_place():
    msgs = [{"role": "user", "content": f"لخص: هوية {GOOD_NID}"},
            {"role": "assistant", "content": [{"type": "text", "text": f"الرقم {GOOD_NID}"}]}]
    ctx.hooks["pre_auxiliary_call"](request_messages=msgs, model="claude-opus-5-5", aux_task="compression")
    s = json.dumps(msgs, ensure_ascii=False)
    assert GOOD_NID not in s and "⟦NID-" in s
    msgs2 = [{"role": "user", "content": "نص مهم"}]
    ctx.hooks["pre_auxiliary_call"](request_messages=msgs2, model="some-cheap-model", aux_task="compression")
    assert "نص مهم" not in json.dumps(msgs2, ensure_ascii=False)


# ----------------------------------------------------------------------------- task lifecycle
def test_card_plan_approval_flow_and_injection():
    sid = "s-flow"
    r = call(sid, action="create", **CARD)
    assert r["ok"] and r["task"] == "M1"
    inj = ctx.hooks["pre_llm_call"](session_id=sid, model="claude-opus-5-5")["context"]
    assert "ACTIVE TASK M1" in inj and "card NOT approved" in inj and "M1-R1" in inj
    # work can't start before approval
    assert not call(sid, action="start_step", step="S1")["ok"]
    assert "اعتُمدت بطاقة" in ctx.cmds["agree"]("", session_id=sid)
    r = call(sid, action="set_plan", steps=[{"text": "قراءة صفحة المطالبة", "kind": "read"},
                                             {"text": "كتابة التقرير", "kind": "write_report"}])
    assert r["ok"]
    # read-only task refuses a write step
    assert not call(sid, action="set_plan", steps=[{"text": "رفع", "kind": "platform_upload"}])["ok"]
    assert "اعتُمدت الخطة" in ctx.cmds["agree"]("plan", session_id=sid)
    assert call(sid, action="start_step", step="S1")["ok"]
    assert not call(sid, action="start_step", step="S9")["ok"]  # invented step
    out = ctx.hooks["transform_llm_output"](response_text="تم.", session_id=sid, model="claude-opus-5-5")
    assert out.startswith("[M1 · ") and "قراءة فقط" in out and "S1" in out
    call(sid, action="done_step", step="S1")
    assert not call(sid, action="close")["ok"]  # S2 not done
    assert call(sid, action="close", reason_for_open_steps="المستخدم أوقف المهمة", summary="x")["ok"]


def test_vague_terms_need_clarification():
    sid = "s-vague"
    r = call(sid, action="create", **dict(CARD, title="تنظيم نموذج Word", deliverable="تنظيم الملف",
                                          locations=["local: سطح المكتب / بيان.docx"], mode="edit"))
    assert r["vague_terms"]
    assert "لا يمكن اعتماد البطاقة" in ctx.cmds["agree"]("", session_id=sid)
    call(sid, action="update_card", clarification="توحيد الخط وترقيم البنود فقط، دون تغيير النص")
    assert "اعتُمدت بطاقة" in ctx.cmds["agree"]("", session_id=sid)


def test_max_two_tasks_and_locations_validation():
    sid = "s-max"
    assert not call(sid, action="create", **dict(CARD, locations=["somewhere"]))["ok"]
    assert call(sid, action="create", **CARD)["ok"]
    r2 = call(sid, action="create", **dict(CARD, title="مهمة ثانية"))
    assert r2["ok"] and r2["task"] == "M2"
    s = T.session(sid)
    assert T.load_task(s["tasks"][0])["status"] == "paused"  # first auto-paused
    r3 = call(sid, action="create", **dict(CARD, title="مهمة ثالثة"))
    assert not r3["ok"] and "محادثة جديدة" in r3["user_message_ar"]
    assert call(sid, action="switch", task="M1")["ok"]


def test_handoff_at_half_context_and_resume():
    sid = "s-ctx"
    call(sid, action="create", **CARD)
    ctx.hooks["post_api_request"](session_id=sid, usage={"prompt_tokens": 40_000}, context_length=200_000)
    assert not T.session(sid).get("handoff")
    ctx.hooks["post_api_request"](session_id=sid, usage={"prompt_tokens": 101_000}, context_length=200_000)
    s = T.session(sid)
    assert s["handoff"] and Path(s["handoff"]["file"]).exists()
    out = ctx.hooks["transform_llm_output"](response_text="جواب", session_id=sid, model="claude-opus-5-5")
    assert "امتلأ أكثر من نصف" in out and "استئناف المهمة:" in out
    assert "HANDOFF REQUIRED" in ctx.hooks["pre_llm_call"](session_id=sid, model="claude-opus-5-5")["context"]
    assert not call(sid, action="create", **dict(CARD, title="جديدة"))["ok"]  # no new tasks while in handoff
    tdir = Path(s["handoff"]["file"]).parent
    r = call("s-new", action="resume", task_dir=str(tdir))
    assert r["ok"] and T.session("s-new")["active"] == str(tdir)


# ----------------------------------------------------------------------------- gates
def _gate(sid, tool, args):
    return ctx.hooks["pre_tool_call"](tool_name=tool, args=args, session_id=sid)


def test_gates():
    sid = "s-gate"
    up = {"code": "cdp('DOM.setFileInputFiles', nodeId=1, files=['a.pdf'])"}
    save = {"code": "js(\"document.querySelector('[wire\\\\:click=\\\"saveStep\\\"]').click()\")"}
    read = {"code": "import th_tools as th; print(th.drive_list('x'))"}
    assert _gate(sid, "browser_exec", read) is None
    assert _gate(sid, "browser_exec", up)["action"] == "block"  # no task
    call(sid, action="create", **CARD)
    assert "READ-ONLY" in _gate(sid, "browser_exec", save)["message"]
    assert "read-only" in _gate(sid, "browser_exec", {"code": "click_at_xy(10, 20)"})["message"]
    outside = str(Path.home() / "Desktop" / "x.docx")
    assert _gate(sid, "write_file", {"path": outside, "content": "x"})["action"] == "block"
    inside = str(Path(os.environ["TH_WORK_DIR"]) / "r.md")
    assert _gate(sid, "write_file", {"path": inside, "content": "x"}) is None
    # an edit task: allowed only inside the matching approved step
    sid2 = "s-gate2"
    call(sid2, action="create", **dict(CARD, mode="edit", title="رفع التقرير للمنصة", deliverable="رفع ملف التقرير إلى مرفقات المطالبة 2006"))
    ctx.cmds["agree"]("", session_id=sid2)
    call(sid2, action="set_plan", steps=[{"text": "قراءة", "kind": "read"}, {"text": "رفع الملف", "kind": "platform_upload"}])
    assert "approved by the user" in _gate(sid2, "browser_exec", up)["message"]
    ctx.cmds["agree"]("plan", session_id=sid2)
    call(sid2, action="start_step", step="S1")
    assert "does not allow" in _gate(sid2, "browser_exec", up)["message"]
    call(sid2, action="start_step", step="S2")
    assert _gate(sid2, "browser_exec", up) is None
    assert _gate(sid2, "browser_exec", {"code": "location.href='https://www.ilovepdf.com/merge_pdf'; js(\"document.querySelector('#processTask').click()\")"})["action"] == "block"
    assert _gate(sid2, "terminal", {"command": "rm C:/Users/x/Desktop/orig.pdf"})["action"] == "block"
    assert _gate(sid2, "terminal", {"command": "rm ~/TH-Work/t/in/tmp.pdf"}) is None


def test_commands_do_not_clash_with_hermes_builtins():
    src = Path(os.path.expandvars(r"%LOCALAPPDATA%")) / "hermes" / "hermes-agent" / "hermes_cli" / "commands.py"
    if not src.exists():
        return
    import re as _re
    text = src.read_text(encoding="utf-8")
    builtin = set(_re.findall(r'CommandDef\("([^"]+)"', text))
    for a in _re.findall(r"aliases=\(([^)]*)\)", text):
        builtin |= set(_re.findall(r'"([^"]+)"', a))
    ours = set(ctx.cmds)
    assert ours and not (ours & builtin), ours & builtin


def test_whats_new_shown_once_and_tools_scripts():
    mark = T._state_dir() / "whats_new_seen.txt"
    if mark.exists():
        mark.unlink()
    o1 = ctx.hooks["transform_llm_output"](response_text="أ", session_id="s-wn", model="claude-opus-5-5")
    o2 = ctx.hooks["transform_llm_output"](response_text="ب", session_id="s-wn", model="claude-opus-5-5")
    assert "الجديد في الإصدار 1.3.0" in o1 and "الجديد في الإصدار" not in (o2 or "")
    # verify.py: quotes are checked against saved evidence
    import json as _j, subprocess
    td = Path(os.environ["TH_WORK_DIR"]) / "verify-t"
    (td / "evidence").mkdir(parents=True, exist_ok=True)
    (td / "out").mkdir(exist_ok=True)
    (td / "evidence" / "a.txt").write_text("حُررت بتاريخ ١٥/١١/٢٠٢٥م وتم الاستلام", encoding="utf-8")
    (td / "task.json").write_text(_j.dumps({"id": "M1", "rules": [{"id": "M1-R1", "text": "x"}],
                                            "plan": {"steps": [{"id": "S1", "kind": "read", "text": "r", "done": True}]}}), encoding="utf-8")
    (td / "report.md").write_text("(M1-R1) «حررت بتاريخ 15/11/2025م» و(M1-R9) «مبلغ لم يرد أبدا»", encoding="utf-8")
    script = Path(__file__).resolve().parents[1] / "skills" / "th-legal" / "th-document-review" / "scripts" / "verify.py"
    r = subprocess.run([sys.executable, str(script), str(td)], capture_output=True, text=True, encoding="utf-8",
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert "ATTENTION" in r.stdout and "1/2" in r.stdout and "M1-R9" in r.stdout, r.stdout + r.stderr


def test_split_policy_routine_complex_advice():
    assert POL.tier("claude-sonnet-5-5") == "routine" and POL.tier("claude-opus-5-5") == "full"
    assert POL.tier("claude-sonnet-5-4") == "" and not POL.check("claude-sonnet-5-4")[0]
    pre = ctx.hooks["pre_llm_call"]
    # complex task on the routine-only engine -> recommend the full-tier engine before the opinion
    assert call("s-split1", action="create", task_type="complex", **CARD)["ok"]
    st = pre(session_id="s-split1", model="claude-sonnet-5-5")["context"]
    assert "type: complex" in st and "ENGINE ADVICE" in st and "Claude Opus" in st and "/model" in st, st
    assert "ENGINE ADVICE" not in pre(session_id="s-split1", model="claude-opus-5-5")["context"]
    # routine task: no advice on Sonnet; an optional cost tip on Opus
    assert call("s-split2", action="create", task_type="routine", **CARD)["ok"]
    st = pre(session_id="s-split2", model="claude-sonnet-5-5")["context"]
    assert "ENGINE ADVICE" not in st and "type: routine" in st
    assert "ENGINE TIP" in pre(session_id="s-split2", model="claude-opus-5-5")["context"]
    # no task yet on Sonnet: a note about routine-only
    assert "ENGINE NOTE" in pre(session_id="s-split-none", model="claude-sonnet-5-5")["context"]
    # missing type -> complex (safe default); update_card changes it; the card shows it
    r = call("s-split3", action="create", **CARD)
    assert "task_type was not given" in r["next"] and T.TASK_TYPES["complex"] in r["card"]
    r = call("s-split3", action="update_card", task_type="routine")
    assert T.TASK_TYPES["routine"] in r["card"]
    # the engine gate still refuses unapproved engines (no content sent)
    out = P.on_llm_request(request={"model": "claude-sonnet-5-4", "messages": [{"role": "user", "content": "x"}]},
                           model="claude-sonnet-5-4")
    assert out["reason"] == "engine not approved"
    assert ctx.hooks["transform_llm_output"](response_text="x", session_id="s-split1", model="claude-sonnet-5-4") \
        == POL.blocked_message("claude-sonnet-5-4")


def test_verify_nested_evidence_and_masked_quotes():
    import json as _j, subprocess
    M = P.M
    td = Path(os.environ["TH_WORK_DIR"]) / "verify-nested"
    ev = td / "evidence" / "claim-1" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (td / "out").mkdir(exist_ok=True)
    src = "رقم الهوية: " + GOOD_NID + " والمستند مؤرخ في الشهر الماضي"
    (ev / "id.pdf.txt").write_text("SOURCE: id.pdf\n" + M.mask_text(src, P.VAULT), encoding="utf-8")
    short_tok = M.mask_text(GOOD_NID, P.VAULT).split("|")[0] + chr(0x27E7)   # token without hints
    (td / "task.json").write_text(_j.dumps({"id": "M1", "rules": [], "plan": {"steps": []}}), encoding="utf-8")
    report = ("«رقم الهوية: " + GOOD_NID + "» ثم «رقم الهوية: " + short_tok + "» ثم «والمستند مؤرخ في الشهر الماضي» "
              "ثم «صياغة مقترحة ليست في المصدر»")
    (td / "report.md").write_text(report, encoding="utf-8")
    script = Path(__file__).resolve().parents[1] / "skills" / "th-legal" / "th-document-review" / "scripts" / "verify.py"
    r = subprocess.run([sys.executable, str(script), str(td)], capture_output=True, text=True, encoding="utf-8",
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert "quotes 3/4 verified" in r.stdout and "evidence files: 1" in r.stdout, r.stdout + r.stderr
    assert GOOD_NID not in r.stdout



def test_terminal_writes_outside_task_folder_blocked():
    """v1.3.0 eval: the agent copied its report to ~/out and ~/TH-Work/out with a terminal command (write_file was
    already gated). Copy/mkdir/redirect targets outside the work folder are now local_write; the state block names
    the task folder as the only place for task files."""
    work = Path(os.environ["TH_WORK_DIR"])
    home = Path.home()
    tw = G.terminal_write_targets
    assert tw('mkdir -p C:/Users/x/out && cp "$T/report.md" C:/Users/x/out/report.md')
    assert [os.path.normpath(x) for x in tw('cp "$T/report.md" "$HOME/TH-Work/out/report.md"')] == [os.path.normpath(str(home / "TH-Work" / "out" / "report.md"))]
    assert tw("echo hi > ~/out/r.md") and tw("cat a | tee /c/Users/x/out/r.md")
    assert tw('cp "C:/data/claims/a.pdf" "$T/in/a.pdf"') == []          # source outside, target unknown/inside
    assert tw("th extract x.pdf 2>&1 > /dev/null; ls -la C:/Users/x/out") == []  # reads only
    sid = "s-gate-term"
    call(sid, action="create", **CARD)
    for cmd in ('mkdir -p C:/Users/x/out && cp "$T/report.md" C:/Users/x/out/report.md',
                'cp "$T/report.md" "$HOME/out/report.md"', "echo x > " + str(home / "Desktop" / "r.md")):
        assert _gate(sid, "terminal", {"command": cmd})["action"] == "block", cmd
    inside = str(work / "M1" / "out" / "report.md").replace(chr(92), "/")
    assert _gate(sid, "terminal", {"command": 'cp "$T/report.md" "' + inside + '"'}) is None
    assert _gate(sid, "terminal", {"command": "th verify . out/report.md; ls C:/Users"}) is None
    inj = ctx.hooks["pre_llm_call"](session_id=sid, model="claude-opus-5-5")["context"]
    assert "TASK FOLDER:" in inj and "~/TH-Work/out" in inj and "out/report.md" in inj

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
