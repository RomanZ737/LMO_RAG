from qdrant_client import QdrantClient

from app.core.config import settings

qdrant_client = QdrantClient(
    host=settings.QDRANT_HOST,
    port=settings.QDRANT_PORT,
    timeout=60,  # секунд, можно увеличить до 120
    grpc_options={"grpc.max_receive_message_length": 100 * 1024 * 1024},
)