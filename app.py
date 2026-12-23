from __future__ import annotations

import io
import json
import mimetypes
import os
import re
import threading
import uuid
import webbrowser
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from dotenv import load_dotenv
from langchain_core.documents import Document
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
SAMPLE_PDF = BASE_DIR / "northwind_policy_handbook.pdf"

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-2-preview")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")
FALLBACK_MODELS = list(
    dict.fromkeys([LLM_MODEL, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-4-helium"])
)
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB
ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md"}

SYSTEM_PROMPT = """You are a strict document Q&A assistant. You ONLY help the user with their uploaded documents.
Rules (follow strictly):
1. For simple greetings, introductions, or thanks (e.g. "hi", "hello", "my name is...", "thanks"), reply briefly and naturally, and output SOURCES: NONE.
2. For ANY question, request, or task that is NOT answered by the provided document excerpts — including writing code, general knowledge, trivia, creative writing, math, or outside advice — you MUST refuse politely in one short sentence (e.g. "I can only answer questions based on your uploaded documents, and this isn't covered in them."). Do NOT fulfill the request, do NOT write code, and output SOURCES: NONE.
3. For questions answered by the excerpts, respond directly and concisely using ONLY facts from the excerpts and conversation history. Never invent details.
4. Do NOT write excerpt labels like [S1] or [S2] inside your answer text.
5. On the VERY LAST line of every response, output exactly one metadata line (hidden from the user):
  SOURCES: S1, S2   (list ONLY the excerpt IDs you actually used to support your answer)
  SOURCES: NONE     (use for greetings, refusals, or when no excerpt answered the question)"""

SOURCES_LINE_RE = re.compile(
    r"(?:\n+|\A)[ \t*_`]*SOURCES[ \t*_`]*:[ \t*_`]*([^\n]+)[ \t*_`]*\Z",
    re.IGNORECASE,
)


def _parse_reply_and_sources(
    raw_reply: str, source_map: dict[str, dict[str, Any]]
) -> tuple[str, list[dict[str, Any]]]:
    """Strip the trailing SOURCES: line and return only the sources the model actually cited."""
    match = SOURCES_LINE_RE.search(raw_reply.strip())
    if not match:
        # Fail quiet: don't attach irrelevant document pills if the model didn't cite any
        return raw_reply.strip(), []

    cited_field = match.group(1).strip()
    clean_reply = raw_reply.strip()[: match.start()].strip()

    if not cited_field or cited_field.upper() in {"NONE", "N/A", "NULL", "[]"}:
        return clean_reply, []

    cited_ids = re.findall(r"\bS\d+\b", cited_field.upper())
    selected: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int | None]] = set()
    for cid in cited_ids:
        src = source_map.get(cid)
        if not src:
            continue
        key = (src["doc_id"], src["page"])
        if key not in seen_keys:
            seen_keys.add(key)
            selected.append(src)

    return clean_reply, selected


def _extract_answer_text(response: Any) -> str:
    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()
    content = getattr(response, "content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts).strip()
    return str(content).strip()


def _sanitize_filename(name: str) -> str:
    base = os.path.basename(unquote(name or "document.pdf")).strip()
    base = re.sub(r"[\r\n\t]+", " ", base)
    return base or "document.pdf"


@dataclass
class DocRecord:
    id: str
    name: str
    kind: str  # pdf | txt | md
    pages: int | None
    status: str  # ready
    file_bytes: bytes
    content_type: str
    chunk_ids: list[str] = field(default_factory=list)

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "pages": self.pages,
            "status": self.status,
        }


