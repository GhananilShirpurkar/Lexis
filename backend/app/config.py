from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/lexis"
    REDIS_URL: str = "redis://localhost:6379/0"
    
    # JWT Auth Configuration (Task 1.7.1 placeholders)
    JWT_SECRET: str = "development_secret_key_to_be_replaced_in_production_environments"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    
    # S3 Storage (Tigris) Configuration
    S3_BUCKET_NAME: str = "lexis"
    ENDPOINT_URL_S3: str = "https://fly.storage.tigris.dev"
    TIGRIS_ACCESS_KEY_ID: str = ""
    TIGRIS_SECRET_KEY: str = ""
    FORCE_MOCK_S3: bool = False
    FORCE_MOCK_LLM: bool = False
    
    # LLM API configuration options
    GEMINI_API_KEY: str = ""
    GROQ_API_KEY: str = ""

    # CORS configuration
    CORS_ORIGINS: str = ""

    # Tavily Web Search configuration
    TAVILY_API_KEY: str = ""
    TAVILY_MAX_RESULTS: int = 3
    TAVILY_SEARCH_DEPTH: str = "basic"
    TAVILY_TOKEN_CAP: int = 1500

    # Rate Limiting configuration options
    RATE_LIMIT_LOGIN_IP_LIMIT: int = 20
    RATE_LIMIT_LOGIN_IP_WINDOW: int = 3600
    RATE_LIMIT_LOGIN_EMAIL_LIMIT: int = 5
    RATE_LIMIT_LOGIN_EMAIL_WINDOW: int = 900

    # Document upload rate limiting (per IP, sliding window)
    RATE_LIMIT_UPLOAD_IP_LIMIT: int = 10
    RATE_LIMIT_UPLOAD_IP_WINDOW: int = 3600

    # Local index storage path configuration
    STORAGE_INDICES_DIR: str = "storage/indices"

    # Hybrid Retrieval & Re-ranking (v1.2)
    HYBRID_SEARCH_ENABLED: bool = True
    RETRIEVAL_MODE: str = "hybrid"  # "hybrid" | "dense" | "bm25"
    DENSE_WEIGHT: float = 0.5
    BM25_WEIGHT: float = 0.5
    RRF_K: int = 60
    RETRIEVAL_CANDIDATE_K: int = 15
    RERANK_ENABLED: bool = True
    RERANK_MODEL: str = "ms-marco-MiniLM-L-12-v2"
    RERANK_CACHE_DIR: str = "storage/models/flashrank"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    GEMINI_EMBEDDING_DIM: int = 768

    # Chunking defaults (overridable per-user via settings)
    RETRIEVAL_CHUNK_SIZE: int = 512
    RETRIEVAL_CHUNK_OVERLAP: int = 128

    # Optional Elasticsearch Sparse BM25 Backend (falls back to in-memory BM25Okapi)
    ELASTICSEARCH_ENABLED: bool = False
    ELASTICSEARCH_URL: str = ""
    ELASTICSEARCH_API_KEY: str = ""
    ELASTICSEARCH_INDEX: str = "lexis-chunks"

    # Context budget for RAG prompts (tokens)
    MAX_CONTEXT_TOKENS: int = 12000

    # Semantic Caching (v1.3)
    SEMANTIC_CACHE_ENABLED: bool = True
    SEMANTIC_CACHE_THRESHOLD: float = 0.92
    SEMANTIC_CACHE_TTL_SECONDS: int = 3600
    SEMANTIC_CACHE_MAX_ENTRIES_PER_SCOPE: int = 100

    # Dynamic semantic cache threshold tuning (v2.0)
    DYNAMIC_CACHE_THRESHOLD_ENABLED: bool = True
    DYNAMIC_CACHE_LOW_HIT_RATE: float = 0.05
    DYNAMIC_CACHE_HIGH_HIT_RATE: float = 0.40
    DYNAMIC_CACHE_ADJUSTMENT: float = 0.02
    DYNAMIC_CACHE_MIN_THRESHOLD: float = 0.80
    DYNAMIC_CACHE_MAX_THRESHOLD: float = 0.99

    # Agentic Query Routing (v1.4)
    AGENTIC_ROUTING_ENABLED: bool = True
    AGENTIC_MAX_SUB_QUERIES: int = 4
    AGENTIC_PLANNER_TIMEOUT_SECONDS: float = 8.0

    # Query Expansion (v2.0)
    QUERY_EXPANSION_ENABLED: bool = True
    QUERY_EXPANSION_MAX_REWRITES: int = 2
    QUERY_EXPANSION_SYNONYM_ONLY: bool = True  # deterministic, no LLM call

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()
