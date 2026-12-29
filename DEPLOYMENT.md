# Putting Docent online

This guide covers a PostgreSQL database on Supabase, a Pinecone index, the API on a Python host such as Render, and the website on a static host such as Vercel. Run every command from the repository root. The [README](README.md#settings) lists the API settings.

## 1. Database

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

## 2. Search index

Create the index in Pinecone before starting Docent. Set `PINECONE_INDEX_NAME`
to its name. Choose the region when you create the index. With the default
MiniLM model, use **384 dimensions** and the **cosine** similarity metric.
Docent checks the configured index during startup and shares one vector client
per backend process.

If you change `EMBEDDING_MODEL`, create a fresh index using that model's
dimensions and the cosine metric, then re-ingest the documents you want to
search. Embeddings from different models are incompatible even when the models
produce the same number of dimensions.

## 3. API

Install the packages with `python -m pip install -r requirements.txt` and set
the API settings on the host. Start FastAPI without the development reloader.
Use the host's assigned port in place of `8000` if it provides one.

```bash
python -m uvicorn backend.serve:create_app --factory --log-config backend/logging.json --host 0.0.0.0 --port 8000 --workers 1
```

On Render, use Supabase's Session pooler on port `5432` for `DATABASE_URL`.
Upload recovery uses PostgreSQL session-level locks, so use a session-mode
connection.

If your host puts a proxy in front of the backend, set `FORWARDED_ALLOW_IPS` to
the proxy's address. Without it, every visitor appears to have the same address
and the contact form accepts only one message every 10 minutes from everyone. Avoid `*`,
which can let senders fake their address.

## 4. Website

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

To show the Google button, also set `VITE_GOOGLE_CLIENT_ID` and add the website
address to that client's authorized origins in Google Cloud.

Then install and build.

```bash
npm --prefix frontend ci
npm --prefix frontend run build
```

Publish `frontend/dist` on a static host. Configure the host to serve `index.html`
for client-side routes such as `/workspace/spaced-learning`. Serve real asset
files normally and keep any API proxy routing ahead of the frontend fallback.
