# TH action gates — what is enforced locally (v1.2.0)

The gates run on the member's PC in the privacy plugin (`plugins/th-privacy-shield/gates.py`, Hermes
`pre_tool_call` hook), **after** tokens are restored and **before** the tool runs. They don't depend on the AI
engine obeying its instructions. Reading is never blocked.

## Rule
A call that would **change** something runs only when all of these hold:
1. there is an active task in this chat (`th_task create`);
2. the task mode is `edit` (a `read_only` task blocks every change);
3. the user typed `/approve` for the card **and** for the plan (the engine can't approve: `/approve` is a
   slash command handled locally, never by the model);
4. a plan step is in progress (`start_step`), and its `kind` allows that action.

Blocked calls return a short Arabic + English message to the engine, which must explain it to the user and
propose a plan change if the action is really needed.

## What is detected
| Class | Detected in | Allowed step kinds |
|---|---|---|
| `ilovepdf` | browser code mentioning ilovepdf.com, `#processTask`, `#pickfiles` | `ilovepdf` |
| `upload` | `setFileInputFiles`, `input[type=file]` | `platform_upload`, `drive_upload`, `ilovepdf` |
| `platform_save` | platform Livewire actions: `uploadFilesToGroup`, `uploadAttachments`, `addFilesToGroup`, `saveStep`, `addChecklistItem`, `deleteAttachment`, `wire:click` save/update/store/delete/…, `$wire.call/set`, `Livewire.find/first/all` | `platform_save`, `platform_upload` |
| `http_write` | `fetch`/XHR with `method: POST/PUT/PATCH/DELETE` | platform / Drive / iLovePDF changing kinds |
| `form_submit` | `.submit()`, `requestSubmit(` | platform / Drive / iLovePDF changing kinds |
| `drive_write` | Drive upload endpoint, Drive `PATCH`/`DELETE`/trash, `files.update/delete/create(` | `drive_upload` |
| `local_write` | `write_file` / `patch` outside `~/TH-Work`, `%LOCALAPPDATA%\TH-Legal`, Hermes cache, Temp | `write_local_copy`, `edit_original` |
| `local_destructive` | terminal `rm/del/mv/move/ren/rename/rmdir`, `Remove-Item`, `os.remove`, `shutil.move/rmtree`, `.unlink(`, `.rename(`, `.replace(` — unless the command is inside `TH-Work` | `edit_original` |
| `raw_input` | `click_at_xy`, `Input.dispatch*`, `Input.insertText`, `fill_input(`, browser click/type tools | blocked in `read_only` tasks only |

## Engine gate (separate, in the `llm_request` middleware)
Only Claude Opus ≥ 5.5 and ChatGPT Sol ≥ 5.6 (`policy.json`). For any other model the request is replaced by a
content-free one that only prints the Arabic block notice, so the engine receives **no** document text. The same
check covers auxiliary calls (compression, titles). Unknown model names are rejected.

## Task limits (in `tasks.py`)
* max **2 tasks per chat** (`policy.json` → `max_tasks_per_session`), one active at a time;
* when the context passes **50 %** (`handoff_context_ratio`), the session goes into handoff: no new tasks, a
  handoff file is written in the task folder and every reply ends with the «استئناف المهمة: …» line.

## Honest limits — what is NOT covered
* It's pattern matching on tool arguments, not a sandbox. Browser code written to hide its intent (e.g. building
  `"POST"` from pieces, `eval` of encoded strings) could get through. The instructions forbid this; the audit log
  (`%LOCALAPPDATA%\TH-Privacy\audit.jsonl` when `AUDIT_ON` exists) records tool calls for review.
* Clicking a save button with plain `element.click()` on a page other than the three sites is not classified.
  On the platform, saves go through Livewire calls, which are detected.
* Terminal programs other than the listed commands (e.g. a custom script that deletes files) are not inspected.
  `th` commands only read, except `th browser tidy` (closes the agent's own tabs).
* The user can always do anything themselves in the browser; the gates only govern the agent.
