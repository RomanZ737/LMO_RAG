"""
Search logging utilities.

Содержит вспомогательные функции для:
- обычного вывода в консоль;
- создания SearchTrace;
- сохранения диагностической информации конкретного поиска
  в отдельный JSON-файл.

SearchTrace не изменяет алгоритм поиска и используется
исключительно для диагностики и анализа качества retrieval pipeline.
"""

from __future__ import annotations

import json
import logging
import time
import uuid

from datetime import datetime, timezone
from pathlib import Path
from typing import Any


logger = logging.getLogger(__name__)


def pprint(*args: Any) -> None:
    """
    Выводит сообщение в консоль без буферизации.

    Сохраняем эту функцию для совместимости
    с существующим кодом проекта.
    """
    print(*args, flush=True)


class SearchTrace:
    """
    Диагностический trace одного поискового запроса.

    Один SearchTrace соответствует одному вызову /search/.

    Trace хранится в памяти во время выполнения поиска
    и записывается в отдельный JSON-файл после завершения.
    """

    def __init__(
        self,
        enabled: bool = True,
        top_n: int = 10,
        trace_dir: str = "logs/search",
    ) -> None:
        self.enabled = enabled
        self.top_n = top_n

        self.started_at = time.perf_counter()
        self.started_at_utc = datetime.now(timezone.utc)

        # Уникальный идентификатор конкретного поиска.
        self.search_id = uuid.uuid4().hex

        self.data: dict[str, Any] = {
            "search_id": self.search_id,
            "started_at": self.started_at_utc.isoformat(),
        }

        self.trace_dir = Path(trace_dir)

    def set(self, key: str, value: Any) -> None:
        """
        Сохраняет отдельное значение в trace.
        """
        if not self.enabled:
            return

        self.data[key] = value

    def update(self, values: dict[str, Any]) -> None:
        """
        Сохраняет несколько значений верхнего уровня.
        """
        if not self.enabled:
            return

        self.data.update(values)

    def add_stage(
        self,
        stage: str,
        values: dict[str, Any] | None = None,
    ) -> None:
        """
        Добавляет информацию об отдельном этапе pipeline.
        """
        if not self.enabled:
            return

        stage_data = self.data.setdefault(stage, {})

        if values:
            stage_data.update(values)

    def _compact_result(
        self,
        rank: int,
        result: Any,
        source: str | None = None,
    ) -> dict[str, Any]:
        """
        Преобразует результат поиска в компактную структуру.

        В trace намеренно НЕ записывается полный текст chunk,
        чтобы диагностические файлы не разрастались.
        """

        if isinstance(result, dict):
            payload = (
                result.get("payload")
                or result.get("metadata")
                or {}
            )

            return {
                "rank": rank,
                "document_id": (
                    payload.get("document_id")
                ),
                "revision_id": (
                    payload.get("revision_id")
                ),
                "chunk_id": (
                    payload.get("chunk_id")
                ),
                "chunk_index": (
                    payload.get("chunk_index")
                ),
                "language": (
                    payload.get("language")
                ),
                "page": payload.get("page"),
                "score": result.get("score"),
                "source": (
                    result.get("source")
                    or source
                ),
            }

        # Защищённый fallback для нестандартных объектов.
        return {
            "rank": rank,
            "source": source,
            "result_type": type(result).__name__,
            "repr": repr(result)[:500],
        }

    def add_results(
        self,
        stage: str,
        results: list[Any],
        source: str | None = None,
    ) -> None:
        """
        Сохраняет top-N результатов конкретного этапа.
        """

        if not self.enabled:
            return

        compact_results = [
            self._compact_result(
                rank=index,
                result=result,
                source=source,
            )
            for index, result in enumerate(
                results[: self.top_n],
                start=1,
            )
        ]

        self.add_stage(
            stage,
            {
                "count": len(results),
                "top_results": compact_results,
            },
        )

    def finish(self) -> Path | None:
        """
        Завершает trace и сохраняет его в JSON-файл.

        Возвращает путь к созданному файлу.
        """

        if not self.enabled:
            return None

        elapsed_ms = round(
            (time.perf_counter() - self.started_at) * 1000,
            2,
        )

        self.data["finished_at"] = (
            datetime.now(timezone.utc).isoformat()
        )

        self.data["duration_ms"] = elapsed_ms

        self.trace_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        timestamp = self.started_at_utc.strftime(
            "%Y%m%d_%H%M%S"
        )

        file_name = (
            f"{timestamp}_"
            f"{self.search_id[:8]}.json"
        )

        file_path = self.trace_dir / file_name

        with file_path.open(
            "w",
            encoding="utf-8",
        ) as file:
            json.dump(
                self.data,
                file,
                ensure_ascii=False,
                indent=2,
                default=str,
            )

        logger.info(
            "SearchTrace сохранён: %s",
            file_path,
        )

        return file_path