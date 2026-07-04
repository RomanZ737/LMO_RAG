"""
Dependencies for API routes.
"""

from app.db.models import User

async def get_current_user() -> User:
    """
    Временная заглушка: возвращает тестового пользователя без запроса к БД.
    После того как `/documents/upload` заработает, мы заменим на реальную логику.
    """
    # Создаём пользователя с id=1 (это должно соответствовать данным в БД, но пока просто заглушка)
    user = User(
        id=1,
        username="test_user",
        email="test@example.com",
        hashed_password="dummy",
        is_active=True,
    )
    return user