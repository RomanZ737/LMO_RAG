"""
LMO_RAG Backend Application
"""

import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes import workspaces
from app.core.config import settings

# ----- НАСТРОЙКА ЛОГИРОВАНИЯ -----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler()
    ]
)
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
# ---------------------------------

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
)

# ----- CORS (исправлено) -----
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8001",
        "http://127.0.0.1:8001",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----- ИМПОРТ И ДИАГНОСТИКА РОУТЕРОВ -----
print("🔍 Импорт роутеров...")
from app.api.routes import health, documents, search, pdf, aggregate

print(f"   health.router имеет {len(health.router.routes)} маршрутов")
print(f"   documents.router имеет {len(documents.router.routes)} маршрутов")
print(f"   search.router имеет {len(search.router.routes)} маршрутов")

# Подключение роутеров
app.include_router(health.router)
app.include_router(documents.router)
app.include_router(search.router)
app.include_router(pdf.router)
app.include_router(aggregate.router)

app.include_router(workspaces.router)

# Вывод всех маршрутов после подключения
print("📌 Зарегистрированные маршруты:")
for route in app.routes:
    print(f"   {route.path}")

# ----- ПРЯМОЙ ЭНДПОИНТ ДЛЯ ТЕСТА (должен работать) -----
@app.post("/direct-upload")
async def direct_upload():
    print("🔵🔵🔵 Прямой эндпоинт сработал!", flush=True)
    return {"message": "direct"}

@app.get("/")
async def root():
    return {"message": "LMO_RAG API is running"}

# ----- УПРОЩЁННЫЙ ЭНДПОИНТ ВНУТРИ MAIN ДЛЯ ТЕСТА (если /documents не работает) -----
from fastapi import UploadFile, File

@app.post("/test-upload")
async def test_upload(file: UploadFile = File(...)):
    print(f"🔵🔵🔵 test-upload: получен файл {file.filename}", flush=True)
    content = await file.read()
    return {
        "filename": file.filename,
        "size": len(content),
        "message": "test upload OK"
    }