---
name: th-document-review
description: "Use when checking, proofreading or revising legal documents against the task rules. Evidence-backed findings report in Arabic, verified before delivery."
version: 1.2.0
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
3. Scanned pages are OCR'd locally; OCR values are «مقروء آليًا — يُرجى التحقق».
4. Check, in this order:
   - **Task rules M1-R1…** (always first; they override the defaults below).
   - **Personal data validity** from token status: any `BAD:` → error (e.g. `1251038137` =
     رقم هوية غير صحيح). `~X` → likely typo of X; `≈X` → same name, different spelling; `⊂X` → name
     shortened; `parts=N` for name length.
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
- القاعدة = the rule id from the card (M1-R2). Don't invent rule ids.
- Severity: `حرج` (wrong ID/IBAN/name/amount, missing signature), `متوسط` (inconsistency, wrong date),
  `طفيف` (spelling, style). Never invent page numbers; use «—» if unknown.

## Revising documents (only in an `edit` task with an approved step of kind write_local_copy / edit_original)
- .docx: edit a COPY (`out/<name>.revised.docx`) with python-docx; keep formatting; list every change in the
  report. Write tokens where personal data goes; then `pii_render` the copy for the real-value file.
- PDF: iLovePDF (`th-ilovepdf`) needs an approved step of kind `ilovepdf`.
- After editing, re-extract the edited file and re-check it. Report «تم التحقق بعد التعديل».

## Before delivering — verify
1. Merge `out/*.md` into `<task_dir>/report.md` (tokens): summary first (documents checked / with errors /
   critical count), then the table, then items not processed and why, then «الإجراءات المطلوبة» for read-only tasks.
2. `th verify "<task_dir>"` → every «quote» is checked against `evidence/`, rule ids against the card, plan
   against done steps. Fix wrong quotes from the evidence, or mark them «غير مُثبت». Add the «الخطة مقابل
   المنفَّذ» section from `out/verify.md`.
3. Optional (the user asks for a second check): `delegate_task` a reviewer with ONLY the card, `evidence/` and
   `report.md` paths, asking it to list findings not supported by the evidence.
4. `pii_render` → `report.final.md`; tell the user the path.
