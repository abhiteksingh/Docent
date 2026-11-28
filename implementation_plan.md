# Implementation Plan: Audit Remediation & Hardening

## Active Phase: Phase 0 (Security & Data-Loss Fixes)

### Item 1: SEC-02 - Background Task DB Session Lifecycle (COMPLETED)
- Status: Fixed & committed (`073f5ca`).
- Verified: `bg_process_pdf` creates its own independent async session context.

### Item 2: SEC-01 - Zip-Bomb Protection in DOCX / PPTX / XLSX (COMPLETED)
- Status: Fixed & committed (`a99a8c6`).
- Verified: Directory metadata validation (50 MB unpacked cap, 20 MB entry cap, 100:1 ratio) rejects zip bombs across DOCX, PPTX, and XLSX with HTTP 400.

### Item 3: Prompt-Injection Breakout Defense (COMPLETED)
- Status: Fixed & committed (`4a107c7`).
- Verified: Delimiter tags (`</document_context>`) inside untrusted document text are neutralized to character entities (`&lt;/document_context&gt;`).

### Item 4: REL-04 & Stuck Jobs - Orphan Vector Cleanup & Startup Reconciliation (COMPLETED)
- Status: Fixed & committed (`6092dff` & `2c7c0a6`).
- Verified: Purged Pinecone namespaces during failure handling and startup reconciliation sweep; guarded `delete_index` defensively against uninitialized indices.

### Item 5: SEC-04 - Remove Hardcoded Live Supabase Fallback Credentials (COMPLETED)
- Status: Fixed & committed (`7ac9239`).
- Verified: Removed live URL and anon key from `frontend/src/supabase.js` and `backend/app/config/settings.py`. Zero traces of `scdjadzpripubvwjhobg` remain in repository.

### Item 6: OPS-01 - Dependency Pinning & Free-Tier RAM Guard in `requirements.txt` (COMPLETED)
- Status: Fixed & committed (`0fbb723`).
- Verified: All 25 production dependencies pinned to exact verified versions in `requirements.txt`; enforced `opencv-python-headless`.

## Active Phase: Phase 1 (Performance & Reliability)

### Item 7: PERF-02 - Offload Synchronous BM25 Regex Tokenization to Threadpool (COMPLETED)
- Status: Fixed & committed (`e98b91d`).
- Verified: `SimpleBM25` tokenization and Robertson-Spärck Jones scoring offloaded to worker threads via `run_in_threadpool`; unblocked event loop verified.

### Item 8: PERF-01 - Mega-Column Database Serialization Over-Fetching & Parser Threadpool Offloading (COMPLETED)
- Status: Fixed & committed (`794d2ba`).
- Verified: Heavy columns (`raw_text`, `chunks_json`, `table_data_json`) deferred with `raiseload=True`; gzip level 6 compression with LargeBinary storage; duplication removed (NULL for unneeded workspaces); 20MB file cap & 20 docs/user cap enforced; non-PDF parsers wrapped in `run_in_threadpool`.

### Item 9: SEC-03 - Parse-Based Upload Validation & Safe Storage Hardening (COMPLETED)
- Status: Fixed & verified.
- Verified: `fitz` PDF validation, `zipfile` OpenXML structure & zip-bomb check, UTF-8/UTF-16 BOM decode, streaming 1 MB chunk 20 MB cap, safe UUID storage in `storage/uploads`, and `/download/{file_uuid}` safe headers passed all 18 test groups in `backend/test_app.py`.

### Item 10: REL-02 & REL-03 - ATS Form-Feed Warning & Seniority Collision Hardening (COMPLETED)
- Status: Fixed & committed (`7af7d4d`).
- Verified: Form-feed `\x0c` excluded from control-character regex while preserving alarms for `\x00` and `\x07`; `classify_seniority_tier` word boundaries and negative lookaheads fixed `VPC`, `MVP`, `ahead of schedule`, `Senior Secondary`, `Principal Component Analysis`, `leadership`, and `misleading`. All 18 test groups passing.

### Item 11: OPS-03 - Liveness and Readiness Probes (`GET /health`, `GET /ready`) (COMPLETED)
- Status: Fixed & verified (`2648b8b`).
- Verified: `GET /health` returns HTTP 200 with `{"status": "ok", "app": "docent"}`; `GET /ready` returns HTTP 200 with `{"status": "ready", "database": "connected"}` on DB success and HTTP 503 on simulated DB failure. All tests pass in `backend/test_app.py`.

