from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]

class Settings(BaseSettings):
    # ========== Основные настройки проекта ==========
    PROJECT_NAME: str = "LMO_RAG"
    VERSION: str = "0.1.0"

    # ========== PostgreSQL ==========
    POSTGRES_HOST: str
    POSTGRES_PORT: int
    POSTGRES_DB: str
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str

    # ========== Qdrant ==========
    QDRANT_HOST: str
    QDRANT_PORT: int
    QDRANT_COLLECTION_NAME: str = "documents"      # имя коллекции в Qdrant

    # ========== Redis ==========
    REDIS_HOST: str
    REDIS_PORT: int

    # ========== Файловое хранилище ==========
    STORAGE_ROOT: Path = BASE_DIR / "storage"

    # ========== LM Studio (LLM для метаданных) ==========
    LMSTUDIO_URL: str = "ws://localhost:1234"
    METADATA_EXTRACTION_MODEL: str = "qwen/qwen3-30b-a3b-2507"
    METADATA_OPTIMIZATION_MODEL: str = "qwen/qwen3-30b-a3b-2507"
    METADATA_TEMPERATURE: float = 0.2
    METADATA_REPEAT_PENALTY: float = 1.1
    METADATA_MAX_CONTEXT_TOKENS: int = 15000
    PAGES_PER_LLM_STEP: int = 5

    # ========== Эмбеддинги (BAAI/bge-m3) ==========
    MODELS_DIR: Path = Path(__file__).parent.parent / "models"
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-m3"

    # ========== RAG Чанкинг ==========
    RAG_CHUNK_SIZE: int = 500          # размер чанка в символах
    RAG_CHUNK_OVERLAP: int = 50        # перекрытие между чанками (символы)
    RAG_MIN_CHUNK_SIZE: int = 100      # минимальный размер чанка (меньше — объединять с соседним)

    # ========== Pydantic ==========
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        extra="ignore"
    )

    # ========== Вспомогательные методы ==========
    def get_max_prompt_chars(self) -> int:
        """Возвращает максимальную длину промпта для LLM (в символах)."""
        return int(self.METADATA_MAX_CONTEXT_TOKENS * 0.7 * 4)

    # ========== Django data ==========
    SECRET_KEY: str

settings = Settings()