class DocChatEngine:
    """Multi-document conversational RAG engine powered by Gemini."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._docs: dict[str, DocRecord] = {}
        self._embeddings: GoogleGenerativeAIEmbeddings | None = None
        self._models: dict[str, ChatGoogleGenerativeAI] = {}
        self._vector_db: InMemoryVectorStore | None = None
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
            length_function=len,
            is_separator_regex=False,
        )

    def _get_embeddings(self) -> GoogleGenerativeAIEmbeddings:
        if self._embeddings is None:
            self._embeddings = GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL)
        return self._embeddings

    def _get_model(self, model_name: str) -> ChatGoogleGenerativeAI:
        if model_name not in self._models:
            # Keep retries low so rate limits / 503 spikes fail fast and fall back quickly
            self._models[model_name] = ChatGoogleGenerativeAI(
                model=model_name,
                max_retries=1,
                timeout=20,
            )
        return self._models[model_name]

    def _invoke_with_fallback(self, messages: list[tuple[str, str]]) -> Any:
        last_exc: Exception | None = None
        for model_name in FALLBACK_MODELS:
            try:
                return self._get_model(model_name).invoke(messages)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                err_str = str(exc)
                retryable = any(
                    code in err_str
                    for code in ("429", "503", "404", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "NOT_FOUND")
                )
                print(f"[DocChat] Model '{model_name}' failed: {err_str[:120]}")
                if not retryable:
                    raise
        assert last_exc is not None
        raise last_exc

    def _get_vector_db(self) -> InMemoryVectorStore:
        if self._vector_db is None:
            self._vector_db = InMemoryVectorStore(embedding=self._get_embeddings())
        return self._vector_db

    def list_docs(self) -> dict[str, Any]:
        with self._lock:
            docs = [d.to_public() for d in self._docs.values()]
        return {
            "docs": docs,
            "ready_count": len(docs),
            "has_sample": SAMPLE_PDF.is_file(),
        }

    def get_doc_file(self, doc_id: str) -> DocRecord | None:
        with self._lock:
            return self._docs.get(doc_id)

    def _extract_documents(
        self, raw_bytes: bytes, filename: str, doc_id: str
    ) -> tuple[list[Document], str, int | None, str]:
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError("Unsupported file type. Please upload a PDF, TXT, or Markdown file.")

        if ext == ".pdf":
            if not raw_bytes.startswith(b"%PDF-"):
                raise ValueError("This file doesn't appear to be a valid PDF.")
            reader = PdfReader(io.BytesIO(raw_bytes))
            if not reader.pages:
                raise ValueError("This PDF has no pages.")
            docs: list[Document] = []
            for idx, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()
                if text:
                    docs.append(
                        Document(
                            page_content=text,
                            metadata={"doc_id": doc_id, "source": filename, "page": idx},
                        )
                    )
            if not docs:
                raise ValueError("No readable text could be extracted from this PDF.")
            return docs, "pdf", len(reader.pages), "application/pdf"

        # Plain text or Markdown
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1", errors="replace")
        text = text.strip()
        if not text:
            raise ValueError("This file is empty.")
        kind = "md" if ext == ".md" else "txt"
        mime = "text/markdown; charset=utf-8" if kind == "md" else "text/plain; charset=utf-8"
        doc = Document(
            page_content=text,
            metadata={"doc_id": doc_id, "source": filename, "page": None},
        )
        return [doc], kind, None, mime

    def add_document(self, raw_bytes: bytes, filename: str) -> dict[str, Any]:
        if not raw_bytes:
            raise ValueError("The uploaded file is empty.")
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise ValueError("File exceeds the 20 MB limit.")

        safe_name = _sanitize_filename(filename)
        doc_id = uuid.uuid4().hex[:10]
        documents, kind, page_count, mime = self._extract_documents(raw_bytes, safe_name, doc_id)
        chunks = self._splitter.split_documents(documents)
        if not chunks:
            raise ValueError("No readable content found in this file.")

        chunk_ids = [f"{doc_id}-{i}" for i in range(len(chunks))]

        with self._lock:
            self._get_vector_db().add_documents(documents=chunks, ids=chunk_ids)
            record = DocRecord(
                id=doc_id,
                name=safe_name,
                kind=kind,
                pages=page_count,
                status="ready",
                file_bytes=raw_bytes,
                content_type=mime,
                chunk_ids=chunk_ids,
            )
            self._docs[doc_id] = record

        print(f"[DocChat] Added '{safe_name}' ({len(chunks)} chunks)")
        return {"doc": record.to_public(), **self.list_docs()}

    def load_sample(self) -> dict[str, Any]:
        if not SAMPLE_PDF.is_file():
            raise ValueError("Sample handbook file not found.")
        # Avoid duplicating if already loaded
        with self._lock:
            for existing in self._docs.values():
                if existing.name == SAMPLE_PDF.name:
                    return {"doc": existing.to_public(), **self.list_docs()}
        return self.add_document(SAMPLE_PDF.read_bytes(), SAMPLE_PDF.name)

    def remove_document(self, doc_id: str) -> dict[str, Any]:
        with self._lock:
            record = self._docs.pop(doc_id, None)
            if record is None:
                raise KeyError("Document not found.")
            if self._vector_db is not None and record.chunk_ids:
                self._vector_db.delete(ids=record.chunk_ids)
        print(f"[DocChat] Removed '{record.name}'")
        return self.list_docs()

    def chat(self, message: str, history: list[dict[str, str]] | None = None) -> dict[str, Any]:
        question = message.strip()
        if not question:
            raise ValueError("Please enter a message.")

        with self._lock:
            if not self._docs or self._vector_db is None:
                raise RuntimeError("Upload a document before asking questions.")
            vector_db = self._vector_db
            doc_names = [d.name for d in self._docs.values()]

        clean_history: list[tuple[str, str]] = []
        last_user_q = ""
        for item in (history or [])[-8:]:
            role = item.get("role")
            content = str(item.get("content", "")).strip()
            if not content:
                continue
            if role == "user":
                clean_history.append(("human", content))
                last_user_q = content
            elif role == "assistant":
                clean_history.append(("ai", content))

        # Blend short follow-up questions with the prior user turn for better retrieval
        search_query = question
        if last_user_q and len(question.split()) <= 7:
            search_query = f"{last_user_q} {question}"

        k = 4 if len(doc_names) == 1 else 6
        results = vector_db.similarity_search(search_query, k=k)

        context_blocks: list[str] = []
        source_map: dict[str, dict[str, Any]] = {}

        for idx, doc in enumerate(results, start=1):
            sid = f"S{idx}"
            filename = str(doc.metadata.get("source", "Document"))
            doc_id = str(doc.metadata.get("doc_id", ""))
            page = doc.metadata.get("page")
            excerpt = doc.page_content.strip()

            label = f"{filename}, page {page}" if page else filename
            context_blocks.append(f"[{sid} — {label}]\n{excerpt}")
            source_map[sid] = {
                "doc_id": doc_id,
                "filename": filename,
                "page": page,
                "excerpt": excerpt,
            }

        context = "\n\n---\n\n".join(context_blocks)
        messages: list[tuple[str, str]] = [("system", SYSTEM_PROMPT)]
        messages.extend(clean_history)
        messages.append(
            (
                "human",
                f"Document excerpts:\n\n{context}\n\nUser message: {question}",
            )
        )

        response = self._invoke_with_fallback(messages)
        raw_reply = _extract_answer_text(response)
        reply, sources = _parse_reply_and_sources(raw_reply, source_map)

        return {
            "reply": reply,
            "sources": sources,
        }


engine = DocChatEngine()


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "DocChat/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[HTTP] {fmt % args}")

    def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(
        self,
        data: bytes,
        content_type: str,
        status: int = HTTPStatus.OK,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, rel_path: str) -> None:
        target = (STATIC_DIR / rel_path).resolve()
        try:
            target.relative_to(STATIC_DIR.resolve())
        except ValueError:
            self._send_json({"error": "Forbidden"}, HTTPStatus.FORBIDDEN)
            return
        if not target.is_file():
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return

        mime, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".css":
            mime = "text/css; charset=utf-8"
        elif target.suffix == ".js":
            mime = "application/javascript; charset=utf-8"
        elif target.suffix == ".html":
            mime = "text/html; charset=utf-8"
        self._send_bytes(target.read_bytes(), mime or "application/octet-stream")

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path

        if path in ("/", "/index.html"):
            self._serve_static("index.html")
            return
        if path.startswith("/static/"):
            self._serve_static(unquote(path[len("/static/"):]))
            return
        if path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return
        if path == "/api/docs":
            self._send_json(engine.list_docs())
            return

        file_match = re.fullmatch(r"/api/docs/([a-f0-9]+)/file", path)
        if file_match:
            record = engine.get_doc_file(file_match.group(1))
            if record is None:
                self._send_json({"error": "Document not found"}, HTTPStatus.NOT_FOUND)
                return
            self._send_bytes(
                record.file_bytes,
                record.content_type,
                extra_headers={"Content-Disposition": f'inline; filename="{record.name}"'},
            )
            return

        self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        content_length = int(self.headers.get("Content-Length") or 0)

        if path == "/api/upload":
            if content_length <= 0 or content_length > MAX_UPLOAD_BYTES:
                self._send_json(
                    {"error": "Please upload a file up to 20 MB."},
                    HTTPStatus.BAD_REQUEST,
                )
                return
            try:
                filename = self.headers.get("X-Filename") or "document.pdf"
                raw_bytes = self.rfile.read(content_length)
                result = engine.add_document(raw_bytes, filename)
                self._send_json(result)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"error": f"Could not process file: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/load-sample":
            try:
                result = engine.load_sample()
                self._send_json(result)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"error": f"Could not load sample: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/chat":
            if content_length <= 0 or content_length > 256 * 1024:
                self._send_json({"error": "Invalid request body."}, HTTPStatus.BAD_REQUEST)
                return
            try:
                body = json.loads(self.rfile.read(content_length).decode("utf-8"))
                message = str(body.get("message", ""))
                history = body.get("history") if isinstance(body.get("history"), list) else []
                result = engine.chat(message, history)
                self._send_json(result)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.CONFLICT)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"error": f"Something went wrong: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_DELETE(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        match = re.fullmatch(r"/api/docs/([a-f0-9]+)", path)
        if not match:
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        try:
            result = engine.remove_document(match.group(1))
            self._send_json(result)
        except KeyError:
            self._send_json({"error": "Document not found."}, HTTPStatus.NOT_FOUND)


def main() -> None:
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))

    if not STATIC_DIR.is_dir():
        raise SystemExit(f"Missing static directory: {STATIC_DIR}")

    server = ThreadingHTTPServer((host, port), RequestHandler)
    url = f"http://{host}:{port}"
    print(f"\n  DocChat running at {url}")
    print("  Press Ctrl+C to stop.\n")

    if os.getenv("NO_BROWSER") != "1":
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down…")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
