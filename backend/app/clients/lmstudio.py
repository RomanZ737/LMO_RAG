import httpx

from app.core.config import settings


async def get_lmstudio_client():
    return httpx.AsyncClient(
        base_url=settings.LMSTUDIO_URL,
        timeout=60
    )