from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

class Settings(BaseSettings):
    # LLM Configuration
    llm_provider: str = Field(default="ollama", description="Provider for LLM (e.g. ollama, openai, gemini)")
    llm_model_name: str = Field(default="qwen2.5:7b")
    llm_base_url: str = Field(default="http://localhost:11434/v1")
    llm_max_rpm: Optional[int] = Field(
        default=None,
        description="Max outbound LLM/Vision requests per minute across threads; None=auto (12 for gemini, 28 for groq, 0=unlimited for ollama/openai), 0=disable",
    )
    llm_max_retries: int = Field(
        default=3,
        ge=0,
        le=10,
        description="Max smart retries for transient 429/503/timeout LLM errors",
    )
    ingestion_temperature: float = Field(default=0.0)
    ingestion_top_p: float = Field(default=0.2)
    ingestion_max_token: int = Field(default=2048)
    learning_temperature: float = Field(default=0.3)
    learning_top_p: float = Field(default=0.7)
    learning_max_token: int = Field(default=4096)
    qa_temperature: float = Field(default=0.3)
    qa_top_p: float = Field(default=0.7)
    qa_max_token: int = Field(default=2048)

    # API Keys for Cloud Deployment (single key or comma-separated keys)
    groq_api_key: str = Field(default="")
    google_api_key: str = Field(default="")
    openai_api_key: str = Field(default="")
    anthropic_api_key: str = Field(default="")
    deepseek_api_key: str = Field(default="")

    # Qdrant Vector DB Configuration
    qdrant_host: str = Field(default="localhost")
    qdrant_port: int = Field(default=6333)
    qdrant_api_key: str = Field(default="")
    vector_collection_name: str = Field(default="math_curriculum_v4")

    # Neo4j Graph DB Configuration
    neo4j_uri: str = Field(default="bolt://localhost:7687")
    neo4j_user: str = Field(default="neo4j")
    neo4j_password: str = Field(default="ExpertMentor2026")

    # Multi-Agent Runtime Configuration
    critic_enabled: bool = Field(default=True)
    stream_agent_outputs: bool = Field(default=True)
    local_data_dir: str = Field(default="data")

    # Public web demo: blocks destructive routes, caps uploads, serves the built frontend
    demo_mode: bool = Field(default=False)

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

settings = Settings()
