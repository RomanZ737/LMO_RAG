import asyncio
import logging
import shutil
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from pydantic import BaseModel
from app.api.deps import get_current_user
from app.db.session import get_db
from app.db.models import User, Document, DocumentRevision
from app.services.document import DocumentService, process_document_after_upload
from app.services.indexing.qdrant_indexing import QdrantIndexingService
from app.core.config import settings

print("🚀 documents.py загружен!", flush=True)

class DocumentUpdateSchema(BaseModel):
    title: str | None = None
    document_type: str | None = None
    document_code: str | None = None
    aircraft_type: str | None = None


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.post("/upload")
async def upload_document(
        workspace_id: int = Form(...),
        document_title: str = Form(...),
        document_type: str = Form(...),
        revision_label: str = Form(...),
        revision_number: int | None = Form(None),
        effective_date: str | None = Form(None),
        document_code: str | None = Form(None),      # новое
        aircraft_type: str | None = Form(None),      # новое
        file: UploadFile = File(...),
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(get_current_user),
):
    print("🔵🔵🔵 ЗАПРОС ПОЛУЧЕН!🔵🔵🔵", flush=True)
    logger.info("📥 Запрос на загрузку: файл=%s", file.filename)

    if not file.filename.endswith(".pdf"):
        print("❌ Не PDF", flush=True)
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")

    content = await file.read()
    print(f"📄 Файл прочитан, размер: {len(content)} байт", flush=True)

    try:
        doc_service = DocumentService(db)
        revision_id = await doc_service.create_document_revision(
            workspace_id=workspace_id,
            document_title=document_title,
            document_type=document_type,
            revision_label=revision_label,
            revision_number=revision_number,
            effective_date=effective_date,  # передаём строкой, сервис преобразует
            document_code=document_code,  # передаём
            aircraft_type=aircraft_type,  # передаём
            file_content=content,
            original_filename=file.filename,
            created_by=current_user.id,
        )

        print(f"✅ Ревизия создана: id={revision_id}", flush=True)
        asyncio.create_task(process_document_after_upload(revision_id))
        print("🚀 Фоновая задача запущена через create_task", flush=True)
        print("⏳ ОТВЕТ ОТПРАВЛЯЕТСЯ", flush=True)
        return {
            "revision_id": revision_id,
            "message": "Document uploaded. Processing started in background."
        }
    except Exception as e:
        print(f"❌ Ошибка: {e}", flush=True)
        raise HTTPException(status_code=500, detail=f"Failed to process document: {str(e)}")


@router.get("/ping")
async def ping():
    print("🏓 PING получен!", flush=True)
    return {"message": "pong"}


