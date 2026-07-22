"""
Semantic chunking with two-level approach:
1. Build section tree (logical blocks) based on headings.
2. Group logical blocks into chunks by size.
3. Prepend hierarchy header to each chunk for context.
"""

import re
from typing import List, Dict, Any, Optional
from app.core.config import settings


class ChunkingService:
    def __init__(self):
        # Все настройки берутся из config.py
        self.chunk_size = getattr(settings, 'RAG_CHUNK_SIZE', 3000)   # теперь 3000 по умолчанию
        self.min_chunk_size = getattr(settings, 'RAG_MIN_CHUNK_SIZE', 700)
        self.chunk_overlap = getattr(settings, 'RAG_CHUNK_OVERLAP', 0)  # не используется
        self.semantic_chunking = getattr(settings, 'SEMANTIC_CHUNKING', True)

    # ------------------ Основной метод ------------------
    def chunk_pages(self, pages: List[Dict[str, Any]], base_metadata: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not pages:
            return []

        print(f"🧩 Chunking with two-level approach: size={self.chunk_size}, no overlap")

        # 1. Извлекаем логические блоки (по маркерам)
        logical_blocks = self._extract_logical_blocks_simple(pages)

        # 2. Группируем блоки в чанки по размеру
        chunks = self._chunk_logical_blocks_into_chunks(logical_blocks, base_metadata)

        # 3. Пост-обработка (удаление дублей, объединение мелких)
        chunks = self._post_process(chunks)

        return chunks

    # ------------------ Извлечение логических блоков ------------------
    def _extract_logical_blocks_simple(self, pages: List[Dict]) -> List[Dict]:
        """Собирает все блоки и разбивает на логические блоки по маркерам."""
        all_blocks = []
        for page in pages:
            blocks = page.get("blocks", [])
            # Фильтруем слишком короткие
            filtered = [b for b in blocks if len(b.get("text", "").strip()) > 2]
            # Добавляем номер страницы в каждый блок (если нет)
            for b in filtered:
                if "page_num" not in b:
                    b["page_num"] = page.get("page_num", 1)
            all_blocks.extend(filtered)

        if not all_blocks:
            return []

        # Паттерны для маркеров
        roman_pattern = re.compile(r'^[IVX]+\.\s*')
        section_pattern = re.compile(r'^(\d+)\.\s*')
        # Для пунктов >10
        marker_pattern = re.compile(r'^(\d+)\.\s+')

        logical_blocks = []
        current_blocks = []
        current_title = ""
        current_page_start = 1
        current_page_end = 1

        def flush():
            nonlocal current_blocks, current_title, current_page_start, current_page_end
            if current_blocks:
                text = " ".join(b.get("text", "") for b in current_blocks).strip()
                if text:
                    logical_blocks.append({
                        "title": current_title,
                        "text": text,
                        "page_start": current_page_start,
                        "page_end": current_page_end,
                        "blocks": current_blocks
                    })
                current_blocks = []
                current_title = ""

        for block in all_blocks:
            text = block.get("text", "").strip()
            if not text:
                continue

            is_marker = False
            title = ""
            # Проверяем, является ли блок маркером
            if roman_pattern.match(text) or section_pattern.match(text):
                is_marker = True
                title = text
            else:
                match = marker_pattern.match(text)
                if match and len(text) > 10:  # не номер страницы
                    num = int(match.group(1))
                    if num > 10:  # пункты >10
                        is_marker = True
                        title = text

            if is_marker:
                flush()
                current_title = title
                current_blocks = [block]
                current_page_start = block.get("page_num", 1)
                current_page_end = current_page_start
            else:
                current_blocks.append(block)
                current_page_end = block.get("page_num", current_page_start)

        flush()
        return logical_blocks

    # ------------------ Группировка логических блоков в чанки ------------------
    def _chunk_logical_blocks_into_chunks(self, logical_blocks: List[Dict], base_metadata: Dict) -> List[Dict]:
        chunks = []
        current_blocks = []
        current_size = 0

        for lb in logical_blocks:
            lb_text = lb["text"]
            lb_len = len(lb_text)
            # Если текущий чанк + этот блок не превышают размер, добавляем
            if current_size + lb_len <= self.chunk_size:
                current_blocks.append(lb)
                current_size += lb_len
            else:
                # Если текущий чанк не пуст, сохраняем его
                if current_blocks:
                    chunk = self._create_chunk_from_logical_blocks(current_blocks, base_metadata)
                    if chunk:
                        chunks.append(chunk)
                # Начинаем новый чанк с этого блока
                current_blocks = [lb]
                current_size = lb_len

        # Сохраняем последний чанк
        if current_blocks:
            chunk = self._create_chunk_from_logical_blocks(current_blocks, base_metadata)
            if chunk:
                chunks.append(chunk)

        return chunks

    # ------------------ Создание чанка из списка логических блоков ------------------
    def _create_chunk_from_logical_blocks(self, logical_blocks: List[Dict], base_metadata: Dict) -> Optional[Dict]:
        if not logical_blocks:
            return None

        # Склеиваем тексты с разделителем
        texts = [lb["text"] for lb in logical_blocks]
        full_text = "\n\n".join(texts)
        if not full_text.strip():
            return None

        # ---- ИСПРАВЛЕНИЕ: добавляем иерархию в начало текста ----
        # Собираем иерархию из всех блоков (обычно она одинаковая, но возьмём первую непустую)
        hierarchy = {}
        for lb in logical_blocks:
            if lb.get("hierarchy"):
                hierarchy = lb["hierarchy"]
                break
        # Если иерархии нет, попробуем собрать из заголовков
        if not hierarchy:
            titles = [lb["title"] for lb in logical_blocks if lb["title"]]
            for i, title in enumerate(titles):
                hierarchy[f"level_{i+1}"] = title

        # Формируем строку-заголовок для контекста
        header_parts = []
        # Сортируем ключи, чтобы сохранить порядок уровней
        for key in sorted(hierarchy.keys()):
            if hierarchy[key]:
                header_parts.append(hierarchy[key])
        header = " | ".join(header_parts) if header_parts else "Документ"

        # Вставляем заголовок в начало текста
        full_text_with_header = f"{header}\n\n{full_text}"

        # Остальные метаданные
        page_start = logical_blocks[0]["page_start"]
        page_end = logical_blocks[-1]["page_end"]

        # Собираем все блоки для координат
        all_blocks = []
        for lb in logical_blocks:
            all_blocks.extend(lb["blocks"])

        bboxes = []
        for b in all_blocks:
            if "bbox" in b:
                bboxes.append({
                    "page": b.get("page_num", page_start),
                    "x0": b["bbox"][0],
                    "y0": b["bbox"][1],
                    "x1": b["bbox"][2],
                    "y1": b["bbox"][3],
                })

        meta = base_metadata.copy()
        meta.update({
            "section_title": header,  # теперь это полный путь
            "hierarchy": hierarchy,
            "page_start": page_start,
            "page_end": page_end,
            "bboxes": bboxes,
        })
        return {"text": full_text_with_header, "metadata": meta}

    # ------------------ Пост-обработка (дедупликация, объединение) ------------------
    def _post_process(self, chunks: List[Dict]) -> List[Dict]:
        # Нормализация для сравнения
        def normalize(text: str) -> str:
            text = text.lower().strip()
            text = re.sub(r'\s+', ' ', text)
            text = re.sub(r'[^\w\s]', '', text)
            return text

        # 1. Удаление точных дублей
        seen_norm = {}
        unique_chunks = []
        for chunk in chunks:
            text = chunk["text"].strip()
            norm = normalize(text)
            if norm not in seen_norm:
                seen_norm[norm] = text
                unique_chunks.append(chunk)
            else:
                print(f"⚠️ Удалён дубль (нормализованный): {text[:50]}...")

        # 2. Удаление чанков, которые являются подстроками других
        unique_chunks.sort(key=lambda x: len(x["text"]), reverse=True)
        filtered = []
        for i, chunk in enumerate(unique_chunks):
            text = chunk["text"]
            norm = normalize(text)
            is_sub = False
            for j, other in enumerate(unique_chunks):
                if i == j:
                    continue
                other_norm = normalize(other["text"])
                if norm in other_norm and len(norm) < len(other_norm):
                    is_sub = True
                    print(f"⚠️ Удалён чанк-подстрока: {text[:50]}...")
                    break
            if not is_sub:
                filtered.append(chunk)
        unique_chunks = filtered

        # 3. Удаление похожих (Jaccard > 0.8)
        final = []
        for i, chunk in enumerate(unique_chunks):
            text_i = chunk["text"]
            norm_i = normalize(text_i)
            words_i = set(norm_i.split())
            is_dup = False
            for existing in final:
                norm_e = normalize(existing["text"])
                if not norm_e:
                    continue
                if abs(len(norm_i) - len(norm_e)) / max(len(norm_i), len(norm_e), 1) > 0.2:
                    continue
                words_e = set(norm_e.split())
                if not words_i or not words_e:
                    continue
                intersection = words_i & words_e
                union = words_i | words_e
                jaccard = len(intersection) / len(union) if union else 0
                if jaccard > 0.8:
                    print(f"⚠️ Удалён похожий чанк (Jaccard={jaccard:.2f}): {text_i[:50]}...")
                    is_dup = True
                    break
            if not is_dup:
                final.append(chunk)

        # 4. Принудительное объединение маленьких чанков
        merged = self._force_merge_small_chunks(final)

        # 5. Индексы и связи
        for i, chunk in enumerate(merged):
            chunk["metadata"]["chunk_index"] = i
            if i > 0:
                chunk["metadata"]["prev_chunk_id"] = i-1
            if i < len(merged)-1:
                chunk["metadata"]["next_chunk_id"] = i+1
        return merged

    def _force_merge_small_chunks(self, chunks: List[Dict]) -> List[Dict]:
        if len(chunks) < 2:
            return chunks
        merged = []
        i = 0
        while i < len(chunks):
            chunk = chunks[i]
            text_len = len(chunk["text"])
            if text_len < self.min_chunk_size and i+1 < len(chunks):
                next_chunk = chunks[i+1]
                combined_len = text_len + len(next_chunk["text"])
                if combined_len <= self.chunk_size * 1.5:
                    merged_text = chunk["text"] + "\n\n" + next_chunk["text"]
                    merged_blocks = chunk["metadata"].get("bboxes", []) + next_chunk["metadata"].get("bboxes", [])
                    new_meta = chunk["metadata"].copy()
                    new_meta.update({
                        "page_end": next_chunk["metadata"].get("page_end", new_meta.get("page_end")),
                        "bboxes": merged_blocks,
                        "section_title": chunk["metadata"].get("section_title", "")
                    })
                    merged.append({
                        "text": merged_text,
                        "metadata": new_meta
                    })
                    i += 2
                    continue
            merged.append(chunk)
            i += 1
        # Проверяем последний
        if merged and len(merged) >= 2:
            last = merged[-1]
            if len(last["text"]) < self.min_chunk_size:
                prev = merged[-2]
                if len(prev["text"]) + len(last["text"]) <= self.chunk_size * 1.5:
                    merged_text = prev["text"] + "\n\n" + last["text"]
                    merged_blocks = prev["metadata"].get("bboxes", []) + last["metadata"].get("bboxes", [])
                    new_meta = prev["metadata"].copy()
                    new_meta.update({
                        "page_end": last["metadata"].get("page_end", new_meta.get("page_end")),
                        "bboxes": merged_blocks,
                        "section_title": prev["metadata"].get("section_title", "")
                    })
                    merged[-2] = {
                        "text": merged_text,
                        "metadata": new_meta
                    }
                    merged.pop()
        return merged