### Item 12: ARCH-01 - Remove LangGraph 1-Node Pass-Through Wrapper (COMPLETED)
- Status: Fixed & committed (`cb2e38e`).
- Verified: Deleted `langgraph` import and `StateGraph` assembly; direct `chat_node` call replaces `chat_workflow.ainvoke`; `langgraph` removed from `requirements.txt` and `README.md`; all 18 test groups in `backend/test_app.py` passed across all 5 workspaces; verified clean direct execution in a fresh virtual environment.

### Item 13: ARCH-02 - Eliminate Workspace Abstraction Leaks (COMPLETED)
- Status: Fixed & committed (`917a08d`).
- Verified: Standardized `on_upload` signatures across all 5 workspaces, removed `inspect.signature` from `upload_controller.py`, and decoupled `chat_controller.py` by dispatching deletion to `await ws_handler.on_delete(req.chat_id)`. All 18 test groups in `backend/test_app.py` passed successfully.

### Item 14: SEC-06 - XML Entity Expansion & DTD Injection Defense in Office Documents (COMPLETED)
- **Status**: Fixed & verified (`304a877`).
- **Note**: Defense in depth. Python's bundled Expat already limits entity amplification, but OpenXML forbids DTDs, so we reject them outright.
- **Verified**: Streaming 64 KB scan with 17-byte tail overlap in `validate_zip_archive()` rejects ASCII and UTF-16 LE/BE `<!DOCTYPE` / `<!ENTITY` signatures across `.xml` and `.rels` entries while enforcing size caps. All 5 SEC-06 tests and all 18 test groups in `backend/test_app.py` passed.

### Item 15: OPS-04 - Frontend Verification & Build Audit (COMPLETED)
- **Status**: Audited.
- **Verified**:
  - `npm --prefix frontend test` (`vitest run`): 4/4 files, 27/27 tests passed.
  - `npm --prefix frontend run build` (`vite build`): built cleanly in 402ms (`dist/assets/index-BbNpufvA.js` 729.67 kB).
  - `npm --prefix frontend run lint` (`eslint .`): fixed 61 errors & 9 warnings in follow-up; now 0 errors, 0 warnings.
  - `backend/tests/test_phase_3.py`: failed on stale `sqlite+aiosqlite:///:memory:` setup (`no such table: chats`), superseded by `backend/test_app.py`.

### Item 16: ANALYTICS-01 & UI-01 - Spreadsheet Analytics & MessageBubble Fixes (COMPLETED)
- **Status**: Fixed & verified (uncommitted).
- **Verified**:
  - `total_outliers` (`65` across 4 columns) and `Showing 20 of 65` header from unified source.
  - Histogram bins clipped to IQR upper fence (`Q3 + 1.5 * IQR`) with hidden-values note; unclipped totals preserved.
  - Added Spearman rank correlation (`spearman_r`), `"Outlier Skew"` warning (`|r - ρ| > 0.3`), separated `DERIVED / CALCULATED COLUMNS`, `"NONE"` label (`|r| < 0.05`), Scenario Manager note, and `MessageBubble` `max-w-full min-w-0` + `[overflow-wrap:anywhere]`.
  - `npm --prefix frontend run lint` (0 errors), `npm --prefix frontend test` (27/27), `npm --prefix frontend run build`, and `backend/test_app.py` (including `docent_sales_test.xlsx` assertions) all passed.

## Active Phase: Phase 2 (Cross-Workspace Hardening & UX Resilience)

### Item 16b: SEC-05 - Frontend Dependency Vulnerabilities (COMPLETED)
- **Status**: Fixed & verified.
- **Verified**: `npm --prefix frontend audit fix` updated `frontend/package-lock.json` (13 added, 1 removed, 28 changed, 245 audited) -> `found 0 vulnerabilities`. `npm --prefix frontend run lint` (0 errors), `npm --prefix frontend test` (27/27 passed), and `npm --prefix frontend run build` (built in 405ms) all passed.

### Item 17: UX-01 - Render Missing Error Banners Across All Workspaces (COMPLETED)
- **Status**: Fixed & verified.
- **Verified**: Restored `[error, setError]` and rendered dismissible `{error && ...}` banners in `ContractAuditorWorkspace.jsx`, `SpacedLearningWorkspace.jsx`, and `SpreadsheetAnalyticsWorkspace.jsx`. `npm --prefix frontend run lint` (0 errors), `npm --prefix frontend test` (28/28), and `npm --prefix frontend run build` all passed.

