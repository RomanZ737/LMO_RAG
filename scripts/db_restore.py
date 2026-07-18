import os
import subprocess
import requests
import sys
from pathlib import Path
from datetime import datetime

# Добавляем корень проекта в путь
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.core.config import settings

# ==================== НАСТРОЙКИ ====================
PG_CONTAINER = settings.POSTGRES_DOCKER_CONTAINER
PG_USER = settings.POSTGRES_USER
PG_DB = settings.POSTGRES_DB

REDIS_CONTAINER = settings.REDIS_DOCKER_CONTAINER
REDIS_DATA_PATH = "/data"

QDRANT_HOST = "localhost"
QDRANT_PORT = "6333"

BACKUP_ROOT = Path("D:/Backups")  # корневая папка с бэкапами

# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================
def list_backup_dirs():
    """Возвращает список всех папок бэкапов в BACKUP_ROOT, отсортированных по дате (новые сверху)."""
    if not BACKUP_ROOT.exists():
        return []
    dirs = [d for d in BACKUP_ROOT.iterdir() if d.is_dir()]
    # Сортируем по имени в обратном порядке (предполагаем формат YYYY-MM-DD_HH-MM-SS)
    dirs.sort(key=lambda d: d.name, reverse=True)
    return dirs

def select_backup_dir(backup_path=None):
    """
    Возвращает путь к папке с бэкапами.
    Если передан backup_path, использует его.
    Иначе показывает интерактивный список для выбора.
    """
    if backup_path:
        selected = Path(backup_path)
        if not selected.exists():
            print(f"❌ Указанная папка не существует: {selected}")
            sys.exit(1)
        return selected

    dirs = list_backup_dirs()
    if not dirs:
        print("❌ В папке BACKUP_ROOT не найдено ни одной папки с бэкапами.")
        sys.exit(1)

    print("📁 Доступные папки с бэкапами:")
    for idx, d in enumerate(dirs, start=1):
        print(f"  {idx}. {d.name}")

    while True:
        try:
            choice = input("Выберите номер папки (или 'q' для выхода): ").strip().lower()
            if choice == 'q':
                print("Выход.")
                sys.exit(0)
            num = int(choice)
            if 1 <= num <= len(dirs):
                return dirs[num - 1]
            else:
                print(f"❌ Неверный номер. Введите число от 1 до {len(dirs)}.")
        except ValueError:
            print("❌ Введите число или 'q'.")

def confirm_action(message):
    """Запрашивает подтверждение у пользователя."""
    response = input(f"{message} (y/N): ").strip().lower()
    return response == 'y'

# ==================== ВОССТАНОВЛЕНИЕ PostgreSQL ====================
def restore_postgres(backup_dir):
    """Восстанавливает PostgreSQL из дампа."""
    dump_file = backup_dir / "postgres_backup.dump"
    if not dump_file.exists():
        print(f"❌ Файл дампа не найден: {dump_file}")
        return False

    print("🟣 Восстановление PostgreSQL...")
    if not confirm_action("⚠️ Это удалит текущую базу данных и пересоздаст её из бэкапа. Продолжить?"):
        print("Отменено.")
        return False

    cmd = [
        'docker', 'exec', '-i',
        PG_CONTAINER,
        'pg_restore', '-U', PG_USER, '-d', PG_DB, '-c', '--if-exists'
    ]
    try:
        with open(dump_file, 'rb') as f:
            result = subprocess.run(cmd, stdin=f, stderr=subprocess.PIPE)
        if result.returncode != 0:
            print(f"❌ Ошибка восстановления PostgreSQL: {result.stderr.decode()}")
            return False
        print("✅ PostgreSQL восстановлен успешно.")
        return True
    except Exception as e:
        print(f"❌ Исключение при восстановлении PostgreSQL: {e}")
        return False

