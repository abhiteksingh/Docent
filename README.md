# Docent

Docent answers questions about your own files and shows the lines each answer came from. It has five separate workspaces, each built for one kind of file.

| Workspace | What it does |
|---|---|
| General Chat | Answers questions about any supported file, with links to the source. |
| Contract Auditor | Lists things to check and important dates, and shows the lines they came from. |
| Spaced Learning | Makes flashcards from your notes and brings each one back on its due date. |
| Spreadsheet Analytics | Calculates answers from your rows, draws a trend line and lists unusual values. |
| Interview Simulator | Reviews a CV, compares it with a job advert and gives feedback on practice answers. |

Docent reads PDF, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.txt` and `.md` files. It can't read scans or text inside pictures. An upload can have up to 3 files and 20 MB in total, and a PDF can have up to 100 pages.

## How it works

1. An upload is read into text or rows, saved in the database, and split into passages for search. Interview Simulator skips the search step and uses the whole CV.
2. For a short file, the AI gets the full text. For a longer one, Docent finds the best passages by meaning (Pinecone) and by keyword (BM25), and joins the two lists with reciprocal rank fusion.
3. In Spreadsheet Analytics, the AI writes a read-only SQL query and Python runs it, so the numbers are calculated and not guessed.
4. The answer is streamed to the page with its sources beside it.

## Built with

- **Frontend:** React 19, Vite, Tailwind CSS 4
- **Backend:** Python 3.13, FastAPI, SQLAlchemy, with SQLite locally and PostgreSQL when deployed
- **Services:** Groq for answers, Pinecone for search, Supabase for sign-in, Resend for the contact form

## Getting started

You need Python 3.13.14, Node.js 22.19.0, and Groq, Pinecone and Supabase accounts. CI reads the versions from [`.python-version`](.python-version) and [`.nvmrc`](.nvmrc).

```bash
git clone https://github.com/abhiteksingh/Docent.git
cd Docent
python -m venv backend/venv
```

Activate the environment with `source backend/venv/bin/activate` on macOS or Linux, or `backend\venv\Scripts\Activate.ps1` in PowerShell. Then install everything.

```bash
python -m pip install -r requirements.txt
npm --prefix frontend ci
```

Copy `.env.example` to `backend/.env` and fill it in. Put the [frontend settings](#frontend-build-settings) in `frontend/.env`. Create the [Pinecone index](#pinecone-index-setup), then start the API and the website in two terminals.

```bash
python -m uvicorn backend.serve:create_app --factory --log-config backend/logging.json --reload --port 8000
npm --prefix frontend run dev
```

Open [http://localhost:5173](http://localhost:5173).

## Settings

| Variable | Required | Default | Description |
|---|---|---|---|
| `GROQ_API_KEY` | Yes | | Key from [console.groq.com](https://console.groq.com/keys) |
| `PINECONE_API_KEY` | Yes | | Key from [app.pinecone.io](https://app.pinecone.io/) |
| `SUPABASE_URL` | For sign-in | | Supabase project address |
| `DATABASE_URL` | When deployed | `sqlite+aiosqlite:///:memory:` | Where chats are saved |
| `CORS_ALLOWED_ORIGINS` | When deployed | Ports 5173 and 3000 on `localhost` and `127.0.0.1` | Website addresses allowed to call the API, separated by commas |
| `RESEND_API_KEY`, `CONTACT_EMAIL` | For the contact form | | Resend key and the address that gets the messages |
| `PINECONE_INDEX_NAME` | No | `pdf-chatbot` | Pinecone index |
| `LLM_MODEL` | No | `openai/gpt-oss-120b` | Groq model |
| `EMBEDDING_MODEL` | No | `sentence-transformers/all-MiniLM-L6-v2` | Search model, run on the server |

