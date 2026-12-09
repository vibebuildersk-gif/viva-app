# 🎓 Viva Simulator — Build Roadmap

A local AI-powered viva (oral examination) simulator that parses your code project,
understands its structure, and conducts an intelligent interview session using a local LLM.

---

## 🧱 Final Stack (Confirmed)

| Layer | Technology |
|-------|-----------|
| Frontend | React (Vite) |
| Backend | Python + FastAPI |
| LLM | Qwen3:8b via Ollama |
| Embeddings | nomic-embed-text via Ollama |
| Vector DB | ChromaDB (in-process, local) |
| Code Parser | Tree-sitter (tree-sitter-language-pack) |
| Auth / DB | *(Phase 2 — Firebase or local SQLite)* |

---

## ✅ What Is Already Done

- [x] React frontend UI built (Antigravity IDE clone)
- [x] Open Folder → Explorer sidebar working
- [x] File viewer / editor pane working
- [x] Chat panel with model selector working
- [x] Python 3.10 confirmed
- [x] All Python libraries installed (`fastapi`, `uvicorn`, `ollama`, `chromadb`, `tree-sitter-language-pack`, `python-multipart`, `python-dotenv`)
- [x] `nomic-embed-text` pulled via Ollama
- [x] `qwen3:8b` pulled via Ollama

---

## 📍 Phase 1 — Backend Foundation

> Goal: Get a FastAPI server running and confirm it talks to Ollama.

- [x] **1.1** Create the `backend/` folder inside the project root
- [x] **1.2** Create `backend/main.py` — the FastAPI app entry point with CORS enabled for React (port 5173)
- [x] **1.3** Create `backend/.env` — store config like Ollama base URL, ChromaDB path, model names
- [x] **1.4** Add a `/health` route — returns `{ status: "ok", models: [...] }` by calling Ollama's local API
- [x] **1.5** Start the server with `uvicorn main:app --reload` and confirm it runs on `http://localhost:8000`
- [x] **1.6** Test from React: fetch `/health` from the Chat panel on login and show the active model name

**✅ Checkpoint:** FastAPI server starts, React can reach it, Ollama models are listed.

---

## 📍 Phase 2 — Code Indexing (Tree-sitter + ChromaDB)

> Goal: Accept a project folder, parse all code files, embed them, store in ChromaDB.

- [x] **2.1** Create `backend/indexer.py`
- [x] **2.2** Write a file walker that recursively reads all source files from the uploaded project path, skipping binary files, `node_modules`, `.git`, `dist`, `__pycache__`, etc.
- [x] **2.3** Use Tree-sitter to parse each file and extract meaningful chunks:
  - Classes and their names
  - Functions / methods and their body
  - Import statements
  - Top-level variable assignments
- [x] **2.4** For each chunk, store metadata: `file_path`, `language`, `chunk_type` (class / function / import), `name`, `start_line`, `end_line`
- [x] **2.5** Call `nomic-embed-text` via Ollama to generate a vector embedding for each chunk
- [x] **2.6** Store each chunk + its embedding + metadata into a ChromaDB collection (one collection per project session)
- [x] **2.7** Expose a POST `/index` route in FastAPI that accepts a folder path and triggers the full indexing pipeline
- [x] **2.8** Return progress updates (total files found, chunks indexed, time taken)

**✅ Checkpoint:** Sending a folder path to `/index` returns a summary: `{ files: 12, chunks: 87, time: "4.2s" }`. ChromaDB collection exists on disk.

---

## 📍 Phase 3 — RAG Retrieval Pipeline

> Goal: Given a question or topic, find the most relevant code chunks from ChromaDB.

- [x] **3.1** Create `backend/rag.py`
- [x] **3.2** Write a `retrieve(query, top_k)` function:
  - Embed the query using `nomic-embed-text`
  - Search ChromaDB for the top-K most similar chunks
  - Return chunks with their metadata and similarity scores
- [x] **3.3** Write a `build_prompt(question, chunks)` function:
  - Formats the retrieved code chunks into a clean context block
  - Appends the viva question
  - Adds a system instruction to Qwen: *"You are a viva examiner. Use only the provided code context."*
- [x] **3.4** Write a `ask_llm(prompt)` function:
  - Sends the prompt to `qwen3:8b` via Ollama
  - Streams the response back token-by-token
- [x] **3.5** Expose a POST `/ask` route in FastAPI:
  - Accepts `{ question: "...", session_id: "..." }`
  - Runs retrieve → build_prompt → ask_llm
  - Streams the response using FastAPI `StreamingResponse`

**✅ Checkpoint:** POST `/ask` with `"How does the Student class work?"` returns a streamed, context-aware answer from Qwen that references actual code from the uploaded project.

---

## 📍 Phase 4 — Viva Session Logic

> Goal: The AI automatically generates viva questions from the student's own code.

- [x] **4.1** Create `backend/viva.py`
- [x] **4.2** Write a `generate_question(session_id)` function:
  - Randomly picks a chunk from ChromaDB (prioritising functions and classes)
  - Sends it to Qwen with a prompt: *"Generate one viva question about this code that tests understanding."*
  - Returns the question
- [x] **4.3** Write an `evaluate_answer(question, student_answer, code_chunk)` function:
  - Sends the question + student's typed answer + original code to Qwen
  - Qwen returns: score (0–10), verdict (correct / partially correct / incorrect), and explanation
