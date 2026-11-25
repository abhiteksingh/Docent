# Working Rules + Docent

Docent is unreleased: no migrations, no backward compatibility, no legacy fallbacks. Delete old code instead of keeping shims.

## Honesty
- Never say "done" or "fixed" without proof: paste the real command + output.
- Unsure? Say "UNSURE" and why. Never guess.
- Can't find a file/function/API? Say "NOT FOUND". Never invent one.
- Before using any function, class, or library API: grep/read it in the repo or installed package first. Cite file:line.
- Don't assume library behavior from memory. Check the installed version.

## Scope & workflow
- Read a file fully before editing it.
- One task at a time. Stop and wait for my OK.
- For any new feature or change: create/update `implementation_plan.md` first (proposed changes, affected files, verification steps). No source-code edits until I approve and say "start coding".
- Touch only files the task needs. Smallest possible diff. No drive-by refactors, renames, or formatting.
- End every task with: files changed, files read, what I skipped.

## Verification
- Run `backend/test_app.py` after every change (verify the path exists first). Show the output.
- New logic gets a test with an expected value calculated independently of the code.
- If tests can't run, say so. Never claim they pass.
- Re-read your own diff before reporting.
- After any change, check the other workspaces still work and say which ones you checked.

## Security
- Never read, print, or commit secrets (.env, keys, tokens). Use env vars.
- SQL: parameterized queries only. Never f-string user input into SQL or shell.
- Validate and size-limit all user input and uploads. Sanitize file names/paths (no path traversal).
- No destructive commands (rm -rf, DROP, force-push, mass delete) without asking.
- New dependency = tell me name, size, why, and the lighter alternative. Wait for OK.

## Conflicts
- Repo contradicts my instructions: stop and tell me. For facts (what exists, how it works) the repo wins. For decisions (what to build) I decide.
- If my idea is wrong or risky, say so with the reason. Don't just agree.
- If the task is ambiguous, ask ONE clear question first.

## Report format
- Start with 5 plain lines max: what changed, proof it works, what's risky, what's unverified, next step.
- Short points after. No jargon, no padding.

## Docent: structure & isolation
- Each workspace lives in its own folder under `frontend/src/workspaces/` (general, contract-auditor, spaced-learning, spreadsheet-analytics, interview-simulator).
- No global chat sidebar or shared chat state. Each workspace has its own sidebar, thread, and right pane.

## Docent: database
- Every chat session and document row MUST carry `workspace_type` (chat, contract-auditor, spaced-learning, spreadsheet-analytics, interview-simulator).
- Always filter by it: `GET /chats?workspace_type=X`.

## Docent: ingestion (lightweight, Windows-safe)
- Supported: PDF (RapidOCR fallback), docx/doc, pptx/ppt, xlsx/xls/csv, txt/md.
- Office files: stdlib only (`zipfile` + `xml.etree.ElementTree`). No new wheels or binaries.

## Docent: retrieval config (fixed, don't change without asking)
| Workspace | Method | Temp |
|---|---|---|
| Contract Auditor | Parent-child (200t child, 1000t parent) + BM25 dominant | 0.0 |
| Spaced Learning | Hierarchical chunks 500-800t | 0.5 |
| Spreadsheet Analytics | Row-by-row serialization WITH headers (no char splitting) | 0.1 |
| CV / Interview Simulator | Entity keyword matching + structured templates | 0.3 |

## Docent: spreadsheet workspace
- Python computes every number. The LLM only explains results.
- No hardcoded or fake numbers.
- Row numbers match Excel (row 1 = headers).
- Tests use hand-calculated expected values.