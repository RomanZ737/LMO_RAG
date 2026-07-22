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
    QDRANT_TIMEOUT: float = 60.0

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
    RAG_CHUNK_SIZE: int = 3000
    RAG_CHUNK_OVERLAP: int = 0
    RAG_MIN_CHUNK_SIZE: int = 700
    SEMANTIC_CHUNKING: bool = True
    # ========== Django data ==========
    SECRET_KEY: str
    FASTAPI_URL: str

    # ========== Агрегация (LLM для обработки результатов) ==========
    AGGREGATION_MODEL: str = "qwen2.5-7b-instruct-1m" #'llama-3.2-3b-instruct' # 'phi-3.5-mini-instruct'  # "qwen/qwen2.5-vl-7b"  # или "mistral-7b-instruct-v0.3"
    AGGREGATION_TEMPERATURE: float = 0.3
    AGGREGATION_MAX_TOKENS: int = 10000
    AGGREGATION_CONTEXT_FACTOR: float = 1.3   # запас для расчёта контекста
    AGGREGATION_MAX_CONTEXT_LIMIT: int = 65536 # ограничение на случай больших промптов
    #AGGREGATION_MAX_CONTEXT_TOKENS: int = 200000  # ограничение на случай больших промптов
    AGGREGATION_MAX_CHUNKS: int = 20  # сколько чанков передавать в LLM (вместо всех)

    # ========== Pydantic ==========
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        extra="ignore"
    )

    # ========== Вспомогательные методы ==========
    def get_max_prompt_chars(self) -> int:
        return int(self.METADATA_MAX_CONTEXT_TOKENS * 0.7 * 4)


    # ========== Гибридный поиск ==========
    RRF_TEXT_WEIGHT: float = 0.7          # вес текстового поиска в RRF
    RRF_VECTOR_WEIGHT: float = 1.5        # вес векторного поиска в RRF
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
    ENABLE_QUERY_EXPANSION: bool = False
    ENABLE_POST_FILTERING: bool = True
    NEIGHBOR_FILTER_ENABLED: bool = True
    NEIGHBOR_SCORE_MULTIPLIER: float = 0.7

    #TRANSLATION_MODEL: str = "qwen2.5-3b-instruct"  # можно использовать ту же, что и для агрегации
    TRANSLATION_TEMPERATURE: float = 0.1
    TRANSLATION_MAX_TOKENS: int = 500
    TRANSLATION_CONTEXT_LENGTH: int = 1024


    # ========== Классификация запросов ==========
    ENABLE_QUERY_CLASSIFICATION: bool = True
    CLASSIFICATION_MODEL: str = "qwen2.5-3b-instruct"
    CLASSIFICATION_TEMPERATURE: float = 0.0
    CLASSIFICATION_MAX_TOKENS: int = 20
    CLASSIFICATION_CONTEXT_LENGTH: int = 1024  # достаточно для короткого промпта

    # ========== Пороги релевантности ==========
    # Минимальная доля ключевых слов, которые должны присутствовать в чанке
    # для его передачи в агрегацию (0.0 - отключить фильтрацию, 1.0 - все слова)
    # настройка используется в файле aggregation.py - отфильтровывает не релевантные чанки для агрегации
    # чем меньше цифра, тем больше чанков попадёт в агрегацию
    AGGREGATION_MIN_SCORE: float = 0.01

    #Проверяет релевантность чанка с учётом фокусного слова.
    #Если focus_word задан, требует его наличия И хотя бы одного другого ключевого слова.
    #Иначе использует стандартную логику (порог)
    #threshold: float = 0.67

    # ========== Лёгкая модель для исправления опечаток, извлечения ключевых слов, классификации ==========
    LIGHT_MODEL_CONTEXT_LENGTH: int = 1024  # максимальный контекст для qwen2.5-3b-instruct, все остальные задачи решаются с контекстом 1024

    # ========== Исправление опечаток через LLM ==========
    ENABLE_LLM_SPELL_CHECK: bool = True  # включить LLM для исправления
    SPELL_CHECK_MODEL: str = "qwen2.5-3b-instruct"
    SPELL_CHECK_TEMPERATURE: float = 0.0
    SPELL_CHECK_MAX_TOKENS: int = 150
    SPELL_CHECK_CONTEXT_LENGTH: int = 1024
    SPELL_CHECK_CACHE_TTL: int = 3600  # кэширование в секундах (1 час)

    # ========== Извлечение ключевых слов через LLM ==========
    ENABLE_LLM_KEYWORD_EXTRACTION: bool = True
    KEYWORD_EXTRACTION_MODEL: str = "qwen2.5-3b-instruct"
    KEYWORD_EXTRACTION_TEMPERATURE: float = 0.0
    KEYWORD_EXTRACTION_MAX_TOKENS: int = 300
    KEYWORD_EXTRACTION_CONTEXT_LENGTH: int = 1024
    KEYWORD_EXTRACTION_CACHE_TTL: int = 3600  # 1 час



settings = Settings()