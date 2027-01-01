import os
import uuid
import json
import logging
import ast
import time
import re
from typing import List
from datetime import datetime

from fastapi import FastAPI, HTTPException, status, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, EmailStr, Field
from mangum import Mangum

from app.core.config import (
    settings, db, redis_client, lambda_client,
    Shared_llm, Groq_llm, OpenRouter_llm
)
from app.core.auth import (
    get_current_user, hash_password, verify_password,
    create_access_token, users_col, analyses_col, chats_col
)
from app.core.rag_engine import load_rag_chain, ask_question
from app.core.transcriber import transcribe_all
from app.core.vector_store import build_vector_store
from app.utils.audio_processor import (
    generate_s3_presigned_put_url,
    download_file_from_s3,
    process_local_input,
    upload_file_to_s3
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="TranscribeX Serverless API")

# --- CORS CONFIGURATION ---
origins = ["https://www.transcribex.me", "https://transcribex.me", "https://transcribex-nine.vercel.app"]
raw_origins = os.getenv("ALLOWED_ORIGINS")
if raw_origins:
    try:
        parsed_origins = ast.literal_eval(raw_origins)
        if isinstance(parsed_origins, list):
            origins = list(set(origins + [str(o) for o in parsed_origins]))
    except (ValueError, SyntaxError):
        extra_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
        origins = list(set(origins + extra_origins))

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

tasks_col = db[settings.TASKS_COLLECTION]

# --- RATE LIMITING (NAMESPACED FOR SHARED UPSTASH DB) ---
def check_rate_limit(user_id: str, endpoint: str):
    key = f"transcribex:ratelimit:{user_id}:{endpoint}"
    current_requests = redis_client.incr(key)
    if current_requests == 1:
        redis_client.expire(key, settings.RATE_LIMIT_WINDOW_SECONDS)
    if current_requests > settings.MAX_REQUESTS_PER_WINDOW:
        logger.warning(f"🚨 Rate limit breached for user {user_id} on {endpoint}.")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Max {settings.MAX_REQUESTS_PER_WINDOW} requests per {settings.RATE_LIMIT_WINDOW_SECONDS}s."
        )

# --- SCHEMAS ---
class AuthRequest(BaseModel):
    email: EmailStr
    password: str

class PresignedUrlRequest(BaseModel):
    filename: str
    content_type: str = "video/mp4"

class StartProcessingRequest(BaseModel):
    task_id: str
    s3_key: str
    language: str = "english"

class ChatRequest(BaseModel):
    task_id: str
    question: str

class VideoAnalysisSchema(BaseModel):
    title: str = Field(description="A concise catchy title for the video presentation.")
    summary: str = Field(description="A high-level comprehensive bullet-pointed outline paragraph summary.")
    action_items: List[str] = Field(description="A list of action items, technical assignments, or tasks.")
    key_decisions: List[str] = Field(description="A list of core architectures, frameworks chosen, or agreements resolved.")
    open_questions: List[str] = Field(description="A list of unresolved questions, confusing definitions, or follow-ups.")

# --- BACKGROUND PIPELINE (REPLACES CELERY WORKER) ---
def execute_safe_single_pass(transcript_str: str) -> VideoAnalysisSchema:
    prompt = f"""
    Analyze this video transcript and extract all metadata requirements cleanly.
    You MUST return your response as a valid JSON object matching this schema:
    {{
        "title": "Concise presentation title",
        "summary": "High-level outline summary paragraph",
        "action_items": ["item 1", "item 2"],
        "key_decisions": ["decision 1", "decision 2"],
        "open_questions": ["question 1"]
    }}

    Transcript:
    {transcript_str}
    """
    models_pool = [
        {"name": "Primary (OpenRouter Gemini)", "engine": Shared_llm, "structured": True},
        {"name": "Fallback 1 (Groq Llama 3.3)", "engine": Groq_llm, "structured": False},
        {"name": "Fallback 2 (OpenRouter Gemini)", "engine": OpenRouter_llm, "structured": True}
    ]
    last_error = None
    for node in models_pool:
        for attempt in range(2):
            try:
                logger.info(f"⚡ Structured extraction via {node['name']} (Attempt {attempt + 1})")
                if node["structured"]:
                    res = node["engine"].with_structured_output(VideoAnalysisSchema).invoke(prompt)
                    if res and getattr(res, "title", None):
                        return res
                else:
                    raw = node["engine"].invoke(prompt)
                    raw_text = raw.content if hasattr(raw, "content") else str(raw)
                    match = re.search(r"\{.*\}", raw_text, re.DOTALL)
                    if match:
                        parsed = json.loads(match.group(0))
                        return VideoAnalysisSchema(
                            title=parsed.get("title", "Video Analysis"),
                            summary=parsed.get("summary", ""),
                            action_items=parsed.get("action_items", []),
                            key_decisions=parsed.get("key_decisions", []),
                            open_questions=parsed.get("open_questions", [])
                        )
            except Exception as e:
                last_error = str(e)
                logger.warning(f"⚠️ {node['name']} failed: {last_error}")
                if attempt == 0:
                    time.sleep(2)
    raise RuntimeError(f"All LLM providers failed. Last error: {last_error}")