If `DATABASE_URL` is unset, Docent uses in-memory SQLite. Chat history is
discarded when the backend process stops or reloads. To keep chats across local
restarts, set `DATABASE_URL=sqlite+aiosqlite:///backend/chat.db` and launch the
backend from the repository root. In deployment, set `DATABASE_URL` to your
Supabase PostgreSQL connection string in the hosting environment.

### PostgreSQL setup before first deploy

1. In a separate setup shell, provide the database owner's `DATABASE_URL` and
   run `python -m backend.bootstrap_db` from the repository root with the
   backend environment configured. It creates `public.chats`,
   `public.messages`, `public.ai_usage`, `public.ai_token_reservations`, and
   `public.ai_quota_calls` if missing and enables row-level security (RLS).
   For an existing database, check that its table definitions match the
   current models before deploying. The setup command does not migrate columns.
2. As the owner, create and grant permissions to a dedicated backend login.
   For a fresh Docent schema, use the SQL below. If the tables already exist,
   confirm the message ID sequence with
   `SELECT pg_get_serial_sequence('public.messages', 'id');` first.

   ```sql
   CREATE ROLE docent_runtime LOGIN;
   GRANT USAGE ON SCHEMA public TO docent_runtime;
   GRANT SELECT, INSERT, UPDATE, DELETE ON public.chats TO docent_runtime;
   GRANT SELECT, INSERT ON public.messages TO docent_runtime;
   GRANT USAGE ON SEQUENCE public.messages_id_seq TO docent_runtime;
   GRANT INSERT ON public.ai_usage TO docent_runtime;
   GRANT USAGE ON SEQUENCE public.ai_usage_id_seq TO docent_runtime;
   GRANT INSERT, UPDATE ON public.ai_token_reservations TO docent_runtime;
   GRANT SELECT (id, user_id, created_at, reserved_tokens, settled_tokens) ON public.ai_token_reservations TO docent_runtime;
   GRANT SELECT, INSERT ON public.ai_quota_calls TO docent_runtime;

   CREATE POLICY docent_runtime_chats ON public.chats
     TO docent_runtime USING (true) WITH CHECK (true);
   CREATE POLICY docent_runtime_read_messages ON public.messages
     FOR SELECT TO docent_runtime USING (true);
   CREATE POLICY docent_runtime_add_messages ON public.messages
     FOR INSERT TO docent_runtime WITH CHECK (true);
   CREATE POLICY docent_runtime_add_ai_usage ON public.ai_usage
     FOR INSERT TO docent_runtime WITH CHECK (true);
   CREATE POLICY docent_runtime_add_reservations ON public.ai_token_reservations
     FOR INSERT TO docent_runtime WITH CHECK (true);
   CREATE POLICY docent_runtime_update_reservations ON public.ai_token_reservations
     FOR UPDATE TO docent_runtime USING (true) WITH CHECK (true);
   CREATE POLICY docent_runtime_find_reservations ON public.ai_token_reservations
     FOR SELECT TO docent_runtime USING (true);
   CREATE POLICY docent_runtime_read_quota_calls ON public.ai_quota_calls
     FOR SELECT TO docent_runtime USING (true);
   CREATE POLICY docent_runtime_add_quota_calls ON public.ai_quota_calls
     FOR INSERT TO docent_runtime WITH CHECK (true);
   ```

3. Set a password with `\password docent_runtime` in `psql` as the owner. Use
   this login's connection string as the deployed backend's `DATABASE_URL`.
   Review any existing grants to `PUBLIC` and policies before switching. The
   role-specific policies allow FastAPI to work with rows across users. FastAPI
   checks chat ownership for signed-in users.

For an existing deployment, run the owner bootstrap and apply the relevant
`ai_usage`, `ai_token_reservations` and `ai_quota_calls` grants and policies
shown above before enabling quotas.
Read aggregate usage through authorized database administration access.

AI usage limits are disabled by default. Set `AI_QUOTA_ENABLED=true` only after
verifying the quota table, runtime permissions, and concurrent requests on a
disposable PostgreSQL deployment. The provisional per-user and shared daily
caps are configurable in `.env.example` and reset at midnight UTC. Only calls
made after enabling quota enforcement count toward these limits. Provider
organization limits and other applications using the same account still apply.