# ==================== ВОССТАНОВЛЕНИЕ Redis ====================
def restore_redis(backup_dir):
    """Восстанавливает Redis из RDB или AOF."""
    rdb_file = backup_dir / "redis_dump.rdb"
    aof_file = backup_dir / "redis_appendonly.aof"
    redis_file = None
    file_type = None
    if rdb_file.exists():
        redis_file = rdb_file
        file_type = "RDB"
    elif aof_file.exists():
        redis_file = aof_file
        file_type = "AOF"
    else:
        print("❌ Не найден ни RDB, ни AOF файл для Redis.")
        return False

    print(f"🔴 Восстановление Redis из {file_type}...")
    if not confirm_action("⚠️ Это заменит текущие данные Redis. Продолжить?"):
        print("Отменено.")
        return False

    dest_path = f"{REDIS_CONTAINER}:{REDIS_DATA_PATH}/dump.rdb" if file_type == "RDB" else f"{REDIS_CONTAINER}:{REDIS_DATA_PATH}/appendonly.aof"
    try:
        subprocess.run(
            ["docker", "cp", str(redis_file), dest_path],
            check=True, stderr=subprocess.PIPE
        )
        print("Файл скопирован в контейнер.")
        subprocess.run(["docker", "restart", REDIS_CONTAINER], check=True, stderr=subprocess.PIPE)
        print(f"✅ Redis перезапущен, данные восстановлены.")
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ Ошибка при копировании или перезапуске Redis: {e.stderr.decode()}")
        return False

# ==================== ВОССТАНОВЛЕНИЕ Qdrant ====================
def restore_qdrant(backup_dir):
    """Восстанавливает коллекции Qdrant из снапшотов (интерактивно)."""
    snapshots_dir = backup_dir / "qdrant_snapshots"
    if not snapshots_dir.exists():
        print("❌ Папка со снапшотами Qdrant не найдена.")
        return False

    snapshot_files = list(snapshots_dir.glob("*.snapshot"))
    if not snapshot_files:
        print("❌ Нет файлов снапшотов для Qdrant.")
        return False

    print(f"🧠 Восстановление Qdrant: найдено {len(snapshot_files)} снапшотов.")
    if not confirm_action("⚠️ Это заменит существующие коллекции с такими же именами. Продолжить?"):
        print("Отменено.")
        return False

    success = True
    for snap_file in snapshot_files:
        stem = snap_file.stem
        # Пытаемся извлечь имя коллекции из имени файла (берём часть до первого '_')
        if '_' in stem:
            collection_name = stem.split('_')[0]
        else:
            collection_name = stem
        print(f"   Восстановление коллекции '{collection_name}' из {snap_file.name}...")
        # Копируем снапшот в контейнер (в папку /qdrant/storage/snapshots)
        # Предполагаем, что в контейнере есть папка /qdrant/storage/snapshots
        container_snapshots_path = "/qdrant/storage/snapshots"
        dest_path = f"{QDRANT_CONTAINER}:{container_snapshots_path}/{snap_file.name}"
        try:
            subprocess.run(
                ["docker", "cp", str(snap_file), dest_path],
                check=True, stderr=subprocess.PIPE
            )
            print(f"   Снапшот скопирован в контейнер: {dest_path}")
            # Теперь вызываем REST API для восстановления
            restore_url = f"http://{QDRANT_HOST}:{QDRANT_PORT}/collections/{collection_name}/snapshots/restore"
            payload = {"location": f"{container_snapshots_path}/{snap_file.name}"}
            resp = requests.post(restore_url, json=payload, timeout=30)
            if resp.status_code == 200:
                print(f"✅ Коллекция '{collection_name}' восстановлена.")
            else:
                print(f"❌ Ошибка восстановления коллекции '{collection_name}': {resp.status_code} - {resp.text}")
                success = False
        except subprocess.CalledProcessError as e:
            print(f"❌ Ошибка копирования снапшота в контейнер: {e.stderr.decode()}")
            success = False
        except Exception as e:
            print(f"❌ Ошибка при восстановлении коллекции '{collection_name}': {e}")
            success = False
    return success

# ==================== ГЛАВНАЯ ФУНКЦИЯ ====================
def main():
    # Если передан аргумент командной строки, используем его как путь к папке
    if len(sys.argv) > 1:
        backup_path = sys.argv[1]
        backup_dir = Path(backup_path)
        if not backup_dir.exists():
            print(f"❌ Указанная папка не существует: {backup_dir}")
            sys.exit(1)
    else:
        backup_dir = select_backup_dir()

    print(f"📁 Восстановление из папки: {backup_dir}")

    results = {
        "PostgreSQL": restore_postgres(backup_dir),
        "Redis": restore_redis(backup_dir),
        "Qdrant": restore_qdrant(backup_dir),
    }

    print("\n" + "=" * 50)
    print("📊 ИТОГИ ВОССТАНОВЛЕНИЯ:")
    for name, ok in results.items():
        print(f"  {'✅' if ok else '❌'} {name}")
    print("=" * 50)

    if all(results.values()):
        print("🎉 Все сервисы восстановлены успешно!")
    else:
        print("⚠️ Некоторые восстановления завершились с ошибками. Проверьте логи выше.")

if __name__ == "__main__":
    main()