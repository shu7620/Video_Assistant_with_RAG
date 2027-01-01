import os
from pymongo import MongoClient
from dotenv import load_dotenv
import boto3
import redis

from langchain_mistralai import ChatMistralAI
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI

load_dotenv()

class Settings:
    ALLOWED_ORIGINS: list = [
        origin.strip()
        for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
    ]

    MONGO_URI: str = os.getenv("MONGO_URI")
    DB_NAME: str = "video_assistant_db"
    VECTORS_COLLECTION: str = "vectors"
    TASKS_COLLECTION: str = "tasks"

    AWS_STORAGE_BUCKET_NAME: str = os.getenv("AWS_STORAGE_BUCKET_NAME", "transcribex-media-storage-production")
    AWS_DEFAULT_REGION: str = os.getenv("AWS_DEFAULT_REGION", "ap-southeast-2")

    # Upstash Redis (must start with rediss:// for TLS)
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    # Cost & Rate Limit Guardrails
    MAX_TRANSCRIPT_TOKENS: int = 30000
    MAX_REQUESTS_PER_WINDOW: int = 5
    RATE_LIMIT_WINDOW_SECONDS: int = 60

    # Auto-populated by AWS Lambda runtime
    LAMBDA_FUNCTION_NAME: str = os.getenv("AWS_LAMBDA_FUNCTION_NAME", "")

settings = Settings()

mongo_client = MongoClient(settings.MONGO_URI, maxPoolSize=50, minPoolSize=10)
db = mongo_client[settings.DB_NAME]

# Centralized Redis client (compatible with Upstash rediss:// TLS)
redis_client = redis.Redis.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    socket_timeout=5,
    socket_connect_timeout=5
)

s3_client = boto3.client("s3", region_name=settings.AWS_DEFAULT_REGION)
lambda_client = boto3.client("lambda", region_name=settings.AWS_DEFAULT_REGION)

# 1. Primary Model: OpenRouter Free Tier (Google Gemma 4 31B - 262K context, tool/JSON support)
#    Alternatives: "z-ai/glm-5.3:free" (1M context) or "openrouter/free" (auto-router)
Shared_llm = ChatOpenAI(
    model="google/gemma-4-31b-it:free",
    openai_api_key=os.getenv("OPENROUTER_API_KEY"),
    openai_api_base="https://openrouter.ai/api/v1",
    temperature=0.3,
    max_tokens=2000,
    max_retries=3,
    timeout=60.0
)

# 2. Fallback 1 Model: Groq (OpenAI GPT-OSS 120B)
Groq_llm = ChatGroq(
    model="openai/gpt-oss-120b",
    groq_api_key=os.getenv("GROQ_API_KEY"),
    temperature=0.3,
    max_tokens=2000,
    max_retries=3,
    timeout=60.0
)

# 3. Fallback 2 Model: Mistral AI (Distinct 3rd provider)
OpenRouter_llm = ChatMistralAI(
    model="mistral-small-latest",
    mistral_api_key=os.getenv("MISTRAL_API_KEY"),
    temperature=0.3,
    max_tokens=2000,
    max_retries=3,
    timeout=60.0
)

Correction_llm = ChatMistralAI(
    model="mistral-small-latest",
    mistral_api_key=os.getenv("MISTRAL_API_KEY"),
    temperature=0.0,
    max_tokens=500,
    max_retries=3,
    timeout=30.0
)