def run_background_video_pipeline(task_id: str, user_id: str, s3_key: str, language: str):
    file_ext = os.path.splitext(s3_key)[1].lower() or ".mp4"
    local_tmp_video = f"/tmp/{task_id}{file_ext}"
    chunks_created = []
    try:
        logger.info(f"⬇️ Downloading {s3_key} to {local_tmp_video}...")
        download_file_from_s3(s3_key, local_tmp_video)

        chunks_created = process_local_input(local_tmp_video)
        timestamped_segments = transcribe_all(chunks_created, language=language, chunk_minutes=10)
        if not timestamped_segments:
            raise ValueError("No transcript segments generated.")

        master_transcript_str = "\n".join([f"[{seg['start']}] {seg['text']}" for seg in timestamped_segments])
        estimated_tokens = len(master_transcript_str) // 4
        if estimated_tokens > settings.MAX_TRANSCRIPT_TOKENS:
            raise ValueError(f"Transcript (~{estimated_tokens} tokens) exceeds limit of {settings.MAX_TRANSCRIPT_TOKENS}.")

        s3_backed_keys = []
        for local_chunk in chunks_created:
            if os.path.exists(local_chunk):
                chunk_s3_key = f"chunks/{os.path.basename(local_chunk)}"
                upload_file_to_s3(local_chunk, chunk_s3_key)
                s3_backed_keys.append(chunk_s3_key)
                os.remove(local_chunk)

        build_vector_store(timestamped_segments, task_id=task_id)
        analysis = execute_safe_single_pass(master_transcript_str)

        analyses_col.insert_one({
            "_id": task_id,
            "user_id": user_id,
            "video_url": f"s3://{s3_key}",
            "title": analysis.title.strip(),
            "summary": analysis.summary.strip(),
            "action_items": "\n".join([f"- {str(i).strip()}" for i in analysis.action_items if str(i).strip()]),
            "key_decisions": "\n".join([f"- {str(i).strip()}" for i in analysis.key_decisions if str(i).strip()]),
            "open_questions": "\n".join([f"- {str(i).strip()}" for i in analysis.open_questions if str(i).strip()]),
            "s3_keys": s3_backed_keys,
            "created_at": datetime.utcnow()
        })
        tasks_col.update_one({"_id": task_id}, {"$set": {"status": "completed"}})
        logger.info(f"✅ Task {task_id} completed successfully.")
    except Exception as e:
        logger.error(f"❌ Task {task_id} failed: {str(e)}")
        tasks_col.update_one({"_id": task_id}, {"$set": {"status": "failed", "error": str(e)}})
    finally:
        if os.path.exists(local_tmp_video):
            os.remove(local_tmp_video)
        for c in chunks_created:
            if os.path.exists(c):
                os.remove(c)

# --- AUTH ENDPOINTS ---
@app.post("/api/auth/signup")
def signup(payload: AuthRequest):
    if users_col.find_one({"email": payload.email}):
        raise HTTPException(status_code=400, detail="An account with this email already exists.")
    users_col.insert_one({
        "email": payload.email,
        "hashed_password": hash_password(payload.password),
        "created_at": datetime.utcnow()
    })
    return {"message": "Account created successfully. You can now log in!"}

@app.post("/api/auth/login")
def login(payload: AuthRequest):
    user = users_col.find_one({"email": payload.email})
    if not user or not verify_password(payload.password, user["hashed_password"]):
        raise HTTPException(status_code=400, detail="Invalid email or password.")
    return {"access_token": create_access_token(data={"sub": user["email"]}), "token_type": "bearer"}