### Item 18: AUTH-01 & UPLOAD-01 - Global 401/Timeout Handling & Safe Upload Errors (COMPLETED)
- **Status**: Fixed & verified.
- **Verified**: Added `AbortController` timeouts + `docent:unauthorized` 401 listener in `api.js`, `stream.js`, and `AuthContext.jsx`; added `parseErrorDetail`, `formatDropRejectionError`, `maxSize` 20 MB, and `onDropRejected` across all 5 workspaces; `npm --prefix frontend run lint` (0 errors), `npm --prefix frontend test` (32/32), and `npm --prefix frontend run build` all passed.

### Item 19: UX-02 - Complete Per-Chat State Reset on Chat Switch (COMPLETED)
- **Status**: Fixed & verified.
- **Verified**: Reset `question`, `jobDescription` (`InterviewSimulator`), `isExportOpen`/`selectedRadarAxis` (`ContractAuditor`), `retrievalModalOpen`/`selectedCardTopic`/`examDate` (`SpacedLearning`), and `pinModalOpen`/`pinScenarioName`/`canvasMode` (`SpreadsheetAnalytics`) inside `if (chatId !== prevChatId)`. `npm --prefix frontend run lint` (0 errors), `npm --prefix frontend test` (34/34), and `npm --prefix frontend run build` all passed.

### Item 20: REL-05 - Sentence-Aware Chunking Separators (COMPLETED)
- **Status**: Fixed & verified.
- **Verified**: Updated `split_parent_child_by_page` in `backend/app/services/parser_service.py` with `separators=["\n\n", "\n", ". ", "? ", "! ", " ", ""]` and `keep_separator="end"`, and verified via `test_sentence_aware_chunking_unit` in `backend/test_app.py`.
- **Rejected**: `sort=True` (interleaves columns on a synthetic two-column PDF; real PDFs untested).

### Item 21: UX-03 - Long-Token Wrapping in CitationDrawer & Workspace Cards (COMPLETED)
- **Status**: Fixed & verified (code-level; live browser rendering unverified).
- **Verified**: Added `[overflow-wrap:anywhere]` and `min-w-0` on flex children in `CitationDrawer.jsx`, `EntityExtractorClipboard.jsx`, `SpacedLearningWorkspace.jsx`, `ContractAuditorWorkspace.jsx`, `InterviewSimulatorWorkspace.jsx`, and `SpreadsheetAnalyticsWorkspace.jsx`, plus `truncate min-w-0` on header chat titles in `GeneralWorkspace.jsx` and `SpacedLearningWorkspace.jsx` (keeping `overflow-x-auto` on formula blocks). `npm --prefix frontend run lint` (0 errors), `npm --prefix frontend test -- --run` (36/36), and `npm --prefix frontend run build` all passed.

