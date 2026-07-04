"""
Chunking service with section title detection and bounding box preservation.
"""

from typing import List, Dict, Any, Tuple, Optional
from app.core.config import settings


class ChunkingService:
    def __init__(self):
        self.chunk_size = settings.RAG_CHUNK_SIZE          # 500 символов
        self.chunk_overlap = settings.RAG_CHUNK_OVERLAP    # 50 символов

    def chunk_pages(self, pages: List[Dict[str, Any]], base_metadata: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Разбивает документ на чанки, сохраняя номера страниц, заголовки и координаты блоков.

        Args:
            pages: список страниц, каждая содержит:
                - page_num: int
                - blocks: List[Dict] с полями: text, bbox (x0,y0,x1,y1), size, flags
            base_metadata: общие метаданные документа.

        Returns:
            List[Dict]: чанки с полями:
                - text: str
                - metadata: словарь с page_start, page_end, section_title, bboxes, chunk_index и др.
        """
        # 1. Собираем все блоки с информацией о странице
        all_blocks = []
        for page in pages:
            page_num = page["page_num"]
            for block in page.get("blocks", []):
                all_blocks.append({
                    "page_num": page_num,
                    "text": block["text"],
                    "bbox": block["bbox"],  # (x0, y0, x1, y1)
                    "size": block.get("size", 0),
                    "flags": block.get("flags", 0),
                })

        if not all_blocks:
            return []

        # 2. Определяем заголовки разделов (по размеру шрифта и жирности)
        #    Для простоты считаем заголовком блок с size > среднего или flags & 4 (жирный)
        avg_size = sum(b["size"] for b in all_blocks) / len(all_blocks) if all_blocks else 0
        threshold_size = avg_size * 1.2  # на 20% больше среднего

        section_titles = []  # список (page_num, title_text)
        current_title = ""

        for block in all_blocks:
            is_heading = (
                block["size"] > threshold_size or
                (block["flags"] & 4)  # жирный шрифт (обычно бит 2)
            )
            if is_heading and len(block["text"]) < 200:  # заголовок не должен быть слишком длинным
                current_title = block["text"]
            section_titles.append({
                "page_num": block["page_num"],
                "title": current_title,
            })

        # 3. Разбиваем блоки на чанки с перекрытием (по символам)
        chunks = []
        chunk_index = 0
        start = 0
        total_blocks = len(all_blocks)

        while start < total_blocks:
            # Собираем блоки, пока общая длина текста не превысит chunk_size
            end = start
            current_length = 0
            while end < total_blocks:
                block_len = len(all_blocks[end]["text"]) + 1  # +1 для пробела
                if current_length + block_len > self.chunk_size and current_length > 0:
                    break
                current_length += block_len
                end += 1

            # Если не набрали ни одного блока (очень длинный блок) – берем хотя бы один
            if end == start:
                end = start + 1

            # Формируем чанк
            chunk_blocks = all_blocks[start:end]
            chunk_text = " ".join(b["text"] for b in chunk_blocks)

            # Определяем страницы
            page_start = chunk_blocks[0]["page_num"]
            page_end = chunk_blocks[-1]["page_num"]

            # Определяем заголовок раздела (последний заголовок перед чанком)
            section_title = self._get_section_title(section_titles, start, end, all_blocks)

            # Собираем bounding boxes всех блоков чанка
            bboxes = [
                {
                    "page": b["page_num"],
                    "x0": b["bbox"][0],
                    "y0": b["bbox"][1],
                    "x1": b["bbox"][2],
                    "y1": b["bbox"][3],
                }
                for b in chunk_blocks
            ]

            chunk_meta = base_metadata.copy()
            chunk_meta.update({
                "chunk_index": chunk_index,
                "page_start": page_start,
                "page_end": page_end,
                "section_title": section_title,
                "bboxes": bboxes,
                "start_block": start,
                "end_block": end,
            })

            chunks.append({
                "text": chunk_text,
                "metadata": chunk_meta,
            })

            chunk_index += 1
            # Перекрытие: отступаем на количество блоков, соответствующее chunk_overlap символам
            overlap_chars = 0
            overlap_start = start
            while overlap_start < end and overlap_chars < self.chunk_overlap:
                overlap_chars += len(all_blocks[overlap_start]["text"]) + 1
                overlap_start += 1
            start = overlap_start
            if start >= total_blocks:
                break

        return chunks

    def _get_section_title(self, section_titles: List[Dict], start_idx: int, end_idx: int, all_blocks: List) -> str:
        """Возвращает последний заголовок, встреченный до начала чанка."""
        # Находим последний заголовок на страницах, предшествующих чанку
        if start_idx == 0:
            return ""
        # Ищем заголовок среди блоков до start_idx
        for i in range(start_idx - 1, -1, -1):
            title = section_titles[i]["title"]
            if title:
                return title
        return ""