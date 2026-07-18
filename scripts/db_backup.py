import os
import subprocess
import requests
from datetime import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.core.config import settings

# ==================== НАСТРОЙКИ ====================
PG_CONTAINER = settings.POSTGRES_DOCKER_CONTAINER
PG_USER = settings.POSTGRES_USER
PG_DB = settings.POSTGRES_DB

REDIS_CONTAINER = settings.REDIS_DOCKER_CONTAINER
REDIS_DATA_PATH = "/data"
REDIS_RDB_FILENAME = "dump.rdb"
REDIS_AOF_FILENAME = "appendonly.aof"

QDRANT_HOST = "localhost"
QDRANT_PORT = "6333"
# Если коллекция не задана, будем получать список всех коллекций
QDRANT_COLLECTION = None  # можно оставить None

BACKUP_ROOT = Path("D:/Backups")
BACKUP_DIR = BACKUP_ROOT / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

# ==================== ФУНКЦИИ ====================
def backup_postgres():
    """Создаёт дамп PostgreSQL."""
    backup_path = BACKUP_DIR / "postgres_backup.dump"
    # Правильный формат -Fc (или -F c, но легче -Fc)
    cmd = [
        'docker', 'exec',
        PG_CONTAINER,
        'pg_dump', '-U', PG_USER, '-Fc', PG_DB   # <- исправлено
    ]
    try:
        with open(backup_path, 'wb') as f:
            result = subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE)
        if result.returncode != 0:
            print(f"❌ Ошибка pg_dump (код {result.returncode}): {result.stderr.decode()}")
            return False
        print(f"✅ PostgreSQL бэкап сохранён: {backup_path}")
        return True
    except Exception as e:
        print(f"❌ Исключение PostgreSQL: {e}")
        return False

def backup_redis():
    print("🔴 Копируем файлы Redis...")
    rdb_file = BACKUP_DIR / "redis_dump.rdb"
    try:
        subprocess.run(
            ["docker", "cp", f"{REDIS_CONTAINER}:{REDIS_DATA_PATH}/{REDIS_RDB_FILENAME}", str(rdb_file)],
            check=True, stderr=subprocess.PIPE
        )
        print(f"✅ Redis RDB сохранён: {rdb_file}")
        return True
    except subprocess.CalledProcessError:
        print("⚠️ RDB не найден, пробуем AOF...")
        aof_file = BACKUP_DIR / "redis_appendonly.aof"
        try:
            subprocess.run(
                ["docker", "cp", f"{REDIS_CONTAINER}:{REDIS_DATA_PATH}/{REDIS_AOF_FILENAME}", str(aof_file)],
                check=True, stderr=subprocess.PIPE
            )
            print(f"✅ Redis AOF сохранён: {aof_file}")
            return True
        except subprocess.CalledProcessError as e:
            print(f"❌ Не удалось скопировать ни RDB, ни AOF: {e.stderr.decode()}")
            return False

def get_qdrant_collections():
    """Возвращает список имён коллекций Qdrant."""
    url = f"http://{QDRANT_HOST}:{QDRANT_PORT}/collections"
    try:
        resp = requests.get(url, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            collections = [col['name'] for col in data.get('result', {}).get('collections', [])]
            return collections
        else:
            print(f"❌ Не удалось получить список коллекций: {resp.status_code}")
            return []
    except Exception as e:
        print(f"❌ Ошибка получения списка коллекций: {e}")
        return []

def backup_qdrant_collection(collection_name):
    """Бэкапит одну коллекцию Qdrant."""
    snapshots_dir = BACKUP_DIR / "qdrant_snapshots"
    snapshots_dir.mkdir(exist_ok=True)

    create_url = f"http://{QDRANT_HOST}:{QDRANT_PORT}/collections/{collection_name}/snapshots"
    try:
        resp = requests.post(create_url, timeout=10)
        if resp.status_code != 200:
            print(f"❌ Ошибка создания снапшота для {collection_name}: {resp.status_code} - {resp.text}")
            return False
        data = resp.json()
        snapshot_name = data.get("result", {}).get("name")
        if not snapshot_name:
            print(f"❌ Не удалось получить имя снапшота для {collection_name}: {data}")
            return False
        print(f"   Создан снапшот: {snapshot_name}")
    except Exception as e:
        print(f"❌ Ошибка при создании снапшота для {collection_name}: {e}")
        return False

    download_url = f"http://{QDRANT_HOST}:{QDRANT_PORT}/collections/{collection_name}/snapshots/{snapshot_name}"
    snapshot_file = snapshots_dir / f"{collection_name}_{snapshot_name}.snapshot"
    try:
        response = requests.get(download_url, stream=True, timeout=30)
        if response.status_code == 200:
            with open(snapshot_file, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            print(f"✅ Qdrant снапшот для {collection_name} сохранён: {snapshot_file}")
            return True
        else:
            print(f"❌ Ошибка скачивания снапшота для {collection_name}: {response.status_code}")
            return False
    except Exception as e:
        print(f"❌ Ошибка при скачивании снапшота для {collection_name}: {e}")
        return False

def backup_qdrant():
    """Бэкапит все коллекции Qdrant (или указанную)."""
    print("🧠 Создаём снапшоты Qdrant...")
    collections = []
    if QDRANT_COLLECTION:
        collections = [QDRANT_COLLECTION]
    else:
        collections = get_qdrant_collections()
        if not collections:
            print("❌ Нет коллекций для бэкапа.")
            return False

    success = True
    for col in collections:
        if not backup_qdrant_collection(col):
            success = False
    return success

# ==================== ГЛАВНАЯ ====================
def main():
    print(f"📁 Папка бэкапа: {BACKUP_DIR}")

    results = {
        "PostgreSQL": backup_postgres(),
        "Redis": backup_redis(),
        "Qdrant": backup_qdrant(),
    }

    print("\n" + "=" * 50)
    print("📊 ИТОГИ:")
    for name, ok in results.items():
        print(f"  {'✅' if ok else '❌'} {name}")
    print("=" * 50)

    if all(results.values()):
        print("🎉 Все бэкапы выполнены успешно!")
    else:
        print("⚠️ Некоторые бэкапы завершились с ошибками.")

if __name__ == "__main__":
    main()