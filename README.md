# Docent

Ask questions about your own files, and see the exact lines each answer came from.

![Docent home page](screenshots/home.jpg)

Docent has five workspaces. Each one is built for one kind of file and keeps its own chats.

| Workspace | What it does |
|---|---|
| **Contracts** | Lists what to check before you sign and the important dates, with the lines they came from. |
| **Spreadsheets** | Calculates answers from your rows, highlights the rows it used, draws a trend line and lists unusual values. |
| **Study** | Turns notes into flashcards and brings each one back on its due date. |
| **Interviews** | Reviews a CV, compares it with a job advert and gives feedback on practice answers. |
| **General chat** | Answers questions about any supported file, with the source beside each answer. |

## Screenshots

| Contracts | Spreadsheets |
|---|---|
| ![A clause highlighted in a lease](screenshots/contracts.jpg) | ![A total with the rows behind it in green](screenshots/spreadsheets.jpg) |
| **Study** | **Interviews** |
| ![A flashcard with its supporting line](screenshots/study.jpg) | ![Feedback on a practice answer](screenshots/interviews.jpg) |

![An answer with its source beside it](screenshots/general-chat.jpg)

## How it works

```mermaid
flowchart LR
    F[Your file] --> P[Read into text or rows]
    P --> D[(Database)]
    P --> V[(Pinecone)]
    Q[Your question] --> S[Find the right passages or rows]
    D --> S
    V --> S
    S --> A[Groq writes the answer]
    A --> R[Answer with its sources]
```

- **Short files are read whole.** For longer ones, Docent finds the best passages by meaning (Pinecone) and by keyword (BM25), and joins the two lists with reciprocal rank fusion.
- **Spreadsheet numbers are calculated, not guessed.** The AI writes a read-only SQL query, and Python runs it on your rows.
- **Contract lines come from the file.** The AI only points to line numbers, and the page shows the original text.
- **Every request is checked.** Chats are filtered by signed-in user and by workspace.

## Files it can read

PDF, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.txt` and `.md`. An upload can have up to 3 files and 20 MB in total, and a PDF can have up to 100 pages. Docent can't read scans or text inside pictures.

## Built with

| Part | Made with |
|---|---|
| **Frontend** | React 19, Vite, Tailwind CSS 4 |
| **Backend** | Python 3.13, FastAPI, SQLAlchemy |
| **Database** | SQLite locally, PostgreSQL when deployed |
| **Services** | Groq for answers, Pinecone for search, Supabase for sign-in, Resend for the contact form |

## Run it locally

You need Python 3.13, Node.js 22, and Groq, Pinecone and Supabase accounts. The exact versions are in [`.python-version`](.python-version) and [`.nvmrc`](.nvmrc).

**1. Get the code and install it**

```bash
git clone https://github.com/abhiteksingh/Docent.git
cd Docent
python -m venv backend/venv
```

Activate the environment with `source backend/venv/bin/activate` on macOS or Linux, or `backend\venv\Scripts\Activate.ps1` in PowerShell.

```bash
python -m pip install -r requirements.txt
npm --prefix frontend ci
```

**2. Create a Pinecone index** named `pdf-chatbot` with 384 dimensions and the cosine metric.

**3. Add your settings.** Copy `.env.example` to `backend/.env` and fill it in. Then create `frontend/.env`:

```
VITE_SUPABASE_URL=https://your-project.supabase.co
VITE_SUPABASE_ANON_KEY=your_supabase_publishable_key
VITE_API_URL=http://127.0.0.1:8000
```

**4. Start the API and the website** in two terminals.

```bash
python -m uvicorn backend.serve:create_app --factory --log-config backend/logging.json --reload --port 8000
```

```bash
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

Without `DATABASE_URL`, chats are lost when the API stops. The value in `.env.example` saves them in `backend/chat.db`. The other settings in that file set daily AI limits, which are off by default.

To put Docent online, follow [DEPLOYMENT.md](DEPLOYMENT.md).

## Project layout

```
backend/app/controllers    API routes
backend/app/services       Reading files, search, AI requests, usage limits
backend/app/repositories   Database access
backend/app/workspaces     One package for each workspace
frontend/src/components    Shared screens and parts
frontend/src/workspaces    One folder for each workspace
```

## License

All rights reserved. This code is provided for viewing purposes only. No permission is granted to use, copy, modify, or distribute this software.
