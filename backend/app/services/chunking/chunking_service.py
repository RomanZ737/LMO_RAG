"""
Semantic chunking service with adaptive analysis and multiple strategies.
Консервативная версия с группировкой пунктов, принудительным объединением мелких чанков и удалением дублей.
Отключено перекрытие (chunk_overlap = 0) для устранения дублей.
"""

import re
from typing import List, Dict, Any, Optional, Tuple
from app.core.config import settings


class ChunkingService:
    def __init__(self):
        self.chunk_size = getattr(settings, 'RAG_CHUNK_SIZE', 8000)
        self.chunk_overlap = 0  # отключаем перекрытие для устранения дублей
        self.min_chunk_size = getattr(settings, 'RAG_MIN_CHUNK_SIZE', 700)
        self.structure_change_threshold = 0.3
        self.window_size = 50

    # ------------------ Основной метод ------------------
    def chunk_pages(self, pages: List[Dict[str, Any]], base_metadata: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not pages:
            return []

        print(f"🧩 Chunking with adaptive strategies: size={self.chunk_size}, overlap={self.chunk_overlap} (отключён)")

        # 1. Извлекаем все блоки и признаки страниц
        all_blocks, page_features = self._extract_all_blocks_and_features(pages)

        if not all_blocks:
            return []

        # 2. Определяем границы структурных блоков (по изменению признаков)
        boundaries = self._detect_structure_boundaries(page_features)
        print(f"📐 Обнаружены границы структурных блоков: {boundaries}")

        # 3. Разбиваем страницы на части по границам
        page_ranges = self._split_pages_by_boundaries(len(pages), boundaries)

        # 4. Для каждой части строим дерево разделов и применяем стратегии
        all_chunks = []
        for start_page, end_page in page_ranges:
            part_pages = pages[start_page:end_page+1]
            sections = self._build_section_tree(part_pages, start_page)
            for section in sections:
                section_chunks = self._process_section(section, base_metadata)
                all_chunks.extend(section_chunks)

        # 5. Пост-обработка: удаление дублей, объединение мелких чанков
        all_chunks = self._post_process(all_chunks)
        return all_chunks

    # ------------------ Извлечение блоков и признаков ------------------
    def _extract_all_blocks_and_features(self, pages: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
        all_blocks = []
        page_features = []
        for page in pages:
            blocks = page.get("blocks", [])
            filtered_blocks = [b for b in blocks if len(b.get("text", "").strip()) > 2]
            all_blocks.extend(filtered_blocks)
            features = self._extract_page_features(page)
            page_features.append(features)
        return all_blocks, page_features

    def _extract_page_features(self, page: Dict) -> Dict[str, float]:
        blocks = page.get("blocks", [])
        if not blocks:
            return {"table_density": 0, "list_density": 0, "heading_density": 0, "avg_font_size": 0}

        list_pattern = re.compile(r'^\s*[•\-*]\s*|^\s*\d+\.\s*')
        heading_pattern = re.compile(r'^\d+(\.\d+)*\s+')
        table_candidate_count = 0
        list_count = 0
        heading_count = 0
        total_size = 0
        total_blocks = len(blocks)

        for block in blocks:
            text = block.get("text", "").strip()
            size = block.get("size", 0)
            total_size += size
            flags = block.get("flags", 0)

            if "|" in text or "\t" in text or re.search(r'\s{3,}', text):
                table_candidate_count += 1
            if list_pattern.match(text):
                list_count += 1
            if heading_pattern.match(text) or (flags & 4 and len(text) > 10):
                heading_count += 1

        avg_size = total_size / total_blocks if total_blocks else 0
        return {
            "table_density": table_candidate_count / total_blocks if total_blocks else 0,
            "list_density": list_count / total_blocks if total_blocks else 0,
            "heading_density": heading_count / total_blocks if total_blocks else 0,
            "avg_font_size": avg_size
        }

    # ------------------ Обнаружение границ структурных блоков ------------------
    def _detect_structure_boundaries(self, page_features: List[Dict]) -> List[int]:
        if not page_features:
            return []
        n = len(page_features)
        boundaries = [0]
        if n < self.window_size:
            return boundaries
        prev_avg = self._compute_avg_features(page_features[0:self.window_size])
        current_pos = self.window_size
        while current_pos < n:
            next_win_end = min(current_pos + self.window_size, n)
            next_avg = self._compute_avg_features(page_features[current_pos:next_win_end])
            diff = self._feature_distance(prev_avg, next_avg)
            if diff > self.structure_change_threshold:
                boundaries.append(current_pos)
                prev_avg = next_avg
                current_pos = next_win_end
            else:
                current_pos += 1
                prev_avg = self._compute_avg_features(
                    page_features[current_pos:min(current_pos+self.window_size, n)]
                )
        if boundaries[-1] != n:
            boundaries.append(n)
        return boundaries

    def _compute_avg_features(self, features_slice: List[Dict]) -> Dict[str, float]:
        if not features_slice:
            return {"table_density": 0, "list_density": 0, "heading_density": 0, "avg_font_size": 0}
        avg = {}
        for key in features_slice[0].keys():
            avg[key] = sum(f[key] for f in features_slice) / len(features_slice)
        return avg

    def _feature_distance(self, f1: Dict, f2: Dict) -> float:
        diff = 0.0
        for key in f1.keys():
            if key == "avg_font_size":
                if f1[key] > 0:
                    diff += abs(f1[key] - f2[key]) / f1[key]
            else:
                diff += abs(f1[key] - f2[key])
        return diff / len(f1)

    def _split_pages_by_boundaries(self, total_pages: int, boundaries: List[int]) -> List[Tuple[int, int]]:
        ranges = []
        for i in range(len(boundaries)-1):
            start = boundaries[i]
            end = boundaries[i+1] - 1
            if start <= end:
                ranges.append((start, end))
        return ranges

    # ------------------ Построение дерева разделов (улучшенное) ------------------
    def _build_section_tree(self, pages: List[Dict], start_page_offset: int) -> List[Dict]:
        """
        Строит дерево разделов документа.
        Теперь заголовками считаются только крупные разделы (римские цифры, номера <= 10),
        а пункты (27., 28., 29.) игнорируются как заголовки.
        """
        all_blocks = []
        page_block_start_indices = []
        for page in pages:
            blocks = page.get("blocks", [])
            page_block_start_indices.append(len(all_blocks))
            all_blocks.extend([b for b in blocks if len(b.get("text", "").strip()) > 2])

        if not all_blocks:
            return []

        # Анализируем размеры шрифта для определения порога
        sizes = [b.get("size", 0) for b in all_blocks if b.get("size", 0) > 0]
        avg_size = sum(sizes) / len(sizes) if sizes else 12
        heading_threshold_size = avg_size * 1.5

        # Паттерны для разных типов заголовков
        roman_pattern = re.compile(r'^[IVX]+\.\s*')  # I., II., III., IV., V.
        section_pattern = re.compile(r'^\d+\.\s*')  # 1., 2., 3. (разделы)
        sub_pattern = re.compile(r'^[а-я]\)\s*|^\d\)\s*')  # подпункты (а), б), 1), 2)
        # Паттерн для пунктов (27., 28., 29. и т.д.) — их мы игнорируем
        # Они будут определяться по номеру > 10

        headings = []
        consecutive_items = 0  # счётчик пунктов подряд

        for i, block in enumerate(all_blocks):
            text = block.get("text", "").strip()
            size = block.get("size", 0)
            flags = block.get("flags", 0)
            bbox = block.get("bbox", [0, 0, 0, 0])

            if len(text) < 5:
                continue

            # Пропускаем колонтитулы (верхние/нижние 5% страницы)
            page_height = 800
            if bbox and len(bbox) == 4:
                y0, y1 = bbox[1], bbox[3]
                if (y0 < page_height * 0.05 or y1 > page_height * 0.95) and size < avg_size * 0.8:
                    continue

            is_heading = False
            heading_level = 0

            # 1. Римские цифры (I., II., III.) — всегда заголовки (уровень 1)
            if roman_pattern.match(text):
                is_heading = True
                heading_level = 1
                consecutive_items = 0

            # 2. Арабские цифры с точкой — заголовки, только если номер <= 10
            elif section_pattern.match(text):
                # Извлекаем номер
                num_match = re.search(r'(\d+)', text)
                if num_match:
                    num = int(num_match.group(1))
                    # Если номер <= 10 — это раздел (заголовок)
                    if num <= 10:
                        is_heading = True
                        heading_level = 2
                        consecutive_items = 0
                    else:
                        # Номер > 10 — это пункт, игнорируем как заголовок
                        is_heading = False
                        consecutive_items += 1

            # 3. Буквенные подпункты (а), б), в) или 1), 2) — игнорируем
            elif sub_pattern.match(text):
                is_heading = False
                consecutive_items = 0

            # 4. Жирный шрифт и большой размер — заголовок (запасной вариант)
            elif (flags & 4) and size > heading_threshold_size and len(text) > 20:
                is_heading = True
                heading_level = 3
                consecutive_items = 0

            # Если блок является заголовком, добавляем его в список
            if is_heading:
                # Определяем уровень (если не был задан явно)
                if heading_level == 0:
                    heading_level = self._infer_heading_level(block, avg_size)
                headings.append({
                    "block_idx": i,
                    "text": text,
                    "level": heading_level,
                    "size": size
                })
            else:
                # Сбрасываем счётчик пунктов, если встретили длинный текст
                if len(text) > 20:
                    consecutive_items = 0

        # Если заголовков нет, создаём фиктивный заголовок для всего документа
        if not headings:
            headings.append({
                "block_idx": 0,
                "text": "Документ",
                "level": 0,
                "size": 0
            })

        # Группировка заголовков: объединяем соседние, если между ними нет значимого текста
        # или если это пункты одного уровня с коротким текстом между ними
        grouped_headings = []
        i = 0
        while i < len(headings):
            current = headings[i]
            group_start = current["block_idx"]
            group_text = current["text"]
            group_level = current["level"]
            j = i + 1
            while j < len(headings):
                next_h = headings[j]
                # Проверяем текст между заголовками
                between_blocks = all_blocks[current["block_idx"] + 1: next_h["block_idx"]]
                between_text = " ".join(b.get("text", "") for b in between_blocks).strip()
                # Если между заголовками нет значимого текста (или очень мало) и уровни одинаковые — объединяем
                if len(between_text) < 50 and group_level == next_h["level"]:
                    group_text += " " + next_h["text"]
                    group_level = min(group_level, next_h["level"])
                    j += 1
                else:
                    # Если между ними есть текст, но это короткие пункты одного уровня — тоже объединяем
                    # Проверяем, нет ли в промежутке маркеров списка
                    has_list_marker = any(
                        re.match(r'^\s*[•\-*]\s*|^\s*\d+\.\s*', b.get("text", "")) for b in between_blocks)
                    if not has_list_marker and len(between_text) < 100 and group_level == next_h["level"]:
                        group_text += " " + next_h["text"]
                        group_level = min(group_level, next_h["level"])
                        j += 1
                    else:
                        break
            grouped_headings.append({
                "block_idx": group_start,
                "text": group_text,
                "level": group_level,
                "size": current["size"]
            })
            i = j

        # Строим секции по grouped_headings
        sections = []
        for idx, h in enumerate(grouped_headings):
            start_idx = h["block_idx"]
            end_idx = grouped_headings[idx + 1]["block_idx"] if idx + 1 < len(grouped_headings) else len(all_blocks)
            if start_idx == end_idx:
                continue
            blocks_sec = all_blocks[start_idx:end_idx]
            hierarchy = self._build_hierarchy(grouped_headings, idx)
            sections.append({
                "title": h["text"],
                "level": h["level"],
                "start_block_idx": start_idx,
                "end_block_idx": end_idx,
                "blocks": blocks_sec,
                "hierarchy": hierarchy,
                "page_start": self._get_page_for_block_index(start_idx, page_block_start_indices, start_page_offset),
                "page_end": self._get_page_for_block_index(end_idx - 1, page_block_start_indices, start_page_offset)
            })

        # Проверка на потерю блоков (защита от ошибок)
        total_blocks_in_sections = sum(len(sec["blocks"]) for sec in sections)
        if total_blocks_in_sections != len(all_blocks):
            print("⚠️ Обнаружена потеря блоков! Добавляем оставшиеся блоки в последнюю секцию.")
            if sections:
                last_sec = sections[-1]
                missing_start = last_sec["end_block_idx"]
                if missing_start < len(all_blocks):
                    missing_blocks = all_blocks[missing_start:]
                    last_sec["blocks"].extend(missing_blocks)
                    last_sec["end_block_idx"] = len(all_blocks)
                    last_sec["page_end"] = self._get_page_for_block_index(len(all_blocks) - 1, page_block_start_indices,
                                                                          start_page_offset)

        return sections

    def _infer_heading_level(self, block: Dict, avg_size: float) -> int:
        text = block.get("text", "").strip()
        size = block.get("size", 0)
        if size > avg_size * 2:
            level = 1
        elif size > avg_size * 1.5:
            level = 2
        else:
            level = 3
        num_parts = re.findall(r'\d+', text)
        if num_parts:
            level = max(level, len(num_parts))
        return level

    def _build_hierarchy(self, headings: List[Dict], idx: int) -> Dict:
        hierarchy = {}
        current_level = headings[idx]["level"]
        for i in range(idx, -1, -1):
            if headings[i]["level"] < current_level:
                key = f"level_{headings[i]['level']}"
                hierarchy[key] = headings[i]["text"]
                current_level = headings[i]["level"]
                if current_level == 1:
                    break
        return hierarchy

    def _get_page_for_block_index(self, block_idx: int, page_offsets: List[int], start_page_offset: int) -> int:
        for i, offset in enumerate(page_offsets):
            if offset > block_idx:
                return start_page_offset + i
        return start_page_offset + len(page_offsets) - 1

    # ------------------ Обработка секции с выбором стратегии ------------------
    def _process_section(self, section: Dict, base_metadata: Dict) -> List[Dict[str, Any]]:
        blocks = section["blocks"]
        if not blocks:
            return []

        section_type = self._classify_section(blocks)
        title = section.get("title", "")
        print(f"📄 Секция '{title[:30]}...' тип: {section_type}")

        if section_type == "table":
            return self._chunk_table_section(section, base_metadata)
        elif section_type == "list":
            return self._chunk_list_section(section, base_metadata)
        elif section_type == "mixed":
            return self._chunk_mixed_section(section, base_metadata)
        else:
            return self._chunk_text_section(section, base_metadata)

    def _classify_section(self, blocks: List[Dict]) -> str:
        list_pattern = re.compile(r'^\s*[•\-*]\s*|^\s*\d+\.\s*')
        table_pattern = re.compile(r'\||\t|\s{3,}')
        list_count = 0
        table_count = 0
        total = len(blocks)

        for block in blocks:
            text = block.get("text", "")
            if list_pattern.match(text):
                list_count += 1
            if table_pattern.search(text):
                table_count += 1

        if total > 0 and table_count / total > 0.5:
            return "table"
        if total > 0 and list_count / total > 0.4:
            return "list"
        if (table_count / total > 0.2 and list_count / total > 0.2):
            return "mixed"
        return "text"

    # ------------------ Стратегии чанкинга (без перекрытия) ------------------
    def _chunk_text_section(self, section: Dict, base_metadata: Dict) -> List[Dict]:
        blocks = section["blocks"]
        if not blocks:
            return []

        sub_headings = []
        num_pattern = re.compile(r'^\d+(\.\d+)*\.\s*')
        for i, block in enumerate(blocks):
            text = block.get("text", "").strip()
            if num_pattern.match(text) and len(text) > 10:
                sub_headings.append(i)

        if sub_headings:
            sub_sections = []
            for idx, pos in enumerate(sub_headings):
                start = pos
                end = sub_headings[idx+1] if idx+1 < len(sub_headings) else len(blocks)
                sub_blocks = blocks[start:end]
                chunk = self._create_chunk_from_blocks(sub_blocks, section, base_metadata)
                if chunk:
                    chunk["metadata"]["subheading"] = blocks[pos].get("text", "")
                    sub_sections.append(chunk)
            return self._merge_small_chunks(sub_sections)
        else:
            return self._split_blocks_by_size(blocks, section, base_metadata)

    def _split_blocks_by_size(self, blocks: List[Dict], section: Dict, base_metadata: Dict) -> List[Dict]:
        # Без перекрытия
        chunks = []
        temp_blocks = []
        temp_len = 0
        for block in blocks:
            block_len = len(block.get("text", "")) + 1
            if temp_len + block_len > self.chunk_size and temp_blocks:
                chunk = self._create_chunk_from_blocks(temp_blocks, section, base_metadata)
                if chunk:
                    chunks.append(chunk)
                temp_blocks = []
                temp_len = 0
            temp_blocks.append(block)
            temp_len += block_len
        if temp_blocks:
            chunk = self._create_chunk_from_blocks(temp_blocks, section, base_metadata)
            if chunk:
                chunks.append(chunk)
        return self._merge_small_chunks(chunks)

    def _chunk_list_section(self, section: Dict, base_metadata: Dict) -> List[Dict]:
        blocks = section["blocks"]
        if not blocks:
            return []

        list_pattern = re.compile(r'^\s*[•\-*]\s*|^\s*\d+\.\s*')
        chunks = []
        current_blocks = []
        current_text_len = 0

        for block in blocks:
            text = block.get("text", "").strip()
            block_len = len(text)
            if list_pattern.match(text) or (not current_blocks):
                if current_blocks and current_text_len > self.min_chunk_size:
                    chunk = self._create_chunk_from_blocks(current_blocks, section, base_metadata)
                    if chunk:
                        chunks.append(chunk)
                    current_blocks = []
                    current_text_len = 0
                current_blocks.append(block)
                current_text_len += block_len
            else:
                current_blocks.append(block)
                current_text_len += block_len

        if current_blocks:
            chunk = self._create_chunk_from_blocks(current_blocks, section, base_metadata)
            if chunk:
                chunks.append(chunk)

        if not chunks and blocks:
            chunk = self._create_chunk_from_blocks(blocks, section, base_metadata)
            if chunk:
                chunks.append(chunk)

        return self._merge_small_chunks(chunks)

    def _chunk_table_section(self, section: Dict, base_metadata: Dict) -> List[Dict]:
        blocks = section["blocks"]
        if not blocks:
            return []

        total_text = " ".join(b.get("text", "") for b in blocks)
        if len(total_text) > self.chunk_size * 1.5:
            return self._split_table_by_rows(blocks, section, base_metadata)
        else:
            chunk = self._create_chunk_from_blocks(blocks, section, base_metadata)
            if chunk:
                chunk["metadata"]["type"] = "table"
                return [chunk]
        return []

    def _split_table_by_rows(self, blocks: List[Dict], section: Dict, base_metadata: Dict) -> List[Dict]:
        chunks = []
        current_blocks = []
        current_len = 0
        for block in blocks:
            text = block.get("text", "")
            block_len = len(text)
            if current_len + block_len > self.chunk_size and current_blocks:
                chunk = self._create_chunk_from_blocks(current_blocks, section, base_metadata)
                if chunk:
                    chunk["metadata"]["type"] = "table_part"
                    chunks.append(chunk)
                current_blocks = []
                current_len = 0
            current_blocks.append(block)
            current_len += block_len
        if current_blocks:
            chunk = self._create_chunk_from_blocks(current_blocks, section, base_metadata)
            if chunk:
                chunk["metadata"]["type"] = "table_part"
                chunks.append(chunk)
        return self._merge_small_chunks(chunks)

    def _chunk_mixed_section(self, section: Dict, base_metadata: Dict) -> List[Dict]:
        groups = []
        current_group = []
        current_type = None
        for block in section["blocks"]:
            block_type = self._classify_block(block)
            if current_type is None:
                current_type = block_type
            if block_type != current_type:
                if current_group:
                    groups.append({"type": current_type, "blocks": current_group})
                current_group = []
                current_type = block_type
            current_group.append(block)
        if current_group:
            groups.append({"type": current_type, "blocks": current_group})

        all_chunks = []
        for group in groups:
            sub_section = section.copy()
            sub_section["blocks"] = group["blocks"]
            if group["type"] == "table":
                all_chunks.extend(self._chunk_table_section(sub_section, base_metadata))
            elif group["type"] == "list":
                all_chunks.extend(self._chunk_list_section(sub_section, base_metadata))
            else:
                all_chunks.extend(self._chunk_text_section(sub_section, base_metadata))
        return self._merge_small_chunks(all_chunks)

    def _classify_block(self, block: Dict) -> str:
        text = block.get("text", "")
        if "|" in text or "\t" in text or re.search(r'\s{3,}', text):
            return "table"
        if re.match(r'^\s*[•\-*]\s*|^\s*\d+\.\s*', text):
            return "list"
        return "text"

    # ------------------ Вспомогательные методы ------------------
    def _create_chunk_from_blocks(self, blocks: List[Dict], section: Dict, base_metadata: Dict) -> Optional[Dict]:
        if not blocks:
            return None
        text = " ".join(b.get("text", "") for b in blocks)
        if not text.strip():
            return None
        if len(text) < 20 and not re.search(r'[а-яa-z]', text, re.I):
            return None

        page_start = blocks[0].get("page_num", section.get("page_start", 1))
        page_end = blocks[-1].get("page_num", section.get("page_end", page_start))

        bboxes = []
        for b in blocks:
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
            "section_title": section.get("title", ""),
            "hierarchy": section.get("hierarchy", {}),
            "page_start": page_start,
            "page_end": page_end,
            "bboxes": bboxes,
        })
        return {
            "text": text.strip(),
            "metadata": meta
        }

    def _post_process(self, chunks: List[Dict]) -> List[Dict]:
        # Функция нормализации текста для сравнения
        def normalize(text: str) -> str:
            text = text.lower().strip()
            text = re.sub(r'\s+', ' ', text)
            text = re.sub(r'[^\w\s]', '', text)
            return text

        # 1. Удаление точных дублей по нормализованному тексту
        seen_norm = {}
        unique_chunks = []
        for chunk in chunks:
            text = chunk["text"].strip()
            norm = normalize(text)
            if norm not in seen_norm:
                seen_norm[norm] = text
                unique_chunks.append(chunk)
            else:
                print(f"⚠️ Удалён дубль (нормализованный): {text[:50]}... совпадает с {seen_norm[norm][:50]}...")

        # 2. Удаление чанков, которые являются подстроками других
        unique_chunks.sort(key=lambda x: len(x["text"]), reverse=True)
        filtered_chunks = []
        for i, chunk in enumerate(unique_chunks):
            text = chunk["text"]
            norm = normalize(text)
            is_substring = False
            for j, other in enumerate(unique_chunks):
                if i == j:
                    continue
                other_norm = normalize(other["text"])
                if norm in other_norm and len(norm) < len(other_norm):
                    is_substring = True
                    print(f"⚠️ Удалён чанк-подстрока: {text[:50]}... (входит в {other['text'][:50]}...)")
                    break
            if not is_substring:
                filtered_chunks.append(chunk)
        unique_chunks = filtered_chunks

        # 3. Удаление похожих чанков (Jaccard > 0.8)
        final_chunks = []
        for i, chunk in enumerate(unique_chunks):
            text_i = chunk["text"]
            norm_i = normalize(text_i)
            words_i = set(norm_i.split())
            is_duplicate = False
            for existing in final_chunks:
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
                    print(f"⚠️ Удалён похожий чанк (Jaccard={jaccard:.2f}): {text_i[:50]}... (похож на {existing['text'][:50]}...)")
                    is_duplicate = True
                    break
            if not is_duplicate:
                final_chunks.append(chunk)

        # 4. Принудительное объединение маленьких чанков
        merged = self._force_merge_small_chunks(final_chunks)

        # 5. Добавление индексов и связей
        for i, chunk in enumerate(merged):
            chunk["metadata"]["chunk_index"] = i
            if i > 0:
                chunk["metadata"]["prev_chunk_id"] = i-1
            if i < len(merged)-1:
                chunk["metadata"]["next_chunk_id"] = i+1
        return merged

    def _merge_small_chunks(self, chunks: List[Dict]) -> List[Dict]:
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
                if combined_len <= self.chunk_size * 1.2:
                    merged_text = chunk["text"] + " " + next_chunk["text"]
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
                    merged_text = chunk["text"] + " " + next_chunk["text"]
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
        # Проверяем последний чанк
        if merged and len(merged) >= 2:
            last = merged[-1]
            if len(last["text"]) < self.min_chunk_size:
                prev = merged[-2]
                if len(prev["text"]) + len(last["text"]) <= self.chunk_size * 1.5:
                    merged_text = prev["text"] + " " + last["text"]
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