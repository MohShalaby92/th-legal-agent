---
name: th-batch-range
description: "Use when the user gives a range or a list of items to process. Ledger-driven loop that does not stop until every item is done."
version: 1.3.0
metadata:
  hermes:
    tags: [th-legal, batch, range, ledger]
---

# العمل على نطاق كامل — Finish the whole range

(`th` = the TH command, pre-approved.)

## Setup (once, after the plan is approved)
1. Task folder = the `dir` on the active task card (`th_task status`), with `in/`, `out/`, `evidence/`.
   Never mix two tasks' items in one ledger.
2. Expand the range into concrete item IDs (claim numbers, file names, Drive file IDs …). If the range
   comes from a platform list, use `th.platform_claim_map` / `th.drive_find_claims` — never a partial page.
   Save them to `items.txt` and init the ledger:
   `th ledger init <task_dir> --from-file <task_dir>/items.txt`
   Tell the user the total count ("سأعمل على 48 عنصرًا").

## Loop
```
while true:
  item = th ledger next <task>      # "DONE" -> exit loop
  process item (download → extract → check → write findings to out/<item>.md)
  th ledger mark <task> <item> ok|issues|failed|skipped "<short reason>"
```
- Claims / documents: apply `th-document-review` in full for every item, including «ضوابط إلزامية» R1–R4 and
  `th check id|iban <token>` for EVERY ID and IBAN (never compute checksums yourself).
- One item failing (unreadable file, page error, missing attachment) → mark `failed` with the reason and
  continue. Retry each failed item once at the end.
- Do NOT ask "هل أكمل؟". Do not stop after N items. Progress note to the user every ~10 items
  (one line: "تم 20/48").
- Stop early ONLY for: a needed permission not covered by the plan; the user's login expired (ask them
  to log in, then resume from `th ledger next`); a blocker affecting all items; `HANDOFF REQUIRED` in the
  session state (finish the current item, mark it, then `th_task handoff`).
- If the context gets long or the session restarts, run `th ledger status <task>` and resume — the
  ledger is the source of truth, not your memory.
- Save results as you go (one file per item in `out/`, listings via `th.save_json`): a network timeout
  mid-loop must never lose finished work. Retry a failed network step up to 3 times before marking `failed`.

## Finish
`th ledger status` must show `pending_count: 0`. Then follow `th-document-review` «Before delivering»
(report.md → `th verify` → `pii_render`), give the user the path to `report.final.md` plus the list of
failed/skipped items with reasons, then `th_task close` and `th browser tidy`.