### Item 22: SEC-07 - CORS Tightening & Security Headers (COMPLETED)
- **Status**: Fixed & verified.
- **Verified**: Restricted `CORSMiddleware` to `allow_methods=["GET", "POST", "DELETE", "OPTIONS"]` and `allow_headers=["Authorization", "Content-Type", "Accept"]`, and added `add_security_headers` HTTP middleware (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`) in `backend/app/main.py`. `backend/test_app.py` (including `/health`, `OPTIONS`, `401`, and `/chat/stream`), `npm --prefix frontend run lint`, `npm test`, and `npm run build` all passed.

### Item 23: REL-01 - Per-Chat Lock Cleanup on Delete (COMPLETED)
- **Status**: Fixed & verified.
- **Verified**: Added `release_chat_lock(chat_id)` in `backend/app/database/locks.py` under `_GLOBAL_LOCK`, called it in `chat_delete` (`chat_controller.py`) and `cleanup_expired_chats` (`chat_repository.py`), and verified in `backend/test_app.py`.




## Overview & Execution Order
Refine the Interview Simulator (`interview-simulator`) based on live testing and deep code review of ATS, seniority classification, verbal hedging, prompt security, and UI interactions.
Execution order strictly follows: **ats.py -> schemas/audit -> backend wiring -> frontend -> tests**.
All Python-only metrics and heuristics run at 0 LLM tokens.

---

## 1. ATS, Seniority & Verbal Hedging Engine (`backend/app/workspaces/interview_simulator/ats.py`)

### A. Section Detection & ATS Structure (`check_ats_structure`)
1. **Line-based Heading Detection (`is_heading_line`)**:
   - A line qualifies as a section heading only if:
     - Word count is short (<= 5 words).
     - Meets casing/punctuation rules: uppercase (`line.isupper()`), title-case (`line.istitle()`), markdown header prefix (`#`, `##`), or ends with an optional colon `:`.
     - Matches section category keywords (synonyms).
   - Never match section titles against paragraph body text or bullet items.
2. **Required vs. Optional Sections**:
   - Required (scored):
     1. `Contact Information`
     2. `Professional Summary / Profile`
     3. `Work Experience`
     4. `Education`
     5. `Technical Skills`
     6. `Projects / Publications`
   - Optional (reported, not penalized):
     - `Certifications` (stored in `certifications_found: List[str]`).
3. **Strict Contact Parsing**:
   - Present only if:
     - Real email regex: `\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b`
     - OR real phone regex (7+ digits with common separators): `(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}|\b\d{10,12}\b|\b\d{3,5}[-.\s]\d{6,8}\b`
   - LinkedIn and GitHub profile URLs detected and reported as extra links.
4. **Scoring Breakdown (100 pts total)**:
   - Required sections: 70 pts (`int((found_required / len(REQUIRED_SECTIONS)) * 70)`).
   - Real metrics: 20 pts (requires >= 3 real metrics OR >= 30% of bullets containing metrics).
   - Formatting: 10 pts base (deduct 5 pts if `encoding_warning`, deduct 5 pts if `non_linear_warning`).
5. **Contextual Metric Extraction**:
   - Extract bullet lines strictly under Experience and Projects sections.
   - Exclude non-metric numbers:
     - Years: `\b(19\d\d|20[0-4]\d)\b`
     - Phone numbers and emails
     - GPA / CGPA: `\b[0-4]\.\d{1,2}\b` or `\b[0-9]\.\d{1,2}\s*/\s*10\b`
     - Date patterns: `\b\d{1,2}/\d{1,2}/\d{2,4}\b`
   - Valid metrics:
     - Numbers with suffix: `%`, `x`, `ms`, `s`, `k`, `m`, `b`, `gb`, `tb`, `mb`, `kb`
     - Currency: `$`, `₹`, `€`, `£`
     - Numbers followed by unit nouns: `users`, `requests`, `engineers`, `clients`, `projects`, `queries`, `transactions`, `tps`, `qps`, `endpoints`, `nodes`, `servers`, `instances`.
   - Return `metrics_found` (int) and `bullets_with_metrics` (float 0.0 to 1.0).
6. **Encoding Warning Fix**:
   - Strip `\x0c` (PDF form-feed used by PyMuPDF between pages), `\t`, `\n`, `\r` before running control character check.
   - Flag control chars `[\x00-\x08\x0b\x0e-\x1f]`, Unicode private-use area `\uE000-\uF8FF`, and replacement char `\ufffd`.
7. **Non-linear Warning Fix**:
   - Line-by-line check using `[ \t]` (never `\s` which includes newlines).
   - Flag `non_linear_warning = True` only if at least 3 lines contain 2+ gaps of 3+ spaces/tabs.
   - Normal single-column PDFs must return `False`.
8. **Dynamic Recommendation Text**:
   - Explicitly list missing section names and metric recommendations based on audit findings.

### B. Seniority Classification (`classify_seniority_tier`)
1. **Experience Section Date Parsing**:
   - Parse dated roles strictly within the Work Experience section.
   - Support formats: `Jan 2018 - Present`, `03/2019 - 08/2022`, `2018 - 2021`, `July 2020 to Aug 2023`.
   - Merge overlapping date intervals (interval union) to avoid double-counting concurrent roles.
   - Compute total non-overlapping calendar years.
   - Ignore claims in Summary, Skills, or Education like "5+ years" or "expert".
2. **Job Title Matching & False Positive Guards**:
   - Match title keywords only on job-title lines using word-boundary regex.
   - Negative lookahead/exclusion rules to strictly reject:
     - `"ahead of"` (not "head of")
     - `"VPC"` / `"MVP"` (not "vp")
     - `"Devpost"` (not "post")
     - `"principal component"` (PCA in ML, not "principal")
     - `"architecture"` / `"architected"` (not "architect")
     - `"Senior Secondary"` (high school standard, not "senior")
     - `"leader"` / `"leading"` (not "lead")
3. **Exact Seniority Tiers**:
   - `"Fresher / Intern"`: < 1 year experience or only internship titles.
   - `"Junior"`: 1 to 3 years experience.
   - `"Mid-Level"`: 3 to 6 years experience.
   - `"Senior"`: 6+ years experience (or Senior title with >= 4 years).
   - `"Executive / Principal"`: Executive title (Director, VP, Chief, Head of, Principal, CTO, CIO, Founder) AND 10+ years of dated experience.
4. **Experience Mismatch Red Flag**:
   - If claimed years in resume text exceed dated experience by > 1.5 years, generate a `RedFlagItem`.

### C. Verbal Hedging Engine (`calculate_confidence_ratio` & `is_scorable`)
1. **Hedging Regex**:
   - Exclude `"like"`.
   - Add regex variants: `\b(?:um+|uh+|er|hmm+|i mean|or something|not sure|maybe|probably|i think|sort of|kind of|perhaps|i guess|basically|actually|honestly|you know)\b`.
2. **Return Type & Scaling**:
   - `calculate_confidence_ratio` returns float `0.2` to `1.0`.
   - Scale to `0-100` integer only during post-processing serialization.
3. **Scorable Answer Check (`is_scorable`)**:
   - Return `False` for empty, whitespace-only, or `< 8` words.
   - When not scorable, do not append a round to `scores_history` (do not score as 100 or dummy 80s).

---

## 2. Schemas & Prompt Engineering (`schemas.py` & `prompts.py`)

### A. Pydantic Schemas (`schemas.py`)
1. Add `RedFlagItem`:
   ```python
   class RedFlagItem(BaseModel):
       model_config = ConfigDict(extra="ignore")
       claim: str
       issue: str
       severity: str = "CRITICAL"  # "CRITICAL" | "MINOR"
   ```
2. Update `CVAnalysisSchema`:
   - Add `red_flags: List[RedFlagItem] = Field(default_factory=list)`.
3. Update `ATSChecklist`:
   - Add `bullets_with_metrics: float = 0.0`.
   - Add `certifications_found: List[str] = Field(default_factory=list)`.

### B. Security Delimiters & Interview Prompts (`prompts.py`)
1. `INITIAL_CV_AUDIT_PROMPT`:
   - Retain `<document_context is_untrusted="true">` wrapper.
   - Direct model to extract `red_flags` for unevidenced 100% claims, intern leadership over large teams, and timeline contradictions.
   - Enforce: A claim in `red_flags` must NEVER appear in `strengths`. Strengths must require concrete metrics or named tech.
   - Vague claims: flag unquantified assertions and weak phrasing.
2. `DETECTIVE_PROMPT`:
   - Challenge candidate by probing weakest claims from `red_flags` and `vague_claims` first.
   - Plain text only (no bold, no markdown tables, no headers).
   - One focused question per turn.
   - Forbid spelling out "Situation, Task, Action, Result" or lecturing about STAR.

---

## 3. Backend Wiring & Pre-Pass Logic (`backend/app/workspaces/interview_simulator/__init__.py`)

### A. Deterministic Python Pre-Pass on Upload (`on_upload`)
1. Pre-check for timeline overlaps and claimed years mismatches.
2. Pre-check for unused "expert" skills (skills listed as expert that have 0 occurrences in experience bullets).
3. Vague claims regex pre-pass:
   - Identify bullets containing weak verbs: `various`, `many`, `significantly`, `responsible for`, `helped`, `worked on`, `large number of`, `fast and scalable`, `grow`, `assisted with`.
4. LLM Audit Execution:
   - Format `INITIAL_CV_AUDIT_PROMPT` with truncated text (~10,000 chars).
   - 1 retry on JSON decode failure.
   - Post-filter: Remove any LLM strength that overlaps with a red-flagged claim.
   - Merge Python vague claims with LLM vague claims (deduplicated, max 6 items).
   - In `star_targets`, if a target touches a red-flagged or vague claim, ensure `coaching_tip` advises how to defend and clarify it with metrics.
   - Fallback: On LLM timeout/failure, return Python-only metrics (`audit_status: "failed"` / `"ok"`). `on_upload` **never raises**.

### B. Chat Post-Processing (`post_process_chat`)
1. Call `is_scorable(question)`. If `False`, skip updating `scores_history`.
2. If scorable:
   - Compute `calculate_confidence_ratio(question)`.
   - Record round metrics with integer `scaled_confidence = int(confidence_ratio * 100)`.

---

## 4. Frontend Hardening (`InterviewSimulatorWorkspace.jsx` & `InterviewSimulatorSideBar.jsx`)

### A. Sidebar Updates (`InterviewSimulatorSideBar.jsx`)
1. Rename section header "MOCK ROUNDS" to "INTERVIEW SESSIONS". Never display filename as a round.
2. Display detected required sections vs. missing sections with clean badges.
3. Update seniority badge mapping to match exact tiers: `"Fresher / Intern"`, `"Junior"`, `"Mid-Level"`, `"Senior"`, `"Executive / Principal"`.

### B. Workspace Updates (`InterviewSimulatorWorkspace.jsx`)
1. Briefcase icon red dot: Clear red dot once user clicks the briefcase button (`hasViewedCV` state).
2. Rename drawer header from "CV DECK ANALYSIS & GAPS" to "CV ANALYSIS & GAPS".
3. Add `RED FLAGS` section inside the CV Analysis panel with `(cvAnalysis.red_flags || []).map(...)` defensive guards.
4. Competencies panel empty state:
   - When `(scoresHistory || []).length === 0`, display:
     `"No rounds yet. Reply to a mock interview question to see scores here."`
5. Rename chart label to `"Verbal Hedging"` (was "Confidence").
6. Quick-action prompt chips:
   - Clicking `"Analyze resume strengths & qualification gaps"` opens CV panel (`setActivePanel("cv")`) with 0 LLM tokens.
   - Clicking `"Evaluate my profile using the STAR framework"` opens STAR panel (`setActivePanel("star")`) with 0 LLM tokens.
7. Empty chat message customization:
   - Pass `emptyTitle="Mock interview is ready"` and `emptySubtitle="Reply to mock questions or pick a prep chip below."` to `MessageList`.
8. In `MessageList.jsx`, accept optional `emptyTitle` and `emptySubtitle` props with defaults so other workspaces are untouched.

---

## 5. Verification & Regression Tests (`backend/test_app.py`, `InterviewSimulator.test.jsx`)

### A. Backend Test Cases (`backend/test_app.py`)
1. **Seniority Tier Tests**:
   - Resume with internship only -> `"Fresher / Intern"`.
   - Resume with `"ahead of schedule"`, `"VPC"`, `"principal component analysis"`, `"Senior Secondary"` -> strictly NOT Senior or Executive.
   - Resume with 8 years dated experience -> `"Senior"`.
2. **ATS Compliance Tests**:
   - Resume lacking summary loses points; Summary listed in `missing_sections`.
   - "Delivered 12 projects" in body text without a Projects heading -> Projects flagged as missing.
   - Phone and year numbers give 0 metric count.
   - PDF form-feed `\x0c` -> `encoding_warning == False`.
   - Single-column standard text -> `non_linear_warning == False`.
3. **Hedging Tests**:
   - `"I summarized the document numbers."` -> `1.0` (100).
   - `"umm uhh I mean maybe"` -> penalized (< 0.6).
   - `"hello"` (1 word) -> `is_scorable == False`.
4. **Security & Audit Tests**:
   - Prompt injection CV -> parsed safely as untrusted data.
   - Red flag claims never appear in strengths list.
   - Malformed LLM JSON handled gracefully without raising.

### B. Frontend Test Cases (`InterviewSimulator.test.jsx`)
1. Test rendering with empty/partial `cvAnalysis` and `atsChecklist`.
2. Test clicking chips opens panels without network calls.
3. Test empty state for Competencies panel.

### C. Build & Cross-Workspace Verification
1. Run `backend\venv\Scripts\python.exe backend/test_app.py` -> verify all integration tests pass.
2. Run `npm test` in `frontend/` -> verify all test files pass.
3. Run `npm run build` in `frontend/` -> verify clean production bundle.
4. Verify other 4 workspaces (`general`, `contract-auditor`, `spaced-learning`, `spreadsheet-analytics`) remain untouched and operational.

---

## Affected Files
1. `backend/app/workspaces/interview_simulator/ats.py` (Step 1)
2. `backend/app/workspaces/interview_simulator/schemas.py` (Step 2)
3. `backend/app/workspaces/interview_simulator/prompts.py` (Step 2)
4. `backend/app/workspaces/interview_simulator/__init__.py` (Step 3)
5. `frontend/src/workspaces/interview-simulator/InterviewSimulatorSideBar.jsx` (Step 4)
6. `frontend/src/workspaces/interview-simulator/InterviewSimulatorWorkspace.jsx` (Step 4)
7. `frontend/src/components/MessageList.jsx` (Step 4)
8. `backend/test_app.py` (Step 5)
9. `frontend/src/workspaces/interview-simulator/__tests__/InterviewSimulator.test.jsx` (Step 5)
