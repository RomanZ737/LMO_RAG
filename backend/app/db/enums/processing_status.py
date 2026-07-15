from enum import Enum

class ProcessingStatus(str, Enum):
    """
    Статус обработки ревизии документа.
    - PENDING: загружен, ожидает начала обработки.
    - PROCESSING: активно обрабатывается (извлечение текста, индексация).
    - COMPLETED: обработка завершена успешно.
    - FAILED: обработка завершилась с ошибкой.
    """
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"