Token estimates need a tokenizer file that Docent never downloads during a
request. Prepare it once per deployment, with network access, as the same user
that runs the backend. If the default cache folder isn't kept between restarts,
set `TIKTOKEN_CACHE_DIR` to a writable folder that is. Without the file, Docent
logs a warning and uses a rougher estimate until it restarts.

```bash
python -c "import tiktoken; tiktoken.get_encoding('o200k_harmony')"
```

PostgreSQL startup checks that the required tables exist without changing their
structure. PostgreSQL connections require TLS by default. To verify the
server's certificate and hostname, set `sslmode=verify-full` in `DATABASE_URL`
and set `PGSSLROOTCERT` in the process environment to the trusted CA certificate
path for your database endpoint.

### Frontend build settings

Set these variables on the frontend build host before running
`npm --prefix frontend run build`. A build with missing settings stops and
lists their names in the terminal or hosting build logs.

- `VITE_SUPABASE_URL` is the Supabase project address.
- `VITE_SUPABASE_ANON_KEY` is the browser-safe Supabase publishable or anon key.
- `VITE_API_URL` is the HTTPS address of the deployed API. If your host already
  proxies API requests on the frontend origin, set it to the proxy path (such
  as `/api`), or explicitly set it to an empty string for a proxy at the root.

Configure `SUPABASE_URL` on the backend for token verification against
Supabase's published signing keys. A project using legacy HS256 signing can
set `SUPABASE_JWT_SECRET` on the backend. Keep that secret and `DATABASE_URL`
out of `VITE_` variables, whose values are visible in the browser. If the
frontend and API have different origins, include the deployed frontend origin
in the backend's `CORS_ALLOWED_ORIGINS`.

### Pinecone index setup

Create the index in Pinecone before starting Docent. Set `PINECONE_INDEX_NAME`
to its name. Choose the region when you create the index. With the default
MiniLM model, use **384 dimensions** and the **cosine** similarity metric.
Docent checks the configured index during startup and shares one vector client
per backend process.

If you change `EMBEDDING_MODEL`, create a fresh index using that model's
dimensions and the cosine metric, then re-ingest the documents you want to
search. Embeddings from different models are incompatible even when the models
produce the same number of dimensions.

## Production build and startup

From the repository root, install with the same commands as above and complete
the [PostgreSQL setup](#postgresql-setup-before-first-deploy) and
[Pinecone setup](#pinecone-index-setup). Start FastAPI without the development
reloader. Use your host's assigned port in place of `8000` if it provides one.

```bash
python -m uvicorn backend.serve:create_app --factory --log-config backend/logging.json --host 0.0.0.0 --port 8000 --workers 1
```

On Render, use Supabase's Session pooler on port `5432` for `DATABASE_URL`.
Upload recovery uses PostgreSQL session-level locks, so use a session-mode
connection. For the first rollout of upload recovery, start with an empty
database or drain uploads and stop any older backend before starting this version.

If your host puts a proxy in front of the backend, set `FORWARDED_ALLOW_IPS` to
the proxy's address. Without it, every visitor appears to have the same address
and the contact form accepts only one message every 10 minutes from everyone. Avoid `*`,
which can let senders fake their address.

Set the [frontend build settings](#frontend-build-settings), then build from the
repository root.

```bash
npm --prefix frontend run build
```

Publish `frontend/dist` on a static host. Configure the host to serve `index.html`
for client-side routes such as `/workspace/spaced-learning`. Serve real asset
files normally and keep any API proxy routing ahead of the frontend fallback.

## Checks

```bash
python -m pip install -r requirements-dev.txt
python -m ruff check backend
npm --prefix frontend run lint
```

## License

All rights reserved. This code is provided for viewing purposes only. No permission is granted to use, copy, modify, or distribute this software.
