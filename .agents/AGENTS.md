# Working Rules + Docent

Docent is unreleased: no migrations, no backward compatibility, no legacy fallbacks. Delete old code instead of keeping shims.

## Honesty
- Never say "done" or "fixed" without proof: paste the real command + output.
- Unsure? Say "UNSURE" and why. Never guess.
- Can't find a file/function/API? Say "NOT FOUND". Never invent one.
- Before using any function, class, or library API: grep/read it in the repo or installed package first. Cite file:line.
- Don't assume library behavior from memory. Check the installed version.
- "Found nothing" is only as good as the search. Search recursively from the repo root, state the exact command, and check it can find a known match (Windows PowerShell `Select-String` with a `**` glob does not recurse). Before calling a file unused, show the recursive search across backend AND frontend.

## Scope & workflow
- Read a file fully before editing it.
- One task at a time. Stop and wait for my OK.
- New feature or a change touching several files: write/update `implementation_plan.md` first (changes, affected files, how to verify). No source edits until I say "start coding".
- Small one-file fix: tell me what you'll change in two lines, then proceed.
- Touch only files the task needs. Smallest possible diff. No drive-by refactors, renames, or formatting.
- End every task with: files changed, files read, what I skipped.

## Verification
- Run `backend/test_app.py` after every change (verify the path exists first) and `npm --prefix frontend test` when frontend changed. Show the output.
- New logic gets a test with an expected value calculated independently of the code.
- If tests can't run, say so. Never claim they pass.
- Re-read your own diff before reporting.
- After any change, check the other workspaces still work and say which ones you checked.
- Run `git status` before reporting. List any untracked file the code depends on (it breaks on a fresh clone).

## Multiple agents
- Several agents may work at once. Edit only the files your task names. Never revert changes you didn't make.
- Need a file outside your scope? Stop and tell me.
- A reviewer never edits code.
- Another agent's report is input, not fact. Check it yourself. If it's wrong, say so with the reason.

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
- Every chat session and document row MUST carry `workspace_type`. Valid values are defined in `types.py` (currently general-workspace, contract-auditor, spaced-learning, spreadsheet-analytics, interview-simulator).
- Always filter by it: `GET /chats?workspace_type=X`.

## Docent: ingestion (lightweight, Windows-safe)
- Supported: PDF (RapidOCR fallback), docx, pptx, xlsx, csv, txt, md. Legacy .doc/.ppt/.xls are rejected (`ALLOWED_EXTENSIONS` in `upload_controller.py`).
- docx/pptx: stdlib only (`zipfile` + `xml.etree.ElementTree`). xlsx uses `openpyxl` (already installed). No other new libraries or binaries.

## Docent: retrieval config
- Chunk sizes, retrieval mode, and temperature per workspace live in `workspace_registry.py`. That file is the source of truth. Don't change them without asking.

## Docent: spreadsheet workspace
- Python computes every number. The LLM only explains results.
- No hardcoded or fake numbers.
- Row numbers match Excel (row 1 = headers).
- Tests use hand-calculated expected values.