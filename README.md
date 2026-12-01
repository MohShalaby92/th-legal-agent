# TH Legal Review Agent (مساعد فريق التدقيق)

A shareable **Hermes profile distribution**. Each team member installs it on their own PC, signs in with
their own AI engine, and uses it independently. You (the team lead) maintain this repo; members pull updates.

## What's inside
| Path | Purpose |
|---|---|
| `SOUL.md` | Agent persona & standing rules (Arabic, permission-first, privacy, finish ranges) |
| `config.yaml` | Privacy-hardened defaults (manual approvals, no title/background side-calls, no vision tools, visible browser) |
| `plugins/th-privacy-shield/` | On-device PII masking + Saudi ID/IBAN/phone/address validation + local unmasking |
| `skills/th-legal/*` | Workflows: session start, document review, missing data, range runner, platform map, Drive, iLovePDF, local extraction |
| `docs/` | Install guide page (Arabic) + `TH-Legal-Setup.cmd` — publish this folder |
| `install/TH-Legal-Setup.cmd` | One-click member installer/updater (double-click; keep `docs/` copy identical) |
| `tests/` | Synthetic-data tests + fake-LLM end-to-end privacy test |

## How the privacy shield works
1. Every tool result is masked as it enters the conversation (`transform_tool_result`).
2. The entire outbound LLM request is masked again right before it leaves the PC (`llm_request`
   middleware) — system prompt, user messages, tool results, tool args. Images/PDF/file parts are stripped.
   If masking ever errors, all text is replaced with a block notice (fail-closed).
3. Tokens inside arguments of *local* tools (browser, terminal, files) are swapped back to real values
   (`tool_request` middleware), so the agent can fill forms/edit files without seeing the data.
4. Vault of real values: `%LOCALAPPDATA%\hermes\profiles\th-legal\local\th-privacy\vault.bin`, DPAPI-encrypted.

Detected: Saudi NID / Iqama (with checksum), 700-unified, CR, IBAN (mod-97 + bank code), phones, e-mail,
passport, national address parts, long numbers (deed/case/contract with context), names (labels such as
المدعي:/السيد/المواطن/تم الرفع بواسطة, "بن/بنت" chains, a given-name lexicon `names_ar.txt`, and every
spelling variant of names already seen).

**Known limits (be honest with the team):** a name with no label, no "بن" chain and a first name missing
from `names_ar.txt` can slip through → add names to `names_ar.txt` (team-wide) or `/pii-name` (personal).
User-typed chat text is masked for the main model, but if Hermes compresses a very long conversation, the
compression call sees the history; tool results there are already masked, raw user-typed text is not —
so members must not paste personal data into chat. iLovePDF uploads leave the PC by policy.

## Run the tests
```
python tests/test_masker.py
python tests/test_plugin.py
python tests/test_tasks.py
python tests/test_tools.py
```

## Task boundaries and engine gate (v1.2.0)
- `plugins/th-privacy-shield/policy.json`: approved engines (Claude Opus ≥ 5.5, ChatGPT Sol ≥ 5.6; to approve a
  newer family add an entry), `max_tasks_per_session` (2), `handoff_context_ratio` (0.5).
- `tasks.py`: task cards / plans on disk (`~/TH-Work/<date>_<Mn>_<slug>/task.json`), approved only by the user
  (`/agree`), state injected every turn, task header + handoff notice on every reply.
- `gates.py`: changing actions only inside an approved plan step of the right kind — coverage in `docs/GATES.md`.
- `th find`, `th verify`, `th session-log`, `th browser tidy`: file search, report-vs-evidence check, real
  masked transcript, closing the agent's tabs.

## Accuracy fixes and split engine policy (v1.3.0)
- `th extract`: PDF text quality is judged after NFKC (presentation-form Arabic counts as text); OCR runs only on pages
  without a usable text layer and never replaces a richer text layer.
- `th check id|iban <value-or-token>`: deterministic Saudi ID/Iqama checksum and IBAN (SA prefix, length, mod-97, bank);
  prints only `ok`/`BAD:<reason>`. Skills require it instead of model-computed checksums.
- `th verify`: searches `evidence/**` recursively and masks quotes with the same masker before comparing.
- Masker: RTL-reversed / prefix-less IBAN digit runs are tokenised (same token for the same account; `BAD:no-prefix`
  when "SA" is missing); ordinary words listed in `common_words_ar.txt` are never tagged as names.
- Skills: «» for verbatim text only; OCR-only differences → «غير مقروء — يُتحقق بصريًا»; the ID number decides identity;
  an IBAN letter with a different/invalid holder ID does not prove the creditor's ownership.
- `policy.json`: Claude Sonnet ≥ 5.5 approved for ROUTINE tasks (`routine_only`); cards carry `task_type`
  routine|complex and the state block advises switching to Opus for complex work (see `docs/GATES.md`).
End-to-end (no real AI, no network): start `python tests/fake_llm.py <log.jsonl> <out.txt>`, point a test
profile at `http://127.0.0.1:8765/v1` (`model.provider custom`), send a message with synthetic PII and
check the log contains no raw values.

## Publishing (live)
- Repo (public — contains no client data or secrets): https://github.com/MohShalaby92/th-legal-agent.
  Members need no GitHub account. Never commit real documents or credentials here.
- Install guide: https://th-legal-guide.pages.dev (Cloudflare Pages project `th-legal-guide`, direct upload).
  Redeploy after changing `docs/`:
  `npx wrangler pages deploy docs --project-name th-legal-guide --branch master`
- Keep `install/TH-Legal-Setup.cmd` and `docs/TH-Legal-Setup.cmd` identical (UTF-8 *without* BOM, CRLF).
  It is a cmd/PowerShell polyglot: installs Hermes (+desktop) if missing, installs/updates the profile,
  sets it as the default profile and opens the app. Test mode without dialogs: `set TH_SETUP_TEST=1`.

## Releasing updates
Edit skills/SOUL/plugin → run tests → bump `version` in `distribution.yaml` → commit → `git tag vX.Y.Z` →
push with tags. Members just double-click the installer again (their engine choice and memory stay).
New `config.yaml` defaults are NOT pulled automatically (member settings are preserved).
