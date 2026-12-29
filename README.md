# 🌱 Krishi Saarthi

Krishi Saarthi is an AI-powered AgriTech platform designed to make agricultural knowledge, crop advisory and Uttarakhand government scheme information more accessible to farmers, students and rural communities. It combines a modern full-stack architecture with Retrieval-Augmented Generation (RAG), semantic search and Large Language Model (LLM) integration to deliver context-aware and informative responses. The platform aims to bridge the gap between complex agricultural information and practical, easy-to-understand guidance, particularly for the farming communities of Uttarakhand.

## 1. System Architecture & Implemented Pipelines

Krishi Saarthi follows a modular full-stack architecture consisting of a React frontend, FastAPI backend, relational database and an AI-powered retrieval and generation layer.

### 1.1 Retrieval-Augmented Generation (RAG) Pipeline

An implemented RAG pipeline retrieves relevant information from an agricultural and government-scheme knowledge base before passing contextual information to the LLM.

**Pipeline workflow:**

1. **Document Ingestion:** Collects PDF-based agricultural and Uttarakhand government scheme documents.
2. **Text Extraction:** Extracts document content, including support for scanned pages and OCR-based text extraction.
3. **Text Processing & Chunking:** Processes extracted content into structured, token-aware chunks with overlapping context.
4. **Embedding Generation:** Generates multilingual semantic embeddings using Sentence Transformers.
5. **Vector Storage:** Stores document embeddings and associated metadata in a persistent ChromaDB collection.
6. **Semantic Retrieval:** Retrieves relevant document sections based on the user's query.
7. **Context Augmentation:** Constructs relevant contextual information from retrieved documents.
8. **LLM Generation:** Passes the retrieved context and user query to Google Gemini to generate context-aware responses.

### 1.2 Document Processing & Vector Database Pipeline

The knowledge ingestion architecture includes:

- PDF text extraction using PDFPlumber and PyPDF.
- OCR support through Tesseract for scanned or corrupted text.
- Hindi and English document processing.
- Kruti Dev font conversion and text normalization support.
- Token-aware parent-child document chunking.
- Metadata preservation for document names, pages, departments and schemes.
- Persistent vector storage using ChromaDB.

The knowledge base currently covers approximately **700–800 pages of agricultural and government scheme documentation**.

### 1.3 Hybrid Semantic Search & Retrieval Architecture

The retrieval system combines dense vector similarity and lexical search to improve the relevance of retrieved information.

**Implemented components:**

- **Dense Retrieval:** Multilingual embeddings using `paraphrase-multilingual-MiniLM-L12-v2`.
- **Lexical Retrieval:** BM25-based keyword matching.
- **Hybrid Retrieval:** Combines dense and BM25 rankings using weighted Reciprocal Rank Fusion (RRF).
- **Query Understanding:** Identifies query intent, language and relevant scheme context.
- **Hinglish Support:** Offline Hinglish-to-Devanagari query transliteration.
- **Parent-Child Retrieval:** Uses granular child chunks while preserving broader parent-document context.
- **Cross-Encoder Reranking:** Optional multilingual reranking to improve retrieval relevance.

### 1.4 AI Chat & Response Generation Pipeline

The conversational architecture integrates the retrieval layer with Google Gemini.

**Workflow:**

1. Receives the user's query through the frontend.
2. Maintains previous conversation history.
3. Identifies whether the query requires government handbook retrieval.
4. Retrieves relevant knowledge from the vector database when applicable.
5. Applies system instructions and contextual information.
6. Generates the final response using Google Gemini.
7. Stores the conversation and response in PostgreSQL.

The assistant follows domain-specific instructions for agriculture, crop advisory and Uttarakhand government schemes.

### 1.5 Authentication & User Management Pipeline

- User registration and login.
- Password hashing and verification.
- JWT-based authentication and authorization.
- Protected user-specific conversation access.
- Authentication rate limiting.
- Persistent user and conversation records.

### 1.6 Database & Conversation Management

PostgreSQL is used for structured application data.

The database architecture manages:

- User accounts and authentication information.
- Chat conversations.
- Individual chat messages.
- Message timestamps and conversation history.

SQLAlchemy provides ORM-based database interaction, while Pydantic handles request validation and response schemas.

