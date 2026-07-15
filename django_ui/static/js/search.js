// static/js/search.js

document.addEventListener('DOMContentLoaded', function() {
    // ---------- Вспомогательная функция для получения CSRF-токена ----------
    function getCookie(name) {
        let cookieValue = null;
        if (document.cookie && document.cookie !== '') {
            const cookies = document.cookie.split(';');
            for (let i = 0; i < cookies.length; i++) {
                const cookie = cookies[i].trim();
                if (cookie.substring(0, name.length + 1) === (name + '=')) {
                    cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                    break;
                }
            }
        }
        return cookieValue;
    }

    // ---------- Функция очистки текста для поиска в PDF.js ----------
    function cleanSearchText(text) {
        if (!text) return '';
        // Удаляем управляющие символы
        let cleaned = text.replace(/[\u0000-\u001F\u007F-\u009F]/g, '');
        // Удаляем все символы, кроме букв, цифр и пробелов
        // (оставляем только русские и английские буквы, цифры, пробелы)
        cleaned = cleaned.replace(/[^a-zA-Zа-яА-ЯёЁ0-9\s]/g, ' ');
        // Убираем множественные пробелы
        cleaned = cleaned.replace(/\s+/g, ' ');
        // Убираем пробелы в начале и конце
        cleaned = cleaned.trim();
        return cleaned;
    }

    // ---------- Функция формирования правильной ссылки на PDF ----------
    function buildPdfLink(revisionId, page, searchText) {
        const viewerUrl = new URL('/static/pdfjs/web/viewer.html', window.location.origin);
        viewerUrl.searchParams.set('file', `/pdf-proxy/${revisionId}/`);

        if (page) {
            const pageNum = parseInt(page);
            if (pageNum > 0 && !isNaN(pageNum)) {
                viewerUrl.searchParams.set('page', pageNum);
            }
        }

        const cleanedSearch = cleanSearchText(searchText);
        if (cleanedSearch) {
            // Ограничиваем длину для безопасности (максимум 2000 символов)
            let searchForUrl = cleanedSearch;
            if (searchForUrl.length > 2000) {
                let truncated = searchForUrl.substring(0, 2000);
                const lastSpace = truncated.lastIndexOf(' ');
                if (lastSpace > 1000) {
                    truncated = truncated.substring(0, lastSpace);
                }
                searchForUrl = truncated + '…';
            }
            viewerUrl.searchParams.set('search', searchForUrl);
        }

        return viewerUrl.toString();
    }

    // ---------- Вспомогательная функция для парсинга любого формата ссылки ----------
    function buildPdfLinkFromHref(href, results, defaultQuery) {
        let url;
        try {
            url = new URL(href, window.location.origin);
        } catch (e) {
            return null;
        }

        // Извлекаем revision_id из параметра file (с декодированием)
        let revisionId = null;
        const fileParam = url.searchParams.get('file');
        if (fileParam) {
            try {
                // Декодируем параметр file (он может быть закодирован, например %2Fpdf-proxy%2F93%2F)
                const decodedFile = decodeURIComponent(fileParam);
                const match = decodedFile.match(/\/pdf-proxy\/(\d+)/);
                if (match) revisionId = match[1];
            } catch (e) {
                // Если не удаётся декодировать, пробуем найти напрямую
                const match = fileParam.match(/\/pdf-proxy\/(\d+)/);
                if (match) revisionId = match[1];
            }
        }
        // Если не нашли через file, ищем в пути
        if (!revisionId) {
            const pathMatch = url.pathname.match(/\/pdf(?:-proxy)?\/(\d+)/);
            if (pathMatch) revisionId = pathMatch[1];
        }
        if (!revisionId) return null;

        // Извлекаем page (из параметров или из фрагмента #page=...)
        let page = url.searchParams.get('page');
        if (!page && url.hash) {
            const hashMatch = url.hash.match(/page=(\d+)/);
            if (hashMatch) page = hashMatch[1];
        }
        if (page) {
            const pageNum = parseInt(page);
            if (isNaN(pageNum) || pageNum <= 0) page = null;
        }

        // Извлекаем search (уже декодирован браузером)
        let searchText = url.searchParams.get('search') || null;

        // Если search не найден, ищем в результатах
        if (!searchText) {
            const result = results ? results.find(r => r.metadata?.revision_id == revisionId) : null;
            searchText = result ? result.text : defaultQuery || '';
        }

        return buildPdfLink(revisionId, page, searchText);
    }

    // ---------- Функция исправления всех PDF-ссылок в HTML ----------
    function fixPdfLinks(html, results, defaultQuery) {
        const container = document.createElement('div');
        container.innerHTML = html;

        // 1. Обрабатываем ссылки в тегах <a>
        // Ищем все ссылки, которые содержат /pdf/ или /pdf-proxy/ или file=...
        const links = container.querySelectorAll('a[href*="/pdf/"], a[href*="file="]');
        links.forEach(a => {
            const href = a.getAttribute('href');
            // Пропускаем ссылки на сам viewer.html, чтобы не создавать бесконечную рекурсию
            if (href.includes('viewer.html')) return;
            const newHref = buildPdfLinkFromHref(href, results, defaultQuery);
            if (newHref) {
                a.setAttribute('href', newHref);
                a.setAttribute('target', '_blank');
            }
        });

        // 2. Обрабатываем текстовые URL (не обёрнутые в теги)
        const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, null, false);
        const textNodes = [];
        let node;
        while (node = walker.nextNode()) {
            textNodes.push(node);
        }

        textNodes.forEach(textNode => {
            const text = textNode.textContent;
            if (text.match(/\/pdf(?:-proxy)?\/\d+/)) {
                const newText = text.replace(/(\/pdf(?:-proxy)?\/\d+(?:\/[^?\s]*|\?[^\s]*)?)/g, function(match) {
                    const newHref = buildPdfLinkFromHref(match, results, defaultQuery);
                    if (newHref) {
                        return `<a href="${newHref}" target="_blank">${match}</a>`;
                    }
                    return match;
                });
                if (newText !== text) {
                    const span = document.createElement('span');
                    span.innerHTML = newText;
                    textNode.parentNode.replaceChild(span, textNode);
                    // Разворачиваем span обратно в текстовые узлы и элементы
                    const parent = span.parentNode;
                    while (span.firstChild) {
                        parent.insertBefore(span.firstChild, span);
                    }
                    parent.removeChild(span);
                }
            }
        });

        return container.innerHTML;
    }

    // ---------- Функция сохранения агрегированного ответа в историю ----------
    function saveAggregatedResponse(historyId, htmlContent) {
        if (!historyId) return;
        const csrftoken = getCookie('csrftoken');
        fetch(`/history/save_aggregated/${historyId}/`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrftoken
            },
            body: JSON.stringify({ aggregated_response: htmlContent })
        }).catch(err => console.warn('Ошибка сохранения агрегированного ответа:', err));
    }

    // ---------- Элементы DOM ----------
    const workspacesSelect = document.getElementById('workspaces-select');
    const documentsContainer = document.getElementById('documents-container');
    const documentsHidden = document.getElementById('documents-hidden');
    const selectAllWorkspacesBtn = document.getElementById('select-all-workspaces');
    const deselectAllWorkspacesBtn = document.getElementById('deselect-all-workspaces');
    const searchForm = document.getElementById('search-form');
    const searchButton = document.getElementById('search-button');
    const loadingIndicator = document.getElementById('loading-indicator');
    const copyResultsBtn = document.getElementById('copy-results-btn');
    const shareResultsBtn = document.getElementById('share-results-btn');
    const aggregateBtn = document.getElementById('aggregate-results-btn');

    let selectedDocs = new Set();

    // ---------- Функции для работы с документами ----------
    function updateHiddenDocs() {
        documentsHidden.value = Array.from(selectedDocs).join(',');
    }

    function areAllChecked(container) {
        const checkboxes = container.querySelectorAll('.doc-checkbox');
        return checkboxes.length > 0 && Array.from(checkboxes).every(cb => cb.checked);
    }

    function updateGroupButtons(container) {
        const allChecked = areAllChecked(container);
        const selectAllBtn = container.querySelector('.select-all-docs');
        const deselectAllBtn = container.querySelector('.deselect-all-docs');
        if (selectAllBtn && deselectAllBtn) {
            if (allChecked) {
                selectAllBtn.className = 'btn btn-sm btn-primary select-all-docs';
                deselectAllBtn.className = 'btn btn-sm btn-outline-secondary deselect-all-docs';
            } else {
                const anyChecked = container.querySelectorAll('.doc-checkbox:checked').length > 0;
                if (anyChecked) {
                    selectAllBtn.className = 'btn btn-sm btn-outline-secondary select-all-docs';
                    deselectAllBtn.className = 'btn btn-sm btn-outline-secondary deselect-all-docs';
                } else {
                    selectAllBtn.className = 'btn btn-sm btn-outline-secondary select-all-docs';
                    deselectAllBtn.className = 'btn btn-sm btn-primary deselect-all-docs';
                }
            }
        }
    }

    function updateAllGroups() {
        document.querySelectorAll('.card').forEach(card => {
            updateGroupButtons(card);
        });
    }

    // ---------- Загрузка документов по пространствам ----------
    function loadDocuments() {
        const selectedWorkspaces = Array.from(workspacesSelect.selectedOptions).map(opt => opt.value);
        if (selectedWorkspaces.length === 0) {
            documentsContainer.innerHTML = '<p class="text-muted">Выберите пространства, чтобы увидеть их документы.</p>';
            return;
        }

        const promises = selectedWorkspaces.map(wsId =>
            fetch(`/api/documents/?workspace_id=${wsId}`)
                .then(res => res.json())
                .then(data => ({ workspaceId: wsId, documents: data }))
        );

        Promise.all(promises).then(results => {
            let selectAll = false;
            if (selectedDocs.size === 0) {
                selectAll = true;
            } else {
                let hasSelected = false;
                results.forEach(result => {
                    result.documents.forEach(doc => {
                        if (selectedDocs.has(doc.id)) {
                            hasSelected = true;
                        }
                    });
                });
                if (!hasSelected) {
                    selectAll = true;
                }
            }

            let html = '';
            results.forEach(result => {
                const workspaceName = workspacesSelect.querySelector(`option[value="${result.workspaceId}"]`).text;
                html += `<div class="card mb-2" data-ws="${result.workspaceId}">`;
                html += `<details>`;
                html += `<summary class="card-header d-flex justify-content-between align-items-center" style="cursor: pointer;">`;
                html += `<span><strong>${workspaceName}</strong> (${result.documents.length} документов)</span>`;
                html += `<span class="badge bg-secondary toggle-badge">развернуть</span>`;
                html += `</summary>`;
                html += `<div class="card-body">`;
                if (result.documents.length === 0) {
                    html += '<p class="text-muted">Нет документов</p>';
                } else {
                    html += `<div class="mb-2">
                                <button type="button" class="btn btn-sm btn-primary select-all-docs" data-ws="${result.workspaceId}">Выбрать все</button>
                                <button type="button" class="btn btn-sm btn-outline-secondary deselect-all-docs" data-ws="${result.workspaceId}">Снять все</button>
                            </div>`;
                    result.documents.forEach(doc => {
                        const checked = selectAll ? 'checked' : (selectedDocs.has(doc.id) ? 'checked' : '');
                        if (selectAll) {
                            selectedDocs.add(doc.id);
                        }
                        const revLabel = doc.latest_revision?.label || 'Нет ревизий';
                        const revDate = doc.latest_revision?.effective_date ? ` (${new Date(doc.latest_revision.effective_date).toLocaleDateString('ru-RU')})` : '';
                        html += `
                            <div class="form-check">
                                <input class="form-check-input doc-checkbox" type="checkbox" value="${doc.id}" id="doc-${doc.id}" data-ws="${result.workspaceId}" ${checked}>
                                <label class="form-check-label" for="doc-${doc.id}">
                                    ${doc.title}
                                    <span class="badge bg-secondary ms-2">${revLabel}${revDate}</span>
                                </label>
                            </div>
                        `;
                    });
                }
                html += `</div></details></div>`;
            });
            documentsContainer.innerHTML = html;

            updateHiddenDocs();

            document.querySelectorAll('details').forEach(details => {
                details.addEventListener('toggle', function() {
                    const badge = this.querySelector('.toggle-badge');
                    if (badge) {
                        badge.textContent = this.open ? 'свернуть' : 'развернуть';
                    }
                });
            });

            document.querySelectorAll('.doc-checkbox').forEach(cb => {
                cb.addEventListener('change', function() {
                    const container = this.closest('.card');
                    if (this.checked) {
                        selectedDocs.add(parseInt(this.value));
                    } else {
                        selectedDocs.delete(parseInt(this.value));
                    }
                    updateHiddenDocs();
                    updateGroupButtons(container);
                });
            });

            document.querySelectorAll('.select-all-docs').forEach(btn => {
                btn.addEventListener('click', function(event) {
                    event.preventDefault();
                    event.stopPropagation();
                    const container = this.closest('.card');
                    const checkboxes = container.querySelectorAll('.doc-checkbox');
                    checkboxes.forEach(cb => {
                        cb.checked = true;
                        selectedDocs.add(parseInt(cb.value));
                    });
                    updateHiddenDocs();
                    updateGroupButtons(container);
                });
            });
            document.querySelectorAll('.deselect-all-docs').forEach(btn => {
                btn.addEventListener('click', function(event) {
                    event.preventDefault();
                    event.stopPropagation();
                    const container = this.closest('.card');
                    const checkboxes = container.querySelectorAll('.doc-checkbox');
                    checkboxes.forEach(cb => {
                        cb.checked = false;
                        selectedDocs.delete(parseInt(cb.value));
                    });
                    updateHiddenDocs();
                    updateGroupButtons(container);
                });
            });

            updateAllGroups();
        }).catch(error => {
            console.error('Ошибка загрузки документов:', error);
            documentsContainer.innerHTML = '<p class="text-danger">Ошибка загрузки документов. Попробуйте позже.</p>';
        });
    }

    // ---------- Переключение пространств ----------
    function toggleOption(option) {
        option.selected = !option.selected;
        workspacesSelect.dispatchEvent(new Event('change'));
    }

    workspacesSelect.addEventListener('mousedown', function(e) {
        if (e.target.tagName === 'OPTION') {
            toggleOption(e.target);
            e.preventDefault();
        }
    });

    workspacesSelect.addEventListener('change', function() {
        loadDocuments();
        updateSearchButton();
    });

    // ---------- Кнопки для пространств ----------
    selectAllWorkspacesBtn.addEventListener('click', function() {
        Array.from(workspacesSelect.options).forEach(opt => opt.selected = true);
        loadDocuments();
        updateSearchButton();
    });
    deselectAllWorkspacesBtn.addEventListener('click', function() {
        Array.from(workspacesSelect.options).forEach(opt => opt.selected = false);
        loadDocuments();
        updateSearchButton();
    });

    // ---------- Валидация и отправка формы ----------
    function updateSearchButton() {
        const hasSelected = workspacesSelect.selectedOptions.length > 0;
        searchButton.disabled = !hasSelected;
    }

    updateSearchButton();

    searchForm.addEventListener('submit', function(e) {
        if (e.target && e.target.closest && e.target.closest('.select-all-docs, .deselect-all-docs')) {
            e.preventDefault();
            return false;
        }

        if (workspacesSelect.selectedOptions.length === 0) {
            alert('Пожалуйста, выберите хотя бы одно пространство документов.');
            e.preventDefault();
            return;
        }
        const oldResults = document.getElementById('search-results');
        if (oldResults) oldResults.remove();
        searchButton.disabled = true;
        searchButton.innerHTML = 'Поиск...';
        loadingIndicator.style.display = 'block';
    });

    // ---------- Копирование и поделиться для сырых результатов ----------
    if (copyResultsBtn) {
        copyResultsBtn.addEventListener('click', function() {
            const rawContainer = document.getElementById('raw-results-container');
            if (rawContainer) {
                const text = rawContainer.innerText;
                navigator.clipboard.writeText(text).then(() => {
                    alert('Сырые результаты скопированы в буфер обмена');
                }).catch(err => {
                    alert('Ошибка копирования: ' + err);
                });
            } else {
                alert('Не найден контейнер с сырыми результатами.');
            }
        });
    }

    if (shareResultsBtn) {
        shareResultsBtn.addEventListener('click', function() {
            alert('Функция "Поделиться" будет реализована позже.');
        });
    }

    // ---------- Ручная агрегация ----------
    if (aggregateBtn) {
        aggregateBtn.addEventListener('click', function() {
            const button = this;
            button.disabled = true;
            button.innerHTML = 'Агрегация...';

            const resultsData = document.getElementById('results-data');
            let results = [];
            let query = '';
            let searchType = '';
            let workspaceDescriptions = [];

            if (resultsData) {
                try {
                    const parsed = JSON.parse(resultsData.textContent);
                    if (Array.isArray(parsed)) {
                        results = parsed;
                    } else if (parsed.results) {
                        results = parsed.results;
                        query = parsed.query || '';
                        searchType = parsed.search_type || 'hybrid';
                        workspaceDescriptions = parsed.workspace_descriptions || [];
                    } else {
                        results = [];
                    }
                } catch (e) {
                    console.error('Ошибка парсинга results-data:', e);
                    results = [];
                }
            }

            if (!results.length) {
                alert('Нет результатов для агрегации.');
                button.disabled = false;
                button.innerHTML = 'Агрегировать результаты';
                return;
            }

            fetch(`${FASTAPI_URL}/aggregate/`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    query: query,
                    results: results,
                    workspace_descriptions: workspaceDescriptions,
                    search_type: searchType,
                })
            })
            .then(response => {
                if (!response.ok) {
                    throw new Error(`HTTP error! status: ${response.status}`);
                }
                return response.json();
            })
            .then(data => {
                button.disabled = false;
                button.innerHTML = 'Агрегировать результаты';
                const container = document.getElementById('aggregated-container');
                let htmlContent = data.aggregated_answer_html || data.aggregated_answer || 'Ответ не получен.';

                htmlContent = fixPdfLinks(htmlContent, results, query);

                container.innerHTML = `
                    <div class="mt-3">
                        <div class="d-flex justify-content-between align-items-center mb-2">
                            <h5>Агрегированный ответ</h5>
                            <div>
                                <button class="btn btn-sm btn-outline-secondary copy-aggregated-btn">Копировать</button>
                                <button class="btn btn-sm btn-outline-secondary share-aggregated-btn">Поделиться</button>
                            </div>
                        </div>
                        <div class="card border-success">
                            <div class="card-body bg-light">
                                ${htmlContent}
                            </div>
                        </div>
                    </div>
                `;
                button.style.display = 'none';
                attachAggregatedButtons();

                if (historyId) {
                    saveAggregatedResponse(historyId, htmlContent);
                }
            })
            .catch(error => {
                console.error('Ошибка агрегации:', error);
                alert('Ошибка агрегации: ' + error.message);
                button.disabled = false;
                button.innerHTML = 'Агрегировать результаты';
            });
        });
    }

    // ---------- Автоматическая агрегация после загрузки ----------
    if (aggregateData && historyId) {
        if (loadingIndicator) {
            loadingIndicator.style.display = 'block';
            loadingIndicator.innerHTML = '<p>Выполняется агрегация результатов...</p>';
        }

        fetch(`${FASTAPI_URL}/aggregate/`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(aggregateData)
        })
        .then(response => {
            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }
            return response.json();
        })
        .then(data => {
            if (loadingIndicator) {
                loadingIndicator.style.display = 'none';
            }
            const container = document.getElementById('aggregated-container');
            let htmlContent = data.aggregated_answer_html || data.aggregated_answer || 'Ответ не получен.';

            const resultsArray = aggregateData.results || [];
            htmlContent = fixPdfLinks(htmlContent, resultsArray, aggregateData.query || '');

            container.innerHTML = `
                <div class="mt-3">
                    <div class="d-flex justify-content-between align-items-center mb-2">
                        <h5>Агрегированный ответ</h5>
                        <div>
                            <button class="btn btn-sm btn-outline-secondary copy-aggregated-btn">Копировать</button>
                            <button class="btn btn-sm btn-outline-secondary share-aggregated-btn">Поделиться</button>
                        </div>
                    </div>
                    <div class="card border-success">
                        <div class="card-body bg-light">
                            ${htmlContent}
                        </div>
                    </div>
                </div>
            `;
            attachAggregatedButtons();

            if (historyId) {
                saveAggregatedResponse(historyId, htmlContent);
            }
        })
        .catch(error => {
            console.error('Ошибка агрегации:', error);
            if (loadingIndicator) {
                loadingIndicator.innerHTML = '<p class="text-danger">Ошибка агрегации. Попробуйте позже.</p>';
            }
        });
    }

    // ---------- Обработчики для кнопок агрегированного ответа ----------
    function attachAggregatedButtons() {
        const copyAggBtn = document.querySelector('.copy-aggregated-btn');
        if (copyAggBtn) {
            copyAggBtn.addEventListener('click', function() {
                const cardBody = document.querySelector('#aggregated-container .card-body');
                if (cardBody) {
                    const text = cardBody.innerText;
                    navigator.clipboard.writeText(text).then(() => {
                        alert('Агрегированный ответ скопирован в буфер обмена');
                    }).catch(err => {
                        alert('Ошибка копирования: ' + err);
                    });
                } else {
                    alert('Не найден текст для копирования.');
                }
            });
        }
        const shareAggBtn = document.querySelector('.share-aggregated-btn');
        if (shareAggBtn) {
            shareAggBtn.addEventListener('click', function() {
                alert('Функция "Поделиться" будет реализована позже.');
            });
        }
    }

    // ---------- Инициализация ----------
    if (workspacesSelect.selectedOptions.length > 0) {
        loadDocuments();
    }
});