# --- SERVERLESS UPLOAD & PROCESSING ENDPOINTS ---
@app.post("/api/get-upload-url")
def get_upload_url(payload: PresignedUrlRequest, current_user: dict = Depends(get_current_user)):
    allowed_extensions = [".mp4", ".mkv", ".avi", ".mov", ".webm", ".mp3", ".wav", ".m4a"]
    file_ext = os.path.splitext(payload.filename)[1].lower()
    if file_ext not in allowed_extensions:
        raise HTTPException(status_code=400, detail="Unsupported file extension format.")

    task_id = str(uuid.uuid4())
    s3_key = f"uploads/{task_id}{file_ext}"
    upload_url = generate_s3_presigned_put_url(s3_key, payload.content_type)
    return {"task_id": task_id, "s3_key": s3_key, "upload_url": upload_url}

@app.post("/api/start-processing", status_code=status.HTTP_202_ACCEPTED)
def start_processing(payload: StartProcessingRequest, current_user: dict = Depends(get_current_user)):
    check_rate_limit(current_user["id"], "upload-video")

    tasks_col.insert_one({
        "_id": payload.task_id,
        "status": "processing",
        "created_at": datetime.utcnow()
    })

    # Asynchronously invoke this same Lambda function for background processing
    async_payload = {
        "async_task": "process_s3_video",
        "task_id": payload.task_id,
        "user_id": current_user["id"],
        "s3_key": payload.s3_key,
        "language": payload.language.lower().strip()
    }
    lambda_client.invoke(
        FunctionName=settings.LAMBDA_FUNCTION_NAME,
        InvocationType="Event",
        Payload=json.dumps(async_payload).encode("utf-8")
    )
    return {"task_id": payload.task_id, "status": "processing"}

# --- STATUS, HISTORY & CHAT ENDPOINTS ---
@app.get("/api/task-status/{task_id}")
async def get_task_status(task_id: str):
    task_info = tasks_col.find_one({"_id": task_id})
    if task_info:
        if task_info["status"] == "processing":
            return {"status": "processing"}
        if task_info["status"] == "failed":
            return {"status": "failed", "error": task_info.get("error")}

    record = analyses_col.find_one({"_id": task_id})
    if record:
        return {
            "status": "completed",
            "title": record["title"],
            "summary": record["summary"],
            "action_items": record["action_items"],
            "key_decisions": record["key_decisions"],
            "open_questions": record["open_questions"]
        }
    raise HTTPException(status_code=404, detail="Task or analysis entry not found.")

@app.get("/api/history")
def get_user_history(current_user: dict = Depends(get_current_user)):
    history = analyses_col.find({"user_id": current_user["id"]}).sort("created_at", -1)
    return [
        {
            "task_id": item["_id"],
            "title": item["title"],
            "video_url": item["video_url"],
            "created_at": item.get("created_at", datetime.utcnow()).strftime("%Y-%m-%d")
        } for item in history
    ]

@app.post("/api/chat")
async def chat_with_video(payload: ChatRequest, current_user: dict = Depends(get_current_user)):
    if not analyses_col.find_one({"_id": payload.task_id}):
        raise HTTPException(status_code=404, detail="Analysis context target not found.")
    try:
        rag_chain = load_rag_chain(task_id=payload.task_id)
        answer = await run_in_threadpool(ask_question, rag_chain, payload.question)
        chats_col.insert_many([
            {"analysis_id": payload.task_id, "sender": "user", "text": payload.question, "timestamp": datetime.utcnow()},
            {"analysis_id": payload.task_id, "sender": "ai", "text": answer, "timestamp": datetime.utcnow()}
        ])
        return {"answer": answer}
    except Exception as e:
        logger.error(f"Chat pipeline failed: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/chat-history/{task_id}")
def get_chat_history(task_id: str, current_user: dict = Depends(get_current_user)):
    if not analyses_col.find_one({"_id": task_id}):
        raise HTTPException(status_code=404, detail="Analysis profile not found.")
    messages = chats_col.find({"analysis_id": task_id}).sort("timestamp", 1)
    return [{"sender": msg["sender"], "text": msg["text"]} for msg in messages]

# --- AWS LAMBDA ENTRYPOINT ---
asgi_handler = Mangum(app, lifespan="off")

def handler(event, context):
    if isinstance(event, dict) and event.get("async_task") == "process_s3_video":
        run_background_video_pipeline(
            task_id=event["task_id"],
            user_id=event["user_id"],
            s3_key=event["s3_key"],
            language=event["language"]
        )
        return {"status": "background_task_finished"}
    return asgi_handler(event, context)