"""
Workspace routes.

Эндпоинты для управления пространствами документов.
"""

import shutil
import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete

from app.api.deps import get_current_user
from app.db.session import get_db
from app.db.models import Workspace, Document, DocumentRevision, User
from app.services.indexing.qdrant_indexing import QdrantIndexingService
from app.core.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/workspaces", tags=["Workspaces"])


@router.delete("/{workspace_id}")
async def delete_workspace(
    workspace_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Удаляет пространство со всеми документами, ревизиями, файлами на диске
    и чанками в Qdrant.
    """
    # 1. Проверяем, что пространство существует
    stmt = select(Workspace).where(Workspace.id == workspace_id)
    result = await db.execute(stmt)
    workspace = result.scalar_one_or_none()
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")

    # 2. Проверяем права: только владелец или суперпользователь
    if workspace.owner_id != current_user.id and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Not enough permissions to delete this workspace")

    logger.info(f"🗑️ Начато удаление пространства {workspace_id} (владелец {workspace.owner_id})")

    # 3. Получаем все документы пространства
    docs_stmt = select(Document).where(Document.workspace_id == workspace_id)
    docs_result = await db.execute(docs_stmt)
    documents = docs_result.scalars().all()

    qdrant = QdrantIndexingService()

    for doc in documents:
        logger.info(f"   Удаление документа {doc.id}: {doc.title}")

        # Получаем все ревизии документа
        revs_stmt = select(DocumentRevision).where(DocumentRevision.document_id == doc.id)
        revs_result = await db.execute(revs_stmt)
        revisions = revs_result.scalars().all()

        for doc in documents:
            logger.info(f"   Удаление документа {doc.id}: {doc.title}")

            # Получаем все ревизии документа
            revs_stmt = select(DocumentRevision).where(DocumentRevision.document_id == doc.id)
            revs_result = await db.execute(revs_stmt)
            revisions = revs_result.scalars().all()

            for rev in revisions:
                # Удаляем физический файл ревизии
                pdf_path = settings.STORAGE_ROOT / rev.file_path
                if pdf_path.exists():
                    try:
                        shutil.rmtree(pdf_path.parent)
                        logger.info(f"      Удалена папка ревизии {rev.id}: {pdf_path.parent}")
                    except Exception as e:
                        logger.warning(f"      Не удалось удалить папку ревизии {rev.id}: {e}")
                else:
                    logger.warning(f"      Файл не найден: {pdf_path}")

                # Удаляем чанки из Qdrant
                try:
                    qdrant.delete_document(doc.id, rev.id)
                    logger.info(f"      Удалены чанки для ревизии {rev.id} из Qdrant")
                except Exception as e:
                    logger.warning(f"      Ошибка удаления чанков из Qdrant для ревизии {rev.id}: {e}")

                # Удаляем запись ревизии из БД
                await db.delete(rev)

            # ⚠️ КЛЮЧЕВОЙ МОМЕНТ: принудительно выполняем удаление ревизий
            await db.flush()

            # Удаляем запись документа из БД
            await db.delete(doc)

            # Удаляем папку документа
            doc_folder = settings.STORAGE_ROOT / f"workspaces/{workspace_id}/documents/{doc.id}"
            if doc_folder.exists():
                try:
                    shutil.rmtree(doc_folder)
                    logger.info(f"   Удалена папка документа {doc.id}: {doc_folder}")
                except Exception as e:
                    logger.warning(f"   Не удалось удалить папку документа {doc.id}: {e}")

    # 5. Удаляем запись пространства из БД
    await db.delete(workspace)
    await db.commit()

    logger.info(f"✅ Пространство {workspace_id} полностью удалено")
    return {"message": f"Workspace {workspace_id} and all its content deleted successfully"}