- [x] **4.4** Expose routes:
  - GET `/viva/question` — returns the next auto-generated question
  - POST `/viva/evaluate` — accepts the student's answer and returns evaluation
- [x] **4.5** Track question history in memory per session so the same chunk is not asked twice

**✅ Checkpoint:** Starting a viva session generates a fresh code-based question. Submitting an answer returns a score and explanation.

---

## 📍 Phase 5 — Session Management (Local)

> Goal: Track each viva session — questions asked, answers given, scores — without Firebase.

- [x] **5.1** Create `backend/session.py`
- [x] **5.2** Use a simple in-memory dictionary keyed by `session_id` (UUID) to store:
  - Project path
  - Start time
  - List of `{ question, student_answer, score, explanation }`
  - Overall score so far
- [x] **5.3** On session end, write the full session to a JSON file in `backend/sessions/<session_id>.json`
- [x] **5.4** Expose routes:
  - POST `/session/start` — creates session, triggers indexing, returns `session_id`
  - GET `/session/<id>` — returns current session state
  - POST `/session/<id>/end` — finalises session, generates summary report
- [x] **5.5** Generate a summary report at session end:
  - Total questions asked
  - Average score
  - Topics where the student was strong / weak
  - Overall recommendation

**✅ Checkpoint:** A complete viva session runs start to end. The JSON report file is saved with all Q&A and scores.

---

## 📍 Phase 6 — React Frontend Integration

> Goal: Connect all backend routes to the existing React UI.

- [x] **6.1** Add an API client utility in `src/utils/api.js` with base URL `http://localhost:8000`
- [x] **6.2** "Open Folder" in React → also calls POST `/session/start` with the folder path → receives `session_id`
- [x] **6.3** Show indexing progress in the Chat panel (files scanned, chunks indexed)
- [x] **6.4** Once indexed, the Chat panel switches to **Viva Mode**:
  - Display the auto-generated question
  - Show a text input for the student to type their answer
  - Submit button calls POST `/viva/evaluate`
  - Display score + explanation inline
  - "Next Question" button fetches the next question
- [x] **6.5** Show a live score tracker in the right panel (current score, questions remaining)
- [x] **6.6** At session end, display the full summary report in the editor pane as a readable markdown-style view
- [x] **6.7** Stream Qwen's responses using `fetch` with `ReadableStream` so answers appear token-by-token

**✅ Checkpoint:** Full end-to-end flow works in browser: open folder → indexing → viva questions → answers evaluated → final report shown.

---

## 📍 Phase 7 — Polish & Error Handling

> Goal: Make it robust and production-ready.

- [ ] **7.1** Handle unsupported file types gracefully (skip silently, log count)
- [ ] **7.2** Show error states in React if backend is unreachable
- [ ] **7.3** Add a timeout for Qwen responses (30 seconds max)
- [ ] **7.4** Validate that Ollama is running before starting a session (check `/health`)
- [ ] **7.5** Add a "Re-index" button in case the student modifies files mid-session
- [ ] **7.6** Support multiple programming languages:
  - Python ✅ (Tree-sitter native)
  - JavaScript / TypeScript ✅
  - Java ✅
  - C / C++ ✅
  - Others auto-detected from file extension
- [ ] **7.7** Write a `README_USAGE.md` explaining how to run the full system

**✅ Checkpoint:** The app handles edge cases cleanly. No crashes on bad input. All languages parse correctly.

---

## 📍 Phase 8 — Optional: Firebase Integration

> Add this only after Phase 7 is complete.

- [ ] **8.1** Create a Firebase project
- [ ] **8.2** Replace local session JSON with Firestore
- [ ] **8.3** Add Firebase Auth (Google sign-in) — connect to the existing "Continue with Google" button in the Chat panel
- [ ] **8.4** Store uploaded project metadata in Firestore (not the files themselves)
- [ ] **8.5** Use Firebase Storage for storing session reports
- [ ] **8.6** Enable cross-device session history

---

## 🗂️ Final Folder Structure (Target)

```
Viva Simulator/
├── antigravity-clone/          ← React frontend (already built)
│   ├── src/
│   │   ├── components/
│   │   └── utils/
│   └── package.json
│
├── backend/                    ← Python FastAPI backend (to build)
│   ├── main.py                 ← FastAPI app + all routes
│   ├── indexer.py              ← Tree-sitter + ChromaDB indexing
│   ├── rag.py                  ← Retrieval + prompt building + LLM call
│   ├── viva.py                 ← Question generation + answer evaluation
│   ├── session.py              ← Session tracking + report generation
│   ├── .env                    ← Config (model names, paths)
│   └── sessions/               ← Saved session JSON reports
│
└── README.md                   ← This file
```

---

## 🚦 Suggested Build Order

```
Phase 1 (Backend Foundation)
    ↓
Phase 2 (Indexing)
    ↓
Phase 3 (RAG)       ← Test with Postman / curl before touching React
    ↓
Phase 4 (Viva Logic)
    ↓
Phase 5 (Sessions)
    ↓
Phase 6 (React Integration)   ← Only after backend is fully working
    ↓
Phase 7 (Polish)
    ↓
Phase 8 (Firebase)  ← Optional
```

> 💡 **Rule:** Always test each phase with direct API calls (Postman or curl) before wiring it to React. This keeps debugging simple.

---

*Last updated: 2026-11-29*
