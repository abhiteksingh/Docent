<h1 align="center">Docent</h1>

<p align="center">Ask your own files, and check every answer.</p>

![Docent home page](screenshots/home.jpg)

Docent is an AI assistant for your documents. Add a file, ask a question, and see the exact lines the answer came from.

## Five workspaces

### Contracts

See what to check before you sign, and the dates that matter.

![A lease with the clause to check highlighted](screenshots/contracts.jpg)

### Spreadsheets

Ask for totals and trends. The rows behind each answer turn green.

![A total with the rows it came from in green](screenshots/spreadsheets.jpg)

### Study

Turn your notes into flashcards that come back when it's time to remember them.

![A flashcard with its answer and the line from the notes](screenshots/study.jpg)

### Interviews

Practise questions based on your CV, and compare it with a job advert.

![Feedback on a practice answer](screenshots/interviews.jpg)

### General chat

Ask anything about any supported file.

![An answer with its source beside it](screenshots/general-chat.jpg)

## Supported files

PDF, Word, PowerPoint, Excel, CSV, text and Markdown, up to 20 MB per upload.

## Built with

React, Tailwind CSS, FastAPI and Python.

## Run it locally

You need Python 3.13 and Node.js 22.

```bash
git clone https://github.com/abhiteksingh/Docent.git
cd Docent
python -m pip install -r requirements.txt
npm --prefix frontend ci
```

Copy `.env.example` to `backend/.env` and add your own keys. Put `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` in `frontend/.env`. Docent also needs a Pinecone index named `pdf-chatbot` with 384 dimensions. Then start the API and the website in two terminals.

```bash
python -m uvicorn backend.serve:create_app --factory --port 8000
```

```bash
npm --prefix frontend run dev
```

Open [http://localhost:5173](http://localhost:5173).

## License

All rights reserved. This code is for viewing only. You may not use, copy, modify or distribute it.
