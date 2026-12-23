<div align="center">

# DocChat

**A clean, minimal document Q&A chatbot built with Retrieval-Augmented Generation (RAG), LangChain, and Google Gemini.**

Upload PDF, TXT, or Markdown files and chat with them directly in a calm, distraction-free web interface — with answers strictly grounded in your documents and page citations shown *only* when actually used.

![Python](https://img.shields.io/badge/Python-3.10%2B-1b4332?style=flat-square&logo=python&logoColor=white)
![LangChain](https://img.shields.io/badge/LangChain-RAG-1b4332?style=flat-square)
![Gemini](https://img.shields.io/badge/Google-Gemini-1b4332?style=flat-square&logo=googlegemini&logoColor=white)
![Zero Frontend Build](https://img.shields.io/badge/Frontend-HTML%20%2F%20CSS%20%2F%20JS-57564f?style=flat-square)

</div>

---

## Screenshots

### 1. Upload-first home screen
Drop one or more `PDF`, `TXT`, or `MD` files (up to 20 MB each), or try the built-in sample handbook in one click. The chat composer stays locked until a document is ready.

![DocChat upload screen](docs/screenshots/01-upload.png)

### 2. Ready to chat
As soon as indexing finishes, the composer unlocks and confirms your active file(s) with a clean status indicator.

![DocChat ready state](docs/screenshots/02-ready.png)

### 3. Grounded multi-turn conversation & strict refusals
Answers pulled from your documents show **only the exact cited page pill(s)** underneath (click any pill to preview the exact excerpt and open the original file). Greetings and off-topic questions never trigger fake citations and are politely refused.

![DocChat conversation view](docs/screenshots/03-chat.png)

---

## Features

- **Multi-document upload & management** — Add or remove multiple `PDF`, `TXT`, and `MD` files live without re-embedding existing documents (`InMemoryVectorStore.add_documents` / `delete`).
- **Drag & drop anywhere** — Drop files anywhere onto the window, click the upload box, or use the `+` button inside the chat composer.
- **Built-in sample document** — Ships with `northwind_policy_handbook.pdf` (9-page fictional HR handbook) for instant one-click testing.
- **Conversational follow-ups** — Keeps recent chat history and blends short follow-up questions (e.g. *"And what about domestic?"*) with the previous turn for better retrieval.
- **Selective citations** — Excerpts are tagged internally (`S1`, `S2`, …); the model returns only the IDs it actually used (or `NONE`), and the backend strips that metadata line before sending the reply.
- **Strict document-only guardrails** — Allows brief greetings/thanks and questions answered by your uploaded documents; refuses coding, trivia, and unrelated tasks.
- **Automatic model fallback** — Uses `gemini-3.5-flash-lite` by default with low retries (`max_retries=1`, `timeout=20`) and automatic fallback to `gemini-3.1-flash-lite` and `gemini-4-helium` on `429` / `503` / `404` errors.
- **Zero frontend build & zero web framework bloat** — Plain HTML/CSS/JS served directly by Python's standard-library `ThreadingHTTPServer` with path-traversal protection and safe Markdown rendering.

---

## How It Works (Flow)

### End-to-End RAG Pipeline

```mermaid
flowchart TD
    subgraph Ingest ["1. Document Ingestion"]
        A["Upload PDF / TXT / MD<br/>(or load sample handbook)"] --> B["Validate type, size (≤ 20 MB)<br/>& extract text (pypdf / UTF-8)"]
        B --> C["Split into overlapping chunks<br/>(size: 1000, overlap: 200)"]
        C --> D["Embed with Gemini<br/>(gemini-embedding-2-preview)"]
        D --> E[("InMemoryVectorStore<br/>(indexed by doc chunk IDs)")]
    end

    subgraph Query ["2. Chat & Selective Citation"]
        F["User message + recent history"] --> G{"Short follow-up?<br/>(≤ 7 words)"}
        G -- Yes --> H["Blend with previous<br/>user question"]
        G -- No --> I["Use message directly"]
        H --> J["Similarity search<br/>(k=4 single doc, k=6 multi-doc)"]
        I --> J
        E -.-> J
        J --> K["Tag excerpts [S1, S2, …]<br/>+ strict system prompt"]
        K --> L["Gemini LLM invoke<br/>(with automatic fallback)"]
        L --> M["Parse & strip trailing<br/>SOURCES: line"]
        M --> N{"Citations used?"}
        N -- "S1, S2…" --> O["Reply + deduplicated<br/>source pills"]
        N -- "NONE" --> P["Reply with zero<br/>source pills"]
    end
```

### User Flow
1. Open the app → start on the clean upload screen (`Documents` pill shows empty state; composer is disabled).
2. Upload one or more files (or click **Or try the sample handbook**).
3. The backend validates, extracts text, chunks, embeds, and stores vectors in memory.
4. The composer unlocks and you can ask questions or follow-ups across all active documents.
5. Click any source pill below an answer to read the exact excerpt or open the original file.
6. Open the **Documents** pill in the top bar anytime to add more files or remove existing ones — removing a file deletes its vectors immediately.

---

## Project Structure

```text
.
├── app.py                         # HTTP server, RAG engine, fallback logic & API routes
├── northwind_policy_handbook.pdf  # Built-in 9-page sample handbook
├── requirements.txt               # Python package list
├── static/
│   ├── index.html                 # Minimal chat shell, upload view & source modal
│   ├── styles.css                 # Warm minimal design system & responsive layout
│   └── app.js                     # Upload, multi-turn chat, popover & Markdown renderer
├── docs/
│   └── screenshots/               # UI screenshots used in this README
└── .env                           # Local API key (git-ignored)
```

---

## Quick Start

### 1. Clone the repository
```bash
git clone https://github.com/MintuSingh158/Document-Q-A-Bot-RAG-.git
cd Document-Q-A-Bot-RAG-
```

### 2. Create and activate a virtual environment
```bash
python3 -m venv env
source env/bin/activate   # Windows: env\Scripts\activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
pip install pypdf python-dotenv
```

### 4. Configure your Gemini API key
Create a `.env` file in the project root:
```env
GOOGLE_API_KEY=your_gemini_api_key_here
```
*(You can generate a key in [Google AI Studio](https://aistudio.google.com/).)*

### 5. Run the app
```bash
python app.py
```
The server starts at **`http://127.0.0.1:8000`** and opens your browser automatically.

---

## Configuration (Optional)

All settings can be overridden via environment variables or `.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `GOOGLE_API_KEY` | *(required)* | Gemini API key used by `langchain-google-genai` |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Primary chat model (falls back to `gemini-3.1-flash-lite`, `gemini-4-helium`) |
| `EMBEDDING_MODEL` | `gemini-embedding-2-preview` | Model used to embed document chunks and queries |
| `HOST` | `127.0.0.1` | Bind address for the HTTP server |
| `PORT` | `8000` | Port for the HTTP server |
| `NO_BROWSER` | unset | Set to `1` to skip auto-opening the browser on launch |

---

## API Reference

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Serves the DocChat web interface |
| `GET` | `/api/docs` | Lists active uploaded documents and sample availability |
| `POST` | `/api/upload` | Uploads raw file bytes (`X-Filename` header) and indexes chunks |
| `POST` | `/api/load-sample` | Loads `northwind_policy_handbook.pdf` into the vector store |
| `DELETE` | `/api/docs/<id>` | Removes a document and deletes its vectors from memory |
| `GET` | `/api/docs/<id>/file` | Serves the original uploaded file inline |
| `POST` | `/api/chat` | Accepts `{ message, history }`, returns `{ reply, sources }` |

---

## Notes & Limitations

- **In-memory storage:** Uploaded files, vectors, and chat history live in memory for the current session — restarting `app.py` resets the store.
- **File support:** Extracts text from text-based PDFs, `.txt`, and `.md` files (max 20 MB each). Scanned image-only PDFs require OCR before uploading.
- **Model availability:** Free-tier Gemini quotas and `503` spikes vary by model; adjust `LLM_MODEL` in `.env` if needed.
- **Security:** Never commit your `.env` file. Static file serving verifies resolved paths to block directory traversal requests.