### 1.7 Evaluation & Retrieval Testing

The RAG system includes evaluation utilities to assess retrieval performance.

Implemented evaluation metrics include:

- Recall@1, Recall@5 and Recall@10.
- Mean Reciprocal Rank (MRR).
- Normalized Discounted Cumulative Gain (NDCG@5).
- Retrieval latency.
- Comparison of dense, BM25 and hybrid retrieval modes.

---

## 2. Programming Languages & Frameworks

### Programming Languages

| Language | Application |
|---|---|
| Python | Backend development, AI and RAG pipelines |
| TypeScript | Frontend application development |
| JavaScript | Frontend tooling and application logic |
| SQL | Relational database operations |
| HTML5 | Web application structure |
| CSS3 | Styling and responsive UI |

### Frontend Frameworks & Libraries

- **React** – Component-based frontend development.
- **TypeScript** – Type-safe application development.
- **Vite** – Frontend development server and build tooling.
- **Tailwind CSS** – Utility-first styling.
- **Material UI** – UI components and interface elements.
- **Radix UI** – Accessible and reusable UI primitives.
- **React Router** – Client-side navigation.
- **i18next** – English and Hindi localization.
- **React Markdown** – Markdown-based AI response rendering.
- **Motion** – UI animations and transitions.

### Backend Frameworks & Libraries

- **FastAPI** – REST API development.
- **SQLAlchemy** – ORM and database interaction.
- **Pydantic** – Data validation and serialization.
- **Uvicorn** – ASGI application server.
- **Python-JOSE** – JWT authentication.
- **pwdlib** – Password hashing and verification.

### AI & Machine Learning Libraries

- **Google Gen AI SDK** – Gemini LLM integration.
- **ChromaDB** – Persistent vector database.
- **Sentence Transformers** – Multilingual embedding generation.
- **Transformers** – Transformer-based model support.
- **PyTorch** – Machine learning model execution.
- **Rank-BM25** – Lexical information retrieval.
- **PDFPlumber / PyPDF** – PDF processing and extraction.
- **Pytesseract** – OCR-based text extraction.

---

## 3. Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | React, TypeScript, Tailwind CSS, Vite |
| Backend | Python, FastAPI |
| Relational Database | PostgreSQL |
| ORM | SQLAlchemy |
| Vector Database | ChromaDB |
| Embedding Model | Multilingual MiniLM |
| Retrieval | Dense Search, BM25, Weighted RRF |
| Optional Reranking | BAAI/bge-reranker-v2-m3 |
| LLM | Google Gemini |
| Authentication | JWT, Password Hashing |
| API Communication | REST API |
| Version Control | Git, GitHub |
| Frontend Deployment | Vercel |
| Backend Deployment | Render |
| Automation | GitHub Actions |

---

## 4. High-Level Architecture

```mermaid
flowchart TD
    A[User] --> B[React + TypeScript Frontend]
    B --> C[FastAPI Backend]

    C --> D[Authentication & User Management]
    C --> E[Chat Controller]

    E --> F{Handbook Query?}

    F -->|Yes| G[RAG Retrieval Pipeline]
    F -->|No| H[Gemini LLM]

    G --> I[Query Understanding]
    I --> J[Dense Vector Search + BM25]
    J --> K[Weighted RRF Fusion]
    K --> L[Optional Cross-Encoder Reranking]
    L --> M[Context Construction]
    M --> H

    H --> N[Context-Aware Response]
    N --> O[PostgreSQL Conversation Storage]
    O --> B

    P[PDF Knowledge Documents] --> Q[Document Ingestion]
    Q --> R[Extraction, OCR & Chunking]
    R --> S[Multilingual Embeddings]
    S --> T[(ChromaDB Vector Database)]
    T --> J
```

---

## 5. Project Directory Structure

