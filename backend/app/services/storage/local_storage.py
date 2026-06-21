"""
Local storage service.

Реализует сохранение и управление PDF-файлами на локальной файловой системе.
"""

import hashlib
import shutil
from pathlib import Path
from typing import Optional

import pymupdf

from app.core.config import settings


class LocalStorageService:
    """Сервис для работы с файлами PDF на локальном диске."""

    def __init__(self):
        self.storage_root = settings.STORAGE_ROOT

    def _get_revision_path(
        self, workspace_id: int, document_id: int, revision_id: int
    ) -> Path:
        """Возвращает путь к папке ревизии, создавая её при необходимости."""
        path = (
            self.storage_root
            / "workspaces"
            / str(workspace_id)
            / "documents"
            / str(document_id)
            / f"rev_{revision_id}"
        )
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_pdf(
        self,
        file_content: bytes,
        original_filename: str,
        workspace_id: int,
        document_id: int,
        revision_id: int,
    ) -> dict:
        """
        Сохраняет PDF-файл и возвращает метаданные.

        Returns:
            dict: {
                "file_name": str,
                "file_path": str,       # путь относительно STORAGE_ROOT
                "checksum": str,
                "page_count": int,
                "file_size": int,
                "pdf_title": str | None,
                "pdf_keywords": str | None
            }
        """
        # Нормализуем имя файла
        safe_name = original_filename.replace(" ", "_")
        file_path = self._get_revision_path(
            workspace_id, document_id, revision_id
        ) / safe_name

        # Сохраняем файл
        with open(file_path, "wb") as buffer:
            buffer.write(file_content)

        # Вычисляем контрольную сумму
        checksum = hashlib.sha256(file_content).hexdigest()

        # Извлекаем метаданные из PDF с помощью PyMuPDF
        pdf_metadata = self._extract_pdf_metadata(file_path)

        return {
            "file_name": safe_name,
            "file_path": str(file_path.relative_to(self.storage_root)),
            "checksum": checksum,
            "file_size": len(file_content),
            "page_count": pdf_metadata["page_count"],
            "pdf_title": pdf_metadata["title"],
            "pdf_keywords": pdf_metadata["keywords"],
        }

    def _extract_pdf_metadata(self, file_path: Path) -> dict:
        """Извлекает метаданные из PDF-файла."""
        try:
            # Открываем документ с помощью PyMuPDF
            doc = pymupdf.open(file_path)
            metadata = doc.metadata

            # Извлекаем название и ключевые слова
            title = metadata.get("title")
            keywords = metadata.get("keywords")

            # Количество страниц
            page_count = doc.page_count

            doc.close()
            return {
                "title": title,
                "keywords": keywords,
                "page_count": page_count,
            }
        except Exception:
            # Если не удалось прочитать PDF, возвращаем значения по умолчанию
            return {"title": None, "keywords": None, "page_count": 0}

    def get_pdf_path(
        self, workspace_id: int, document_id: int, revision_id: int
    ) -> Optional[Path]:
        """Возвращает путь к PDF-файлу ревизии (если существует)."""
        rev_path = self._get_revision_path(
            workspace_id, document_id, revision_id
        )
        pdf_files = list(rev_path.glob("*.pdf"))
        if pdf_files:
            return pdf_files[0]
        return None

    def delete_revision(
        self, workspace_id: int, document_id: int, revision_id: int
    ) -> bool:
        """Удаляет папку ревизии со всеми файлами."""
        rev_path = self._get_revision_path(
            workspace_id, document_id, revision_id
        )
        if rev_path.exists():
            shutil.rmtree(rev_path)
            return True
        return False