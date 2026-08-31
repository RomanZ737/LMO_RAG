from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]

class Settings(BaseSettings):
    # ======================== ОСНОВНЫЕ НАСТРОЙКИ ПРОЕКТА ========================
    PROJECT_NAME: str = "LMO_RAG"
    VERSION: str = "0.1.0"

    # ======================== БАЗЫ ДАННЫХ ========================
    # ---------- PostgreSQL ----------
    POSTGRES_HOST: str                     # Хост БД (контейнер или локальный)
    POSTGRES_PORT: int                     # Порт БД (обычно 5432)
    POSTGRES_DB: str                       # Имя базы данных
    POSTGRES_USER: str                     # Пользователь БД
    POSTGRES_PASSWORD: str                 # Пароль пользователя БД
    POSTGRES_DOCKER_CONTAINER: str         # Имя контейнера для Docker (для внутренних связей)

    # ---------- Qdrant (векторная БД) ----------
    QDRANT_HOST: str                       # Хост Qdrant (localhost или контейнер)
    QDRANT_PORT: int                       # Порт Qdrant (обычно 6333)
    QDRANT_COLLECTION_NAME: str = "documents"  # Имя коллекции для чанков
    QDRANT_TIMEOUT: float = 60.0           # Таймаут запросов к Qdrant (сек)

    # ---------- Redis (кэш и очереди) ----------
    REDIS_HOST: str                        # Хост Redis
    REDIS_PORT: int                        # Порт Redis (обычно 6379)
    REDIS_DOCKER_CONTAINER: str            # Имя контейнера Redis

    # ======================== ХРАНЕНИЕ ФАЙЛОВ ========================
    STORAGE_ROOT: Path = BASE_DIR / "storage"   # Папка для хранения PDF и других файлов

    # ======================== LLM (LM Studio) ДЛЯ ИНДЕКСАЦИИ ========================
    LMSTUDIO_URL: str = "ws://localhost:1234"   # WebSocket-адрес LM Studio
    METADATA_EXTRACTION_MODEL: str = "qwen/qwen3-30b-a3b-2507"  # Модель для извлечения метаданных при загрузке
    METADATA_OPTIMIZATION_MODEL: str = "qwen/qwen3-30b-a3b-2507" # Модель для оптимизации метаданных
    METADATA_TEMPERATURE: float = 0.2           # Температура для метаданных
    METADATA_REPEAT_PENALTY: float = 1.1        # Штраф за повторения
    METADATA_MAX_CONTEXT_TOKENS: int = 15000    # Максимальный контекст для метаданных
    PAGES_PER_LLM_STEP: int = 5                 # Сколько страниц обрабатывать за один LLM-шаг

    # ======================== ЭМБЕДДИНГИ (BAAI/bge-m3) ========================
    MODELS_DIR: Path = Path(__file__).parent.parent / "models"   # Папка с моделями эмбеддингов
    EMBEDDING_MODEL_NAME: str = "models--BAAI--bge-m3/snapshots/5617a9f61b028005a4858fdac845db406aefb181"  # Модель эмбеддингов

    # ======================== ЧАНКИНГ ========================
    RAG_CHUNK_SIZE: int = 3000              # Размер чанка в символах
    RAG_CHUNK_OVERLAP: int = 0              # Перекрытие между чанками
    RAG_MIN_CHUNK_SIZE: int = 700           # Минимальный размер чанка (меньше — объединяем)
    SEMANTIC_CHUNKING: bool = True          # Использовать семантическое чанкингование (по абзацам/смыслу)

    # ======================== DJANGO ========================
    SECRET_KEY: str                         # Секретный ключ Django
    FASTAPI_URL: str                        # URL FastAPI для Django (например, http://localhost:8000)

    # ======================== АГРЕГАЦИЯ (главная LLM для ответа) ========================
    AGGREGATION_MODEL: str = "qwen2.5-7b-instruct-1m"   # Модель для генерации финального ответа
    AGGREGATION_TEMPERATURE: float = 0.3                # Температура для агрегации (0.3 — хорошо для фактов)
    AGGREGATION_MAX_TOKENS: int = 20000                 # Максимальная длина ответа
    AGGREGATION_CONTEXT_FACTOR: float = 1.3             # Коэффициент запаса для расчёта контекста (токены промпта × 1.3)
    AGGREGATION_MAX_CONTEXT_LIMIT: int = 65536          # Абсолютный лимит контекста (для безопасности)
    AGGREGATION_MAX_CHUNKS: int = 20                    # Сколько чанков передавать в агрегацию (после фильтров)

    # ======================== ГИБРИДНЫЙ ПОИСК (RRF) ========================
    RRF_TEXT_WEIGHT: float = 0.5            # Вес полнотекстового поиска (BM25) в RRF
    RRF_VECTOR_WEIGHT: float = 1.5          # Вес векторного поиска (семантика) в RRF
    RRF_K: int = 60                         # это параметр в формуле Reciprocal Rank Fusion (RRF),
                                            # который используется для объединения результатов из двух поисковых систем
                                            # (семантической и полнотекстовой). Формула RRF: Формула RRF: Где:
                                            #           score(документа) = Σ (1 / (K + rank_i))
                                            #     rank_i — позиция документа в i-м списке результатов (начинается с 1).
                                            #     K — константа (ваш RRF_K).
                                            #     Суммирование ведётся по всем поисковым системам (у вас их две: семантическая и полнотекстовая).
                                            # Что делает RRF_K:
                                            #     Сглаживает влияние позиции.
                                            #     Если K=0, то документ на 1-м месте получает score = 1, на 2-м = 0.5, на 3-м = 0.33 — разница очень большая.
                                            #     Если K=60, то документ на 1-м месте получает score = 1/61 ≈ 0.0164, на 2-м = 1/62 ≈ 0.0161 — разница минимальна.
                                            #     Чем больше K, тем меньше разница между соседними позициями, и тем сильнее влияют веса (RRF_TEXT_WEIGHT и RRF_VECTOR_WEIGHT).
                                            #     Чем меньше K (например, 10), тем больше разница между топ-1 и топ-10, и ранжирование сильнее зависит от позиции.
                                            #
                                            # Рекомендации:
                                            #     K=60 — классическое значение из оригинальной статьи RRF. Хорошо работает для большинства случаев.
                                            #     Если вы хотите, чтобы семантический поиск (векторный) сильнее влиял на топ, увеличьте RRF_VECTOR_WEIGHT (у вас уже 2.0 против 0.7 у текстового).
                                            #     Если вы хотите, чтобы позиция в списке меньше влияла на итоговый score, увеличьте K (например, до 100). Если хотите, чтобы топ-1 получал больше преимущества, уменьшите K (например, до 30).

    SEARCH_SCORE_THRESHOLD: float = 0.0     # Минимальный score для результатов (0 = отключено)
    NEIGHBOR_WINDOW: int = 1                # Сколько соседних чанков добавлять слева/справа (для контекста)
    DEFAULT_SEARCH_TOP_K: int = 60          # Количество результатов, возвращаемых поиском. Значение по умолчанию, если пользователь ничего не выбрал. Если пользователь выбрал другое значение, используется оно
    SEARCH_LIMIT_MULTIPLIER: int = 7        # Во сколько раз больше чанков извлекать перед RRF, чем top_k


    # ======================== ПРЕДОБРАБОТКА ЗАПРОСА ========================
    ENABLE_LEMMATIZATION: bool = True        # Включить лемматизацию при извлечении ключевых слов (вручную), но ключевые слова вызываются всегда (extract_keywords из lang_utils.py),
                                              # если ENABLE_LLM_KEYWORD_EXTRACTION: bool = True, то результаты игнорируются и используются результаты извлечения через LLM.
                                              # если ENABLE_LLM_KEYWORD_EXTRACTION: bool = False, то используется результаты extract_keywords из lang_utils.py, при этом,
                                              # если ENABLE_LEMMATIZATION: bool = False, то используются примитивные результаты, а если если ENABLE_LEMMATIZATION: bool = True,
                                              # то ключевые слова извлекаются с лемматизацией
    ENABLE_SPELL_CHECK: bool = False          # Включить исправление опечаток (через LLM или словарь)

    # ======================== ГЛОССАРИЙ ========================
    ENABLE_GLOSSARY_LLM: bool = True       # Использовать LLM для извлечения глоссария при загрузке PDF

    # ======================== ПОИСК И ФИЛЬТРАЦИЯ ========================
    ENABLE_QUERY_EXPANSION: bool = False    # Расширять запрос через глоссарий (отключено)
    #ENABLE_POST_FILTERING: bool = False     # Пост-фильтрация по ключевым словам (отключено, используем ChunkRAG)

    # ========== Фильтрация соседних чанков через LLM ==========
    ENABLE_NEIGHBOR_CHUNK_RAG: bool = True  # Включить LLM-фильтрацию соседей
    MAX_NEIGHBORS_FOR_LLM: int = 50  # Максимальное число соседей для LLM-фильтрации
    NEIGHBOR_SCORE_MULTIPLIER: float = 0.7  # Коэффициент для score соседних чанков (ниже, чем у основных)

    # ======================== ПЕРЕВОД ЗАПРОСА ========================
    TRANSLATION_TEMPERATURE: float = 0.1   # Температура для перевода
    TRANSLATION_MAX_TOKENS: int = 500      # Максимум токенов перевода
    TRANSLATION_CONTEXT_LENGTH: int = 1024 # Контекст для перевода (1024 достаточно)

    # ======================== КЛАССИФИКАЦИЯ ЗАПРОСОВ ========================
    ENABLE_QUERY_CLASSIFICATION: bool = True  # Определять тип вопроса (binary, procedural, numeric и т.д.)
    CLASSIFICATION_MODEL: str = "qwen2.5-3b-instruct"  # Модель для классификации
    CLASSIFICATION_TEMPERATURE: float = 0.0  # Нулевая температура для детерминизма
    CLASSIFICATION_MAX_TOKENS: int = 20      # Короткий ответ (только тип вопроса)
    CLASSIFICATION_CONTEXT_LENGTH: int = 1024  # Контекст для классификации

    # ======================== ПОРОГИ РЕЛЕВАНТНОСТИ ========================
    AGGREGATION_MIN_SCORE: float = 0.0      # Минимальный score для чанка в агрегацию (0 = отключено)
    # (раньше использовался для жёсткого порога, теперь адаптивный порог)

    # ======================== ЛЁГКАЯ МОДЕЛЬ ДЛЯ ВСПОМОГАТЕЛЬНЫХ ЗАДАЧ ========================
    LIGHT_MODEL_CONTEXT_LENGTH: int = 16384  # Контекст для лёгкой модели (исправление опечаток, ключевые слова, классификация, ChunkRAG)

    # ======================== ИСПРАВЛЕНИЕ ОПЕЧАТОК (LLM) ========================
    ENABLE_LLM_SPELL_CHECK: bool = False    # Использовать LLM для исправления опечаток (отключено, пока тестируем)
    SPELL_CHECK_MODEL: str = "qwen2.5-3b-instruct"
    SPELL_CHECK_TEMPERATURE: float = 0.0
    SPELL_CHECK_MAX_TOKENS: int = 150
    SPELL_CHECK_CONTEXT_LENGTH: int = 1024
    SPELL_CHECK_CACHE_TTL: int = 3600       # Кэш исправлений на 1 час

    # ======================== ИЗВЛЕЧЕНИЕ КЛЮЧЕВЫХ СЛОВ (LLM) ========================
    ENABLE_LLM_KEYWORD_EXTRACTION: bool = True  # Использовать LLM для ключевых слов (отключено, пока тестируем)
    KEYWORD_EXTRACTION_MODEL: str = "qwen2.5-3b-instruct"
    KEYWORD_EXTRACTION_TEMPERATURE: float = 0.0
    KEYWORD_EXTRACTION_MAX_TOKENS: int = 300
    KEYWORD_EXTRACTION_CONTEXT_LENGTH: int = 1024
    KEYWORD_EXTRACTION_CACHE_TTL: int = 3600

    # ========== Бустинг точных совпадений ==========
    ENABLE_BOOSTING: bool = False  # Включить/отключить бустинг (ШАГ 7)

    # ======================== АДАПТИВНЫЙ ПОРОГ ДЛЯ АГРЕГАЦИИ ========================
    ENABLE_ADAPTIVE_THRESHOLD: bool = True   # Включить динамический порог по score (вместо жёсткого AGGREGATION_MIN_SCORE)
    ADAPTIVE_THRESHOLD_MULTIPLIER: float = 0.5  # Чем выше, тем строже фильтр (рекомендуется 0.3–0.7)
    ADAPTIVE_MIN_CHUNKS: int = 5              # Минимальное количество чанков, которое должно остаться

    # ======================== ChunkRAG (LLM-фильтрация чанков) ========================
    ENABLE_CHUNK_RAG: bool = True           # Использовать LLM для бинарной оценки релевантности чанков (отключено)
    CHUNK_RAG_MODEL: str = "qwen2.5-3b-instruct"
    CHUNK_RAG_CONTEXT_LENGTH: int = 16384    # Контекст для ChunkRAG (должен вмещать все чанки)
    CHUNK_RAG_MAX_TOKENS: int = 100          # Максимум токенов ответа (только номера чанков)
    CHUNK_RAG_MAX_CHUNKS: int = 50           # Сколько чанков передавать в ChunkRAG

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",  # теперь ищет в корне проекта
        extra="ignore"
    )

    # ============================================================
    # SEARCH TRACE
    # ============================================================

    ENABLE_SEARCH_TRACE: bool = True

    # Количество результатов каждого этапа, сохраняемых в trace.
    SEARCH_TRACE_TOP_N: int = 10

    # Каталог для файлов SearchTrace.
    SEARCH_TRACE_DIR: str = "logs/search"

settings = Settings()