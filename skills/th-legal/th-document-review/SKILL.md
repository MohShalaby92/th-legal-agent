---
name: th-document-review
description: "Use when checking, proofreading or revising legal documents against the task rules. Evidence-backed findings report in Arabic, verified before delivery."
version: 1.3.0
metadata:
  hermes:
    tags: [th-legal, proofreading, arabic, review, legal, evidence]
---

# تدقيق ومراجعة المستندات — Document checking & proofreading

Inputs: the ACTIVE task card (rules M1-R1…, range, locations) and its approved plan. Work only on documents
in that card's range. Task folder = the `dir` on the card (`in/`, `out/`, `evidence/`).

## Procedure per document
1. Get the file locally into the task's `in/` (platform / Drive download — `th-platform`, `th-google-drive`).
2. Extract text locally AND save it as evidence:
   `th extract "<file>" --save "<task_dir>"` (add `--dates` when only dates matter).
   Platform pages: `th.platform_text(url, save_to="<task_dir>")`. Personal data is already tokenised.
3. PDFs are read from their text layer; only pages without a usable text layer are OCR'd (`[OCR]`). Values that
   differ ONLY in OCR'd text follow rule R2 in «ضوابط إلزامية» below.
4. Check, in this order:
   - **Task rules M1-R1…** (always first; they override the defaults below).
   - **Personal data validity** from token status: any `BAD:` → error (e.g. `1251038137` =
     رقم هوية غير صحيح). `~X` → likely typo of X; `≈X` → same name, different spelling; `⊂X` → name
     shortened; `parts=N` for name length.
   - **ID and IBAN checks are deterministic — REQUIRED**: for EVERY national ID / Iqama and EVERY IBAN run
     `th check id "<token>"` / `th check iban "<token>"` (in double quotes; paste the token exactly as shown; it is restored locally,
     the output shows only `ok` / `BAD:<reason>` and the bank). Use its verdict in the finding. Never compute a
     checksum or mod-97 yourself, and never infer validity from memory.
   - **Identity and account ownership**: apply rules R3–R4 in «ضوابط إلزامية» below.
   - **Consistency across documents**: the same party must carry the SAME token everywhere. Two different
     tokens for what should be one person/ID/IBAN = inconsistency → report both tokens.
   - **Dates**: Hijri/Gregorian pairs agree (don't guess conversions — say «يحتاج تحقق»), logical order.
   - **Amounts**: digits vs written words (تفقيط) agree; totals add up; currency stated.
   - **Arabic language**: spelling (همزات، التاء المربوطة/الهاء، الألف المقصورة/الياء), grammar, legal
     phrasing, punctuation, repeated words, clause numbering, references to articles/attachments that exist.
   - **Formal elements** when the rules ask: letterhead, signatures/stamps mentioned, page numbers,
     attachments listed vs attached.
5. Write the document's findings to `out/<item>.md` and mark the ledger (`th-batch-range`), then move on.

## Findings format — every finding must be provable
| # | المستند | الصفحة/الموضع | النص كما ورد | المشكلة | القاعدة | التصحيح المقترح | الخطورة |
- «النص كما ورد» = an EXACT quote in «…» copied from the extracted text (tokens as-is). No quote → no finding,
  except "missing" findings, which state where you looked (file + pages / platform page).
- «» are ONLY for text copied verbatim from the source (the saved evidence). Suggested corrections, column headers,
  proposed legal terms, file names and your own wording are written WITHOUT «» — `th verify` treats every «…» as a
  quote that must exist in the evidence.
- القاعدة = the rule id from the card (M1-R2). Don't invent rule ids.
- Severity: `حرج` (wrong ID/IBAN/name/amount, missing signature), `متوسط` (inconsistency, wrong date),
  `طفيف` (spelling, style). Never invent page numbers; use «—» if unknown.

## ضوابط إلزامية (1.3.0) — mandatory rules
- **R1 — الاقتباس:** تُستعمل علامتا التنصيص «» للنص المنقول حرفيًا من المستند المصدر وحده. أما التصحيح المقترح،
  وعناوين الأعمدة، والمصطلحات القانونية المقترحة، وأسماء الملفات، وصياغة المساعد نفسه، فتُكتب دون علامتي التنصيص.
- **R2 — النص المقروء آليًا:** إذا ظهر اختلاف في قيمة داخل نص مقروء آليًا (`[OCR]`) فقط، وكان الحقل ذاته سليمًا في
  موضع آخر من المستند نفسه، فلا يُدرج الاختلاف صفًّا في جدول الملاحظات، وإنما يُذكر في قسم مستقل بعبارة
  «غير مقروء — يُتحقق بصريًا» مع بيان الصفحة والحقل.
  (OCR-only difference + the same field clean elsewhere in the same document → not an issue row; list it as
  unreadable / verify visually.)
- **R3 — تحديد الشخص:** رقم الهوية هو المعيار الحاسم في تحديد الشخص. فإذا تطابق رقم الهوية فالشخص واحد، ولو ورد
  اسمه مختصرًا أو بصيغة إملائية مختلفة؛ ويُشار إلى الاختصار عند الحاجة دون عدّه عيبًا. وإذا اختلف رقم الهوية فهما
  شخصان مختلفان ولو تشابه الاسمان.
  (Same ID token = same person even with a shortened name; a different ID = a different person.)
  (Same person does NOT erase a spelling finding: when the task rules check that names match, a SPELLING difference
  between documents - hamza, taa marbuta, one letter - is still an issue row, severity `طفيف`, stating that the
  ID shows it is the same person. Only a SHORTENED name (fewer parts, same spelling) is not an issue row.)
- **R4 — ملكية الحساب:** إذا كان رقم هوية صاحب الحساب في خطاب الآيبان مختلفًا عن رقم هوية الدائن، أو كان غير صحيح
  وفق `th check id`، فإن ملكية الدائن للحساب غير ثابتة؛ ويُطلب خطاب آيبان صادر باسم الدائن نفسه وبرقم هويته، ولا
  يُوصى بالصرف إلى ذلك الحساب قبل تقديمه.
  (IBAN letter holder ID different or invalid → ownership not proven → request a letter in the creditor's name.)
## Revising documents (only in an `edit` task with an approved step of kind write_local_copy / edit_original)
- .docx: edit a COPY (`out/<name>.revised.docx`) with python-docx; keep formatting; list every change in the
  report. Write tokens where personal data goes; then `pii_render` the copy for the real-value file.
- PDF: iLovePDF (`th-ilovepdf`) needs an approved step of kind `ilovepdf`.
- After editing, re-extract the edited file and re-check it. Report «تم التحقق بعد التعديل».

## Before delivering — verify
1. Merge `out/*.md` into `<task_dir>/out/report.md` (tokens). Every file of the task stays inside the task folder:
   a relative path the user names ("out/report.md") means `<task_dir>/out/report.md` - never the home folder, the
   current directory, `~/out` or `~/TH-Work/out`. Content:: summary first (documents checked / with errors /
   critical count), then the table, then items not processed and why, then «الإجراءات المطلوبة» for read-only tasks.
2. `th verify "<task_dir>"` (reads `out/report.md`) → every «quote» is checked against `evidence/`, rule ids against the card, plan
   against done steps. Fix wrong quotes from the evidence, or mark them «غير مُثبت». Add the «الخطة مقابل
   المنفَّذ» section from `out/verify.md`.
3. Optional (the user asks for a second check): `delegate_task` a reviewer with ONLY the card, `evidence/` and
   `report.md` paths, asking it to list findings not supported by the evidence.
4. `pii_render` → `report.final.md`; tell the user the path.
