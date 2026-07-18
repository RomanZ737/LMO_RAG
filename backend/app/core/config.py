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
    POSTGRES_DOCKER_CONTAINER: str
    # ========== Qdrant ==========
    QDRANT_HOST: str
    QDRANT_PORT: int
    QDRANT_COLLECTION_NAME: str = "documents"

    # ========== Redis ==========
    REDIS_HOST: str
    REDIS_PORT: int
    REDIS_DOCKER_CONTAINER: str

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
    MODELS_DIR: Path = Path(__file__).parent.parent / "models"   # backend/app/models
    EMBEDDING_MODEL_NAME: str = "models--BAAI--bge-m3/snapshots/5617a9f61b028005a4858fdac845db406aefb181"

    # ========== RAG Чанкинг ==========
    RAG_CHUNK_SIZE: int = 8000
    RAG_CHUNK_OVERLAP: int = 0
    RAG_MIN_CHUNK_SIZE: int = 700
    SEMANTIC_CHUNKING: bool = True
    # ========== Django data ==========
    SECRET_KEY: str
    FASTAPI_URL: str

    # ========== Агрегация (LLM для обработки результатов) ==========
    AGGREGATION_MODEL: str = "qwen2.5-7b-instruct-1m" # "qwen/qwen2.5-vl-7b"  # или "mistral-7b-instruct-v0.3"
    AGGREGATION_TEMPERATURE: float = 0.3
    AGGREGATION_MAX_TOKENS: int = 50000
    AGGREGATION_CONTEXT_FACTOR: float = 1.3   # запас для расчёта контекста
    AGGREGATION_MAX_CONTEXT_TOKENS: int = 1000000  # ограничение на случай больших промптов
    AGGREGATION_MAX_CHUNKS: int = 30  # сколько чанков передавать в LLM (вместо всех)

    # ========== Pydantic ==========
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        extra="ignore"
    )

    # ========== Вспомогательные методы ==========
    def get_max_prompt_chars(self) -> int:
        return int(self.METADATA_MAX_CONTEXT_TOKENS * 0.7 * 4)


    # ========== Гибридный поиск ==========
    RRF_TEXT_WEIGHT: float = 1.0          # вес текстового поиска в RRF
    RRF_VECTOR_WEIGHT: float = 1.0        # вес векторного поиска в RRF
    RRF_K: int = 60                       # параметр K для RRF
    SEARCH_SCORE_THRESHOLD: float = 0.0   # минимальный score для отсева результатов
    NEIGHBOR_WINDOW: int = 1              # сколько соседних чанков добавлять слева и справа
    DEFAULT_SEARCH_TOP_K: int = 30

    # ========== Обработка поискового запроса ==========
    ENABLE_QUERY_PREPROCESSING: bool = True
    ENABLE_LEMMATIZATION: bool = True
    ENABLE_SPELL_CHECK: bool = True


    # ========== Глоссарий ==========
    ENABLE_GLOSSARY_LLM: bool = True  # использовать LLM, если regex не дал результатов

    # ========== Поиск и фильтрация ==========
    ENABLE_QUERY_EXPANSION: bool = True
    ENABLE_POST_FILTERING: bool = True
    NEIGHBOR_FILTER_ENABLED: bool = True
    NEIGHBOR_SCORE_MULTIPLIER: float = 0.7



settings = Settings()