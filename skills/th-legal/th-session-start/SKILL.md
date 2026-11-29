---
name: th-session-start
description: "Use when a new session starts, the user greets, or asks for a new task. Checks, engine, rules, then a task card and plan the USER approves."
version: 1.2.0
metadata:
  hermes:
    tags: [th-legal, session, onboarding, task-card, arabic]
---

# بداية الجلسة وبطاقة المهمة — Session start and task card

Run this at the start of EVERY new session, before any other work, and again for a second task. Use the
`clarify` tool for choices. Write in Arabic. The plugin adds a task header to your replies — don't write one.

## 0. Privacy self-test and connection check (automatic, read-only — no permission needed)
1. `th selftest`
   - PASS: the ID and the mobile number appear as ⟦NID-n…⟧ / ⟦PHONE-n…⟧ tokens.
   - FAIL: any 10-digit ID or 05… number is visible → reply only:
     «⚠️ حماية البيانات الشخصية غير مفعّلة في هذه الجلسة. أغلق تطبيق Hermes وافتحه من جديد، وإن استمرت
     المشكلة شغّل ملف الإعداد TH-Legal-Setup مرة أخرى.» Do no other work in this session.
2. `th browser check` → JSON with `platform` and `google_drive`.
   - It starts the work browser («TH Chrome (العمل)») if it is closed — never close it yourself.
   - For each `SIGN-IN NEEDED`, ask the user to sign in in that window themselves (one short line each):
     المنصة: «سجّل الدخول إلى منصة التميمي والحمودي في نافذة "TH Chrome (العمل)"»؛
     جوجل: «سجّل الدخول بحساب جوجل الخاص بالعمل في النافذة نفسها». Run `th browser open-logins` to open
     both login pages for them. Then re-run `browser check` until both say `signed-in`.
   - Only ask for the sign-ins the task actually needs (e.g. no Google needed for a local-files task).
   - `browser: not-started` → Chrome/Edge is missing or blocked; ask the user to open the
     «TH Chrome (العمل)» shortcut on the desktop, then check again.
3. Report in ONE line, e.g. «✅ حماية البيانات تعمل · ✅ المنصة · ⚠️ جوجل: يلزم تسجيل الدخول».

## 1. Engine (المحرك)
The [TH-SESSION-STATE] block says whether the engine is approved. Approved: **Claude Opus 5.5 or newer**,
**ChatGPT Sol 5.6 or newer**. An unapproved engine is blocked locally (it receives no content), so if you can
read this the engine is approved — just state it in the one-line check. To switch: click the model name under
the chat box (or `/model`). First use with no engine: Settings → Model/Providers → Anthropic or OpenAI →
Sign in with THEIR OWN account. Never ask for a key or password in chat.

## 2. Rules (قواعد التدقيق) — mandatory
Ask: «ما قواعد التدقيق والمراجعة لهذه المهمة؟». Shortcuts: `استخدام قواعد الجلسة السابقة` (read
`~/TH-Work/rules/latest.md`, show a summary, use only after the user confirms) · `سأكتبها الآن`.
Save confirmed rules to `~/TH-Work/rules/<YYYY-MM-DD_HHMM>.md` and `latest.md`. They go on the card (step 3).

## 3. Task card (بطاقة المهمة) — every task, before any work
Collect, then call `th_task` action `create`:
| Field | What to ask | Rule |
|---|---|---|
| title | short name | — |
| deliverable | the ONE output (e.g. «تقرير ملاحظات على مستندات المطالبة 2006») | one deliverable only; two outputs = two tasks |
| locations | WHERE the files are | each starts `platform:` / `drive:` / `local:` + exact place. If unsure, find it first (`th find …`, `th.drive_search(...)`) and confirm with the user — never guess |
| range | which items | restate as a concrete list/count |
| sources | platform / Drive / local files | — |
| mode | `read_only` or `edit` | «تجربة / بدون تعديل / قراءة فقط» = read_only |
| rules | the rules from step 2 | numbered by the tool (M1-R1 …) |
| clarification | REQUIRED when the request uses a vague verb (تنظيم، تعديل، تجهيز، تحسين، تنسيق، ضبط …) | ask exactly what changes and what must NOT change; the card can't be approved without it |

Show the card (`card` in the tool result) in Arabic and say: «للاعتماد اكتب /approve (أو /موافق)».
Do NOT continue until the next [TH-SESSION-STATE] says `card APPROVED`. Never claim the user approved.

## 4. Plan → user approval → work
`th_task set_plan` with numbered steps, each with a `kind`: read, download, extract, check, write_report,
write_local_copy, edit_original, platform_save, platform_upload, drive_upload, ilovepdf. A read-only task can't
have changing kinds — they go to the report under «الإجراءات المطلوبة». Show the plan, ask for `/approve`.
Then per step: `start_step` → do exactly that step → `done_step` with a short note. A step you didn't plan =
a new plan + new approval (never silently add, skip or change steps). Changing actions (upload, platform save,
edits outside ~/TH-Work, iLovePDF) are blocked by a local gate unless the current step's kind allows them.
Ranges: run them with the ledger (skill `th-batch-range`) inside the task folder.

## 5. Finish the task
`th verify <task_dir>` → fix or mark «غير مُثبت» → final report → `th_task close` with a summary →
`th browser tidy`. Then say whether one more task is possible in this session.

## Two tasks per session, one at a time
- A request outside the active card's deliverable / range / locations is a NEW task. Say so in one line.
- Tasks in session < 2: offer to pause (`pause`) or close the current task, then start a new card (step 3).
- Tasks = 2, or the session is in handoff: «هذه مهمة جديدة. لضمان الدقة، افتح «محادثة جديدة» واكتبها هناك.»
  Do no work on it here. Questions about the CURRENT task are always fine.
- Never use one task's rules, files or findings in another.

## Handoff (context over 50%)
When the state block says `HANDOFF REQUIRED`: finish only the current item, save it (ledger), call
`th_task handoff` with short notes (where you stopped, what's next), and ask the user to open a new chat and
paste the resume line (the plugin also shows this notice). In the new chat «استئناف المهمة: <folder>» →
`th_task resume task_dir=<folder>` → show the card → continue from the ledger.

## Reminders to give once per session (one short line each)
- Personal data appears to me as tokens like 1612026250; to see real values locally: `/pii-reveal`.
- `/task` (أو `/مهمة`) shows the current task; `/approve` approves; `/handoff` moves the task to a new chat.
- Please don't paste ID numbers, IBANs or names into the chat; point me to the file instead.
