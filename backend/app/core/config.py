import os
from pymongo import MongoClient
from dotenv import load_dotenv
import boto3
import redis

from langchain_openai import ChatOpenAI
from langchain_groq import ChatGroq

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

# 1. Primary: Z.ai GLM 5.3 Free (Decart host, 1M context, tool/JSON support)
Shared_llm = ChatOpenAI(
    model="z-ai/glm-5.3:free",
    openai_api_key=os.getenv("OPENROUTER_API_KEY"),
    openai_api_base="https://openrouter.ai/api/v1",
    temperature=0.3,
    max_tokens=2000,
    max_retries=2,
    timeout=60.0
)

# 2. Fallback 1: NVIDIA Nemotron 3.5 Lightning Free (NVIDIA host, 1M context, no Groq 8K TPM cap)
Groq_llm = ChatOpenAI(
    model="nvidia/nemotron-3.5-lightning:free",
    openai_api_key=os.getenv("OPENROUTER_API_KEY"),
    openai_api_base="https://openrouter.ai/api/v1",
    temperature=0.3,
    max_tokens=2000,
    max_retries=2,
    timeout=60.0
)

# 3. Fallback 2: OpenRouter Free Models Router (auto-selects any available free model)
OpenRouter_llm = ChatOpenAI(
    model="openrouter/free",
    openai_api_key=os.getenv("OPENROUTER_API_KEY"),
    openai_api_base="https://openrouter.ai/api/v1",
    temperature=0.3,
    max_tokens=2000,
    max_retries=2,
    timeout=60.0
)

# Lightweight query normalizer (fits easily within Groq's 8,000 TPM limit)
Correction_llm = ChatGroq(
    model="openai/gpt-oss-120b",
    groq_api_key=os.getenv("GROQ_API_KEY"),
    temperature=0.0,
    max_tokens=300,
    max_retries=2,
    timeout=30.0
)