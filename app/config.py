"""Application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the ResolveIQ Python AI microservice."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Groq LLM configuration (model name must remain configurable)
    groq_api_key: SecretStr | None = Field(default=None, alias="GROQ_API_KEY")
    groq_model: str = Field(default="llama-3.3-70b-versatile", alias="GROQ_MODEL")
    groq_temperature: float = Field(default=0.1, ge=0.0, le=2.0, alias="GROQ_TEMPERATURE")
    groq_timeout_seconds: float = Field(default=30.0, gt=0.0, alias="GROQ_TIMEOUT_SECONDS")

    # Embedding & ChromaDB vector store
    embedding_model: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2",
        alias="EMBEDDING_MODEL",
    )
    chroma_persist_dir: str = Field(default="./chroma_db", alias="CHROMA_PERSIST_DIR")
    chroma_collection_name: str = Field(
        default="resolveiq_knowledge",
        alias="CHROMA_COLLECTION_NAME",
    )

    # Confidence & similarity thresholds
    classification_confidence_threshold: float = Field(
        default=0.65,
        ge=0.0,
        le=1.0,
        alias="CLASSIFICATION_CONFIDENCE_THRESHOLD",
    )
    retrieval_similarity_threshold: float = Field(
        default=0.50,
        ge=0.0,
        le=1.0,
        alias="RETRIEVAL_SIMILARITY_THRESHOLD",
    )
    duplicate_similarity_threshold: float = Field(
        default=0.82,
        ge=0.0,
        le=1.0,
        alias="DUPLICATE_SIMILARITY_THRESHOLD",
    )
    recommendation_confidence_threshold: float = Field(
        default=0.65,
        ge=0.0,
        le=1.0,
        alias="RECOMMENDATION_CONFIDENCE_THRESHOLD",
    )

    # Service authentication (optional in dev; enforced when set)
    service_api_key: SecretStr | None = Field(default=None, alias="AI_SERVICE_API_KEY")

    # Service & versioning metadata
    service_name: str = "resolveiq-ai"
    service_version: str = "0.1.0"
    pipeline_version: str = "1.0"
    taxonomy_version: str = "1.0.0"
    prompt_version: str = "1.0.0"
    app_env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    api_prefix: str = Field(default="/api/v1", alias="API_PREFIX")

    def has_groq_api_key(self) -> bool:
        """Return True when a non-empty Groq API key is configured."""
        return bool(self.groq_api_key and self.groq_api_key.get_secret_value().strip())

    def get_groq_api_key(self) -> str:
        """Return the raw Groq API key or raise ValueError if missing."""
        if not self.has_groq_api_key():
            raise ValueError("GROQ_API_KEY is not configured.")
        assert self.groq_api_key is not None
        return self.groq_api_key.get_secret_value().strip()


    def has_service_api_key(self) -> bool:
        """Return True when backend API key authentication is enabled."""
        return bool(self.service_api_key and self.service_api_key.get_secret_value().strip())

    def get_service_api_key(self) -> str:
        """Return the configured backend service API key."""
        if not self.has_service_api_key():
            raise ValueError("AI_SERVICE_API_KEY is not configured.")
        assert self.service_api_key is not None
        return self.service_api_key.get_secret_value().strip()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