@router.put("/{document_id}")
async def update_document(
    document_id: int,
    update_data: DocumentUpdateSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = select(Document).where(Document.id == document_id)
    result = await db.execute(stmt)
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(404, "Document not found")

    if update_data.title is not None:
        doc.title = update_data.title
    if update_data.document_type is not None:
        doc.document_type = update_data.document_type
    if update_data.document_code is not None:
        doc.document_code = update_data.document_code
    if update_data.aircraft_type is not None:
        doc.aircraft_type = update_data.aircraft_type

    doc.updated_at = func.now()
    await db.commit()
    await db.refresh(doc)

    return {
        "id": doc.id,
        "title": doc.title,
        "document_type": doc.document_type,
        "document_type_display": doc.document_type,
        "document_code": doc.document_code,
        "aircraft_type": doc.aircraft_type,
    }


@router.delete("/delete/{revision_id}")
async def delete_revision(
        revision_id: int,
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(get_current_user),
):
    print(f"🔥🔥🔥 delete_revision CALLED for revision {revision_id}", flush=True)
    logger.info("🔥 DELETE /documents/%s ВЫЗВАН", revision_id)

    # 1. Находим ревизию
    stmt = select(DocumentRevision).where(DocumentRevision.id == revision_id)
    result = await db.execute(stmt)
    revision = result.scalar_one_or_none()
    if not revision:
        raise HTTPException(404, "Revision not found")

    document_id = revision.document_id
    logger.info(f"📄 Ревизия {revision_id} принадлежит документу {document_id}")

    # 2. Считаем ревизии до удаления
    count_before = await db.scalar(
        select(func.count()).select_from(DocumentRevision).where(DocumentRevision.document_id == document_id)
    )
    logger.info(f"📊 До удаления у документа {document_id} было {count_before} ревизий")

    # 3. Удаляем файл
    pdf_path = settings.STORAGE_ROOT / revision.file_path
    if pdf_path.exists():
        shutil.rmtree(pdf_path.parent)
        logger.info(f"🗑️ Удалён файл: {pdf_path}")
    else:
        logger.info(f"⚠️ Файл не найден: {pdf_path}")

    # 4. Удаляем из Qdrant
    qdrant = QdrantIndexingService()
    qdrant.delete_document(document_id, revision.id)
    logger.info(f"🗑️ Удалены чанки из Qdrant для документа {document_id}, ревизии {revision.id}")

    # 5. Удаляем запись ревизии из БД
    await db.delete(revision)
    await db.flush()
    logger.info(f"🗑️ Запись ревизии {revision_id} удалена из БД")

    # 6. Считаем ревизии после удаления
    remaining = await db.scalar(
        select(func.count()).select_from(DocumentRevision).where(DocumentRevision.document_id == document_id)
    )
    logger.info(f"📊 После удаления у документа {document_id} осталось {remaining} ревизий")

    # 7. Если ревизий не осталось – удаляем сам документ
    if remaining == 0:
        doc = await db.get(Document, document_id)
        if doc:
            doc_folder = settings.STORAGE_ROOT / f"workspaces/{doc.workspace_id}/documents/{document_id}"
            if doc_folder.exists():
                shutil.rmtree(doc_folder)
                logger.info(f"🗑️ Удалена папка документа: {doc_folder}")
            await db.delete(doc)
            logger.info(f"🗑️ Удалён документ {document_id} (после удаления последней ревизии)")
        else:
            logger.info(f"⚠️ Документ {document_id} не найден, хотя ревизий нет")
    else:
        logger.info(f"ℹ️ У документа {document_id} осталось {remaining} ревизий, документ не удалён")

    await db.commit()
    logger.info(f"✅ DELETE /documents/{revision_id} завершён")
    return {"message": f"Revision {revision_id} deleted successfully"}


@router.delete("/by-document/{document_id}")
async def delete_document(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Удаляет весь документ и все его ревизии (файлы, БД, Qdrant).
    """
    doc = await db.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found")

    # Получаем все ревизии документа
    stmt = select(DocumentRevision).where(DocumentRevision.document_id == document_id)
    result = await db.execute(stmt)
    revisions = result.scalars().all()

    for rev in revisions:
        # Удаляем файлы с диска
        pdf_path = settings.STORAGE_ROOT / rev.file_path
        if pdf_path.exists():
            shutil.rmtree(pdf_path.parent)

        # Удаляем из Qdrant
        qdrant = QdrantIndexingService()
        qdrant.delete_document(document_id, rev.id)

        # Удаляем запись ревизии из БД
        await db.delete(rev)

    # ⚠️ КЛЮЧЕВОЙ МОМЕНТ: принудительно отправляем DELETE для ревизий в БД
    await db.flush()

    # Удаляем папку документа
    doc_folder = settings.STORAGE_ROOT / f"workspaces/{doc.workspace_id}/documents/{document_id}"
    if doc_folder.exists():
        shutil.rmtree(doc_folder)
        logger.info(f"🗑️ Удалена папка документа: {doc_folder}")

    # Теперь можно безопасно удалять документ
    await db.delete(doc)
    await db.commit()

    return {"message": f"Document {document_id} and all revisions deleted successfully"}



@router.get("/revisions/status")
async def get_revisions_status(
    workspace_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = select(DocumentRevision).join(Document).where(Document.workspace_id == workspace_id)
    result = await db.execute(stmt)
    revisions = result.scalars().all()
    return {rev.id: rev.processing_status for rev in revisions}