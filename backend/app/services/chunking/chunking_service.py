"""
Semantic chunking service with adaptive analysis.
Разбивает документ на чанки, адаптируясь к его структуре.
"""

import re
from typing import List, Dict, Any, Optional, Tuple
from app.core.config import settings


class ChunkingService:
    def __init__(self):
        self.chunk_size = settings.RAG_CHUNK_SIZE          # 4000
        self.chunk_overlap = settings.RAG_CHUNK_OVERLAP    # 500
        self.min_chunk_size = getattr(settings, 'RAG_MIN_CHUNK_SIZE', 300)

    def chunk_pages(self, pages: List[Dict[str, Any]], base_metadata: Dict[str, Any]) -> List[Dict[str, Any]]:
        print(f"🧩 Chunking with size={self.chunk_size}, overlap={self.chunk_overlap}")

        # 1. Собираем все блоки
        all_blocks = []
        for page in pages:
            page_num = page["page_num"]
            for block in page.get("blocks", []):
                text = block["text"].strip()
                if len(text) < 2:
                    continue
                all_blocks.append({
                    "page_num": page_num,
                    "text": text,
                    "bbox": block["bbox"],
                    "size": block.get("size", 0),
                    "flags": block.get("flags", 0),
                })

        if not all_blocks:
            return []

        # 2. Анализируем документ для выбора стратегии
        analysis = self._analyze_document(all_blocks)
        heading_threshold = analysis["heading_threshold"]
        use_bold = analysis["use_bold"]
        print(f"📊 Анализ документа: threshold={heading_threshold}, use_bold={use_bold}")

        # 3. Определяем заголовки с адаптивными параметрами
        avg_size = sum(b["size"] for b in all_blocks) / len(all_blocks)
        threshold_size = avg_size * heading_threshold

        headings = []
        current_title = ""

        for i, block in enumerate(all_blocks):
            is_heading = block["size"] > threshold_size
            if use_bold and (block["flags"] & 4):
                is_heading = True

            text_len = len(block["text"])
            # Если блок содержит номер раздела (1.2.3), считаем его заголовком
            if re.match(r'^\d+(\.\d+)*\s+', block["text"]):
                is_heading = True

            if is_heading and text_len >= 20 and not block["text"].isdigit():
                current_title = block["text"]
                headings.append((i, current_title))

        # Если заголовков нет, считаем весь документ одним разделом
        if not headings:
            headings = [(0, "")]

        # 4. Группируем по разделам
        sections = []
        for idx, (h_idx, title) in enumerate(headings):
            start = h_idx
            end = headings[idx + 1][0] if idx + 1 < len(headings) else len(all_blocks)
            if start == end:
                continue
            sections.append({
                "title": title,
                "start_idx": start,
                "end_idx": end,
                "blocks": all_blocks[start:end],
            })

        # 5. Разбиваем разделы на чанки
        chunks = []
        chunk_index = 0

        for section in sections:
            section_blocks = section["blocks"]
            section_text = " ".join(b["text"] for b in section_blocks)
            section_len = len(section_text)

            if section_len <= self.chunk_size:
                chunk = self._create_chunk(section_blocks, section["title"], base_metadata, chunk_index)
                chunks.append(chunk)
                chunk_index += 1
            else:
                sub_chunks = self._split_large_section(section_blocks, section["title"], base_metadata, chunk_index)
                chunks.extend(sub_chunks)
                chunk_index += len(sub_chunks)

        # 6. Объединяем маленькие чанки
        chunks = self._merge_small_chunks(chunks)
        return chunks

    def _analyze_document(self, blocks: List[Dict]) -> Dict[str, Any]:
        """
        Анализирует документ и возвращает параметры для чанкинга.
        """
        sizes = [b["size"] for b in blocks]
        avg_size = sum(sizes) / len(sizes)
        max_size = max(sizes) if sizes else 0

        # Доля жирных блоков
        bold_count = sum(1 for b in blocks if b["flags"] & 4)
        bold_ratio = bold_count / len(blocks)

        # Доля блоков с нумерацией (например, "1.2.3")
        numbered_pattern = re.compile(r'^\d+(\.\d+)*\s+')
        numbered_count = sum(1 for b in blocks if numbered_pattern.match(b["text"]))
        numbered_ratio = numbered_count / len(blocks)

        # Средняя длина текста
        avg_length = sum(len(b["text"]) for b in blocks) / len(blocks)

        # Определяем параметры
        # Если много жирных блоков (>30%) и их размер близок к среднему, то жирный шрифт не является признаком заголовка
        use_bold = bold_ratio < 0.3

        # Если есть нумерация, это хороший признак структуры, можно снизить порог
        if numbered_ratio > 0.05:
            heading_threshold = 1.3
        else:
            # Если много жирного и маленькие блоки, возможно, это акценты, а не заголовки
            if bold_ratio > 0.2 and avg_length < 50:
                heading_threshold = 2.5  # высокий порог
            else:
                heading_threshold = 1.8  # стандартный

        # Для документов с крупными блоками (средний размер > 12) можно снизить порог
        if avg_size > 12:
            heading_threshold = max(heading_threshold * 0.9, 1.2)

        # Если почти нет жирного и нет нумерации, возможно, это плоская структура — используем высокий порог
        if bold_ratio < 0.05 and numbered_ratio < 0.02:
            heading_threshold = 2.0

        return {
            "heading_threshold": heading_threshold,
            "use_bold": use_bold,
            "avg_size": avg_size,
            "bold_ratio": bold_ratio,
            "numbered_ratio": numbered_ratio,
        }

    def _create_chunk(
        self,
        blocks: List[Dict],
        title: str,
        base_metadata: Dict,
        chunk_index: int,
    ) -> Dict[str, Any]:
        """Создаёт чанк из списка блоков."""
        text = " ".join(b["text"] for b in blocks)
        page_start = blocks[0]["page_num"]
        page_end = blocks[-1]["page_num"]

        bboxes = [
            {
                "page": b["page_num"],
                "x0": b["bbox"][0],
                "y0": b["bbox"][1],
                "x1": b["bbox"][2],
                "y1": b["bbox"][3],
            }
            for b in blocks
        ]

        meta = base_metadata.copy()
        meta.update({
            "chunk_index": chunk_index,
            "page_start": page_start,
            "page_end": page_end,
            "section_title": title,
            "bboxes": bboxes,
        })

        return {
            "text": text,
            "metadata": meta,
        }

    def _split_large_section(
        self,
        blocks: List[Dict],
        title: str,
        base_metadata: Dict,
        chunk_index: int,
    ) -> List[Dict[str, Any]]:
        """
        Разбивает большой раздел на несколько чанков, стараясь сохранить логическую целостность.
        """
        # Сначала пробуем разбить по маркерам списка
        marker_pattern = re.compile(r'^(\s*[•\-*]\s*|\s*\d+\.\s*)')
        start_indices = []
        for i, block in enumerate(blocks):
            if marker_pattern.match(block["text"]):
                start_indices.append(i)

        if start_indices:
            # Группируем по маркерам
            groups = []
            for idx, marker_pos in enumerate(start_indices):
                start = marker_pos
                end = start_indices[idx + 1] if idx + 1 < len(start_indices) else len(blocks)
                groups.append(blocks[start:end])
            result_chunks = []
            for group in groups:
                group_text = " ".join(b["text"] for b in group)
                if len(group_text) <= self.chunk_size:
                    result_chunks.append(self._create_chunk(group, title, base_metadata, chunk_index))
                    chunk_index += 1
                else:
                    sub_chunks = self._split_by_sentences(group, title, base_metadata, chunk_index)
                    result_chunks.extend(sub_chunks)
                    chunk_index += len(sub_chunks)
            return result_chunks
        else:
            # Нет маркеров — разбиваем по предложениям
            return self._split_by_sentences(blocks, title, base_metadata, chunk_index)

    def _split_by_sentences(
        self,
        blocks: List[Dict],
        title: str,
        base_metadata: Dict,
        chunk_index: int,
    ) -> List[Dict[str, Any]]:
        """
        Разбивает блоки на чанки по границам предложений.
        """
        temp_blocks = []
        temp_len = 0
        result_chunks = []

        for block in blocks:
            block_text = block["text"]
            block_len = len(block_text) + 1
            if temp_len + block_len > self.chunk_size and temp_len > 0:
                # Сохраняем текущий чанк
                result_chunks.append(self._create_chunk(temp_blocks, title, base_metadata, chunk_index))
                chunk_index += 1
                # Начинаем новый чанк с перекрытием
                overlap_blocks = []
                overlap_len = 0
                for b in reversed(temp_blocks):
                    b_len = len(b["text"]) + 1
                    if overlap_len + b_len <= self.chunk_overlap:
                        overlap_blocks.insert(0, b)
                        overlap_len += b_len
                    else:
                        break
                temp_blocks = overlap_blocks
                temp_len = overlap_len
            temp_blocks.append(block)
            temp_len += block_len

        if temp_blocks:
            result_chunks.append(self._create_chunk(temp_blocks, title, base_metadata, chunk_index))

        return result_chunks

    def _merge_small_chunks(self, chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Объединяет слишком маленькие чанки с соседними.
        """
        if len(chunks) < 2:
            return chunks

        merged = []
        i = 0
        while i < len(chunks):
            chunk = chunks[i]
            text_len = len(chunk["text"])
            # Если чанк слишком маленький, пытаемся объединить с соседним
            if text_len < self.min_chunk_size and i + 1 < len(chunks):
                next_chunk = chunks[i + 1]
                # Проверяем, не превысит ли объединённая длина лимит
                combined_len = text_len + len(next_chunk["text"])
                if combined_len <= self.chunk_size * 1.2:  # разрешаем небольшое превышение
                    # Объединяем блоки
                    merged_blocks = chunk.get("metadata", {}).get("bboxes", []) + next_chunk.get("metadata", {}).get("bboxes", [])
                    merged_text = chunk["text"] + " " + next_chunk["text"]
                    # Берём заголовок из первого чанка
                    section_title = chunk["metadata"].get("section_title", "")
                    # Создаём новый чанк
                    new_chunk = {
                        "text": merged_text,
                        "metadata": chunk["metadata"].copy(),
                    }
                    new_chunk["metadata"]["bboxes"] = merged_blocks
                    new_chunk["metadata"]["page_end"] = next_chunk["metadata"].get("page_end", chunk["metadata"].get("page_end"))
                    new_chunk["metadata"]["section_title"] = section_title
                    merged.append(new_chunk)
                    i += 2
                    continue
            # Если не удалось объединить, оставляем как есть
            merged.append(chunk)
            i += 1

        return merged