```text
KRISHI-SAARTHI/
│
├── frontend/
│   ├── src/
│   │   ├── api/              # API integration
│   │   ├── app/
│   │   │   ├── components/   # UI components and pages
│   │   │   ├── context/      # Application contexts
│   │   │   └── utils/        # Frontend utilities
│   │   └── styles/           # Application styling
│   ├── package.json
│   ├── vite.config.ts
│   └── .env.example
│
├── fastapi_try/
│   ├── main.py               # FastAPI entry point
│   ├── requirement.txt       # Backend dependencies
│   │
│   └── src/
│       ├── ai/               # Gemini integration
│       ├── auth/             # Authentication
│       ├── chat/             # Chat and conversation logic
│       ├── databse/          # Database configuration
│       ├── rag/              # RAG and retrieval pipeline
│       │   ├── docs/         # Ingestion reports
│       │   ├── ingest.py     # PDF ingestion
│       │   ├── search.py     # Semantic search interface
│       │   ├── sementic.py   # Core retrieval implementation
│       │   ├── evaluate.py   # Retrieval evaluation
│       │   └── test_rag.py   # RAG testing
│       └── users/            # User management
│
├── .github/
│   └── workflows/
│       └── keep_alive.yml    # Backend health monitoring
│
└── README.md
```

---

## 6. Running the Project Locally

### Prerequisites

- Python 3.10+
- Node.js and npm
- PostgreSQL
- Git
- Tesseract OCR (if OCR functionality is required)

### 6.1 Backend Setup

**Step 1: Navigate to the backend directory.**

```powershell
cd fastapi_try
```

**Step 2: Create and activate a virtual environment.**

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

**Step 3: Install dependencies.**

```powershell
pip install -r requirement.txt
```

**Step 4: Configure environment variables.**

Create a `.env` file inside the `fastapi_try` directory.

```env
GEMINI_API_KEY=your_gemini_api_key
DATABASE_URL=postgresql://username:password@localhost:5432/krishi_saarthi
SECRET_KEY=your_secure_random_secret

ALLOWED_ORIGINS=http://localhost:5173

RAG_ENABLED=true
RAG_COLLECTION=krishi_knowledge_v2
RAG_PERSIST_DIRECTORY=src/rag/chroma_db
RAG_MODEL_NAME=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
RAG_RETRIEVAL_MODE=hybrid

RAG_RERANKER_ENABLED=false
RAG_RERANKER_MODEL=BAAI/bge-reranker-v2-m3
RAG_RERANKER_DEVICE=cpu
```

**Step 5: Start the backend server.**

```powershell
uvicorn main:app --reload
```

Backend URL:

`http://127.0.0.1:8000`

API documentation:

- `http://127.0.0.1:8000/docs`
- `http://127.0.0.1:8000/redoc`

### 6.2 Frontend Setup

Open another terminal.

**Step 1: Navigate to the frontend directory.**

```powershell
cd frontend
```

**Step 2: Install dependencies.**

```powershell
npm install
```

**Step 3: Configure the backend API URL.**

Create a `.env` file inside the frontend directory.

```env
VITE_API_URL=http://localhost:8000
```

**Step 4: Start the frontend development server.**

```powershell
npm run dev
```

Frontend URL:

`http://localhost:5173`

---

## 7. RAG Knowledge Base Ingestion

To add new agricultural or government scheme PDF documents to the vector database:

Navigate to the backend directory and run:

```powershell
python -m src.rag.ingest path\to\your\pdf_or_directory
```

The ingestion process extracts document content, processes it into chunks, generates embeddings and stores them in the persistent ChromaDB collection.

### Testing Semantic Search

```powershell
python -m src.rag.search "किसान पेंशन योजना की पात्रता क्या है?"
```

### Evaluating Retrieval Performance

```powershell
python -m src.rag.evaluate path\to\evaluation_dataset.json
```

---

## 8. Deployment & Automation

The project uses a separated frontend and backend deployment architecture.

- **Frontend:** Vercel.
- **Backend:** Render.
- **Database:** PostgreSQL.
- **Backend Monitoring:** GitHub Actions periodically pings the backend health endpoint to help maintain service availability.

The backend exposes health and readiness endpoints:

- `/health` – Application health check.
- `/ready` – Application and database readiness check.

---

## 9. Future Scope

- Expand the agricultural knowledge base with more regional datasets.
- Improve retrieval quality through additional evaluation and reranking.
- Expand regional language support.
- Introduce image-based crop disease identification.
- Integrate weather and location-aware agricultural recommendations.
- Develop more personalized agricultural advisory workflows.
- Expand access to verified government schemes and agricultural services.

---

**Krishi Saarthi – Bridging Agricultural Knowledge and Intelligent Technology.** 🌱
