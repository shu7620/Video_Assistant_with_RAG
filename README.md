# 🎥 TranscribeX – AI-Powered Media Intelligence Platform

<p align="center">
  <img src="https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi" />
  <img src="https://img.shields.io/badge/React-Frontend-61DAFB?logo=react" />
  <img src="https://img.shields.io/badge/AWS_Lambda-Serverless-FF9900?logo=awslambda" />
  <img src="https://img.shields.io/badge/Amazon_S3-Storage-569A31?logo=amazons3" />
  <img src="https://img.shields.io/badge/MongoDB_Atlas-Vector_DB-47A248?logo=mongodb" />
  <img src="https://img.shields.io/badge/Upstash_Redis-Rate_Limiting-00E9A3?logo=redis" />
  <img src="https://img.shields.io/badge/RAG-LangChain-orange" />
  <img src="https://img.shields.io/badge/CI/CD-GitHub_Actions-2088FF?logo=githubactions" />
</p>

<p align="center">
  <a href="https://www.transcribex.me/">🌐 Live Demo</a> •
  <a href="https://transcribex-nine.vercel.app/">▲ Vercel Mirror</a>
</p>

Transform uploaded audio and video files into searchable knowledge using **serverless AI transcription**, **structured summarization**, **semantic vector search**, and **timestamped conversational RAG**.

🌐 **Live Application:** https://www.transcribex.me/

---

## 📌 Overview

TranscribeX is an end-to-end, **serverless AI Media Assistant** deployed on **containerized AWS Lambda**. Users upload videos or audio files directly to **Amazon S3** via presigned URLs, triggering an asynchronous processing pipeline that transcribes, indexes, and summarizes the media so users can immediately chat with their content.

The platform automatically:

- Accepts large media uploads directly to **Amazon S3** (bypassing Lambda's 6 MB payload limit)
- Triggers **asynchronous Lambda self-invocation** for non-blocking background processing
- Converts and chunks audio inside ephemeral `/tmp` storage using **FFmpeg**
- Generates timestamped transcripts via **Groq Cloud (Whisper v3)** for English and **Sarvam AI (`saaras:v3`)** for Hindi/Hinglish
- Produces structured JSON summaries using a **multi-host free-tier LLM fallback chain**
- Embeds transcript chunks with **HuggingFace (`all-MiniLM-L6-v2`)** and stores them in **MongoDB Atlas Vector Search**
- Enables **timestamp-cited conversational RAG** with query normalization and **FlashRank reranking**
- Enforces cost-protection guardrails via **Upstash Redis** rolling-window rate limiting and token limits

---

## 🚀 Highlights

- ⚡ **100% Serverless Backend:** Containerized FastAPI on **AWS Lambda** (`Mangum` + `awslambdaric`) via **Amazon ECR** — scales to zero with near-$0 idle cost
- 📤 **Direct S3 Presigned PUT Uploads:** Frontend uploads media straight to Amazon S3, bypassing Lambda's 6 MB HTTP payload cap
- 🔄 **Async Lambda Self-Invocation:** Event-driven `boto3` background execution (`InvocationType="Event"`) inside ephemeral `/tmp` storage
- 🎙️ **Bilingual Transcription Pipeline:** **Groq Cloud (`whisper-large-v3`)** for English & **Sarvam AI (`saaras:v3`)** for Hindi/Hinglish with exponential backoff retry
- 🧠 **Fault-Tolerant LLM Fallback Chain:** Multi-host failover across **OpenRouter** (`z-ai/glm-5.3:free`, `nvidia/nemotron-3.5-lightning:free`, `openrouter/free`) with **Groq** (`openai/gpt-oss-120b`) handling lightweight query normalization
- 🔍 **Hybrid RAG Pipeline:** Pre-filtered **MongoDB Atlas Vector Search** (`analysis_id` scoping) + **FlashRank** cross-encoder reranking
- 🛡️ **Cost & Abuse Guardrails:** Namespaced **Upstash Redis** TLS rolling-window rate limiting (5 req / 60s) and a 30,000-token transcript ceiling
- 🔐 **Auth & Security:** **Argon2id** password hashing, **JWT** authentication, and isolated per-user analysis/chat history
- 🔁 **Automated CI/CD:** **GitHub Actions** builds the Linux/AMD64 image, pushes to **ECR**, and updates the Lambda function on every push

---

## ✨ Key Features

### 🎬 Direct-to-S3 Media Uploads
Supports `.mp4`, `.mkv`, `.avi`, `.mov`, `.webm`, `.mp3`, `.wav`, and `.m4a` files up to **500 MB**. Files stream directly from the browser to **Amazon S3** using short-lived presigned `PUT` URLs with strict `Content-Type` matching.

### 🎙️ Language-Aware Cloud Transcription
- **English:** Routed to **Groq Cloud LPU (`whisper-large-v3`)** with `verbose_json` segment timestamps and progressive HTTP `429` retry handling.
- **Hinglish / Hindi:** Split into ≤25-second slices and routed to **Sarvam AI (`saaras:v3`)** in translation mode with normalized timestamps.

### 🧠 Structured AI Summarization
Single-pass extraction produces a validated `VideoAnalysisSchema` JSON output containing:
- **Title**
- **Executive Summary**
- **Action Items**
- **Key Decisions**
- **Open Questions**

### 💬 Timestamped Conversational RAG
Users can ask follow-up questions in natural language. Responses cite exact **`[MM:SS]`** transcript timestamps when found in the video, and clearly flag `[Source: Assistant General Knowledge]` when answering beyond the transcript.

#### Example Questions
```text
What are the key points discussed?
Explain Graph Neural Networks in simple terms.
Summarize the training process with timestamps.
What datasets were used?
List all action items mentioned.
```

### 🗂️ Persistent Analysis & Chat History
All processed analyses, transcript metadata, S3 chunk keys, and conversation threads are stored in **MongoDB Atlas** so users can revisit any past video and continue chatting.

---

## 🏗️ Serverless System Architecture

```text
                       ┌───────────────────────────┐
                       │    React.js Frontend      │
                       │    (Vite + Vercel)        │
                       └──────┬─────────────┬──────┘
                              │             │
      1. Presigned PUT URL    │             │ 2. Direct Media Upload
         & API Requests       │             │    (Bypasses 6 MB Limit)
                              ▼             ▼
          ┌────────────────────────┐   ┌─────────────────────────┐
          │   AWS Lambda (API)     │   │      Amazon S3          │
          │   FastAPI + Mangum     │   │ transcribex-media-      │
          │   + Upstash Redis      │   │ storage-production      │
          │     Rate Limiting      │   └────────────┬────────────┘
          └───────────┬────────────┘                │
                      │ 3. Async Self-Invoke        │ 4. Download to /tmp
                      │    (InvocationType="Event") │
                      ▼                             ▼
          ┌──────────────────────────────────────────────────────┐
          │         AWS Lambda (Background Worker Mode)          │
          │  FFmpeg Chunking (/tmp) → Groq / Sarvam STT →        │
          │  HuggingFace Embeddings → LLM Single-Pass Summary    │
          └──────┬─────────────────────┬──────────────────┬──────┘
                 │                     │                  │
                 ▼                     ▼                  ▼
      ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐
      │  MongoDB Atlas   │  │ OpenRouter /     │  │  Groq & Sarvam   │
      │  Vector Search   │  │ Multi-Host LLMs  │  │  Speech-to-Text  │
      └──────────────────┘  └──────────────────┘  └──────────────────┘
```

---

## 🔄 Complete Workflow

### 1. Request Presigned URL
Authenticated user selects a media file. Frontend calls `POST /api/get-upload-url`, which validates the extension and returns a temporary S3 `PUT` URL, `s3_key`, and `task_id`.

### 2. Direct Upload to Amazon S3
The browser uploads the media file directly to `transcribex-media-storage-production` via HTTP `PUT`, keeping heavy payloads completely off Lambda.

### 3. Rate Limit Check & Async Dispatch
Frontend calls `POST /api/start-processing`. Lambda checks the user's rolling window in **Upstash Redis** (`transcribex:ratelimit:{user_id}:{endpoint}`), writes `"processing"` to MongoDB, triggers itself asynchronously via `boto3.client("lambda").invoke(InvocationType="Event")`, and immediately returns `202 Accepted`.

### 4. Audio Extraction & Chunking (`/tmp`)
The background Lambda downloads the file into ephemeral `/tmp` storage, converts it to **16kHz mono WAV** via **FFmpeg**, and splits long audio into **10-minute overlapping chunks** (0.5-minute overlap).

### 5. Speech-to-Text Transcription
Chunks are transcribed via **Groq Cloud (`whisper-large-v3`)** or **Sarvam AI (`saaras:v3`)** with global timestamp offsets preserved. Chunks are archived to S3 and local `/tmp` files are cleaned up immediately.

### 6. Vector Embedding & Indexing
Transcript segments (~500-char chunks with timestamp metadata) are embedded using **HuggingFace `all-MiniLM-L6-v2`** (singleton cached inside `/tmp/huggingface`) and stored in **MongoDB Atlas Vector Search** (`vector_index`).

### 7. Single-Pass Structured Summarization
The full transcript (capped at 30,000 estimated tokens) runs through a 3-tier fallback chain to extract `title`, `summary`, `action_items`, `key_decisions`, and `open_questions`, saved to MongoDB.

### 8. Conversational RAG Querying
```text
User Question
    ↓
Groq Query Normalization (openai/gpt-oss-120b)
    ↓
MongoDB Atlas $vectorSearch (filtered by analysis_id, top 10)
    ↓
FlashRank Cross-Encoder Reranking (top 4)
    ↓
OpenRouter Free-Tier LLM
    ↓
Timestamp-Cited Grounded Response
```

---

## 🛠️ Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React.js, Vite, Tailwind CSS, Vercel |
| **Backend** | FastAPI, Python 3.11, Mangum, `awslambdaric`, Pydantic |
| **Cloud & Serverless** | AWS Lambda (Container Image), Amazon ECR, Amazon S3 (Presigned URLs), CloudWatch Logs |
| **Databases & Caching** | MongoDB Atlas (Document DB + Vector Search), Upstash Redis (TLS Rate Limiting) |
| **AI, STT & RAG** | LangChain, Groq Cloud (`whisper-large-v3`, `openai/gpt-oss-120b`), Sarvam AI (`saaras:v3`), OpenRouter (`z-ai/glm-5.3:free`, `nvidia/nemotron-3.5-lightning:free`, `openrouter/free`), HuggingFace (`all-MiniLM-L6-v2`), FlashRank |
| **Media Processing** | FFmpeg, `pydub` |
| **Security** | JWT (`PyJWT`), Argon2id (`passlib`/`argon2-cffi`), IAM Execution Roles, S3 CORS |
| **CI/CD & Containerization** | Docker, GitHub Actions |

---

## 📂 Project Structure

```text
Video_Assistant_with_RAG/
├── .github/
│   └── workflows/
│       └── main.yml             # Automated ECR build & AWS Lambda deployment
├── backend/
│   ├── app/
│   │   ├── core/
│   │   │   ├── auth.py          # Argon2id hashing, JWT & user lookups
│   │   │   ├── config.py        # MongoDB, Upstash Redis, S3, Lambda & LLM fallback config
│   │   │   ├── normalizer.py    # Lightweight query normalization (Groq)
│   │   │   ├── rag_engine.py    # Atlas $vectorSearch + FlashRank reranking chain
│   │   │   ├── transcriber.py   # Groq Whisper v3 & Sarvam AI STT pipelines
│   │   │   └── vector_store.py  # Lazy singleton HuggingFace embeddings & indexing
│   │   ├── utils/
│   │   │   └── audio_processor.py # S3 presigned PUT/GET helpers & FFmpeg chunking (/tmp)
│   │   └── main.py              # FastAPI app, async worker router & Mangum handler
│   ├── Dockerfile               # Lean Lambda image with FFmpeg & awslambdaric
│   ├── .dockerignore
│   └── Requirements.txt
└── frontend/
    └── src/
        └── App.jsx              # 3-step presigned S3 upload, polling & RAG chat UI
```

---

## ⚙️ Environment Variables (AWS Lambda)

| Variable | Description |
| :--- | :--- |
| `MONGO_URI` | MongoDB Atlas connection string |
| `REDIS_URL` | Upstash Redis TLS URL (`rediss://...`) |
| `AWS_STORAGE_BUCKET_NAME` | Target S3 bucket (`transcribex-media-storage-production`) |
| `JWT_SECRET_KEY` | Secret key for signing JWT access tokens |
| `ALLOWED_ORIGINS` | Comma-separated frontend origins for CORS |
| `OPENROUTER_API_KEY` | API key for primary & fallback OpenRouter LLMs |
| `GROQ_API_KEY` | API key for Whisper v3 transcription & query normalization |
| `SARVAM_API_KEY` | API key for Hindi/Hinglish speech-to-text |
| `SARVAM_STT_MODEL` | Sarvam model slug (`saaras:v3`) |
| `HUGGINGFACE_API_TOKEN` | Optional token for HuggingFace Hub access |

*(AWS automatically injects `AWS_DEFAULT_REGION` and `AWS_LAMBDA_FUNCTION_NAME` at runtime.)*

---

## 🔒 Security & Cost Features

- **Argon2id** password hashing & **JWT** bearer token authentication
- **IAM Least-Privilege Execution Role** for S3, CloudWatch, and Lambda self-invocation
- **Strict S3 CORS Policy** scoped to production frontend domains
- **Namespaced Upstash Redis Rate Limiting** (5 requests / 60s per user per endpoint)
- **30,000-Token Transcript Guardrail** to prevent runaway LLM costs
- **Ephemeral `/tmp` Cleanup** in `finally` blocks after every background run

---

## 🚀 Future Enhancements

- Multi-language transcription expansion
- PDF & Markdown summary export
- Speaker diarization
- Video chapter generation
- Multi-video semantic search across a user's vault

---

## 👨‍💻 Author

**Shubham Mandal**  
MCA Student at NIT Raipur | AI & Full Stack Developer  

Passionate about building production-grade, cost-optimized AI systems using **FastAPI, LangChain, RAG, Vector Databases, Serverless AWS Lambda, and CI/CD**.

---

⭐ *If you found this project useful, consider giving it a star!*