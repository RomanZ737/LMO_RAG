// static/js/search.js

document.addEventListener('DOMContentLoaded', function() {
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
                                <button class="btn btn-sm btn-primary select-all-docs" data-ws="${result.workspaceId}">Выбрать все</button>
                                <button class="btn btn-sm btn-outline-secondary deselect-all-docs" data-ws="${result.workspaceId}">Снять все</button>
                            </div>`;
                    result.documents.forEach(doc => {
                        const checked = selectedDocs.has(doc.id) ? 'checked' : '';
                        html += `
                            <div class="form-check">
                                <input class="form-check-input doc-checkbox" type="checkbox" value="${doc.id}" id="doc-${doc.id}" data-ws="${result.workspaceId}" ${checked}>
                                <label class="form-check-label" for="doc-${doc.id}">${doc.title}</label>
                            </div>
                        `;
                    });
                }
                html += `</div></details></div>`;
            });
            documentsContainer.innerHTML = html;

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
                btn.addEventListener('click', function() {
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
                btn.addEventListener('click', function() {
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

            if (selectedDocs.size === 0) {
                document.querySelectorAll('.doc-checkbox').forEach(cb => {
                    cb.checked = true;
                    selectedDocs.add(parseInt(cb.value));
                });
                updateHiddenDocs();
            }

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
        if (workspacesSelect.selectedOptions.length === 0) {
            alert('Пожалуйста, выберите хотя бы одно пространство документов.');
            e.preventDefault();
            return;
        }
        // Удаляем старые результаты
        const oldResults = document.getElementById('search-results');
        if (oldResults) oldResults.remove();
        searchButton.disabled = true;
        searchButton.innerHTML = 'Поиск...';
        loadingIndicator.style.display = 'block';
    });

    // ---------- Копирование результатов ----------
    if (copyResultsBtn) {
        copyResultsBtn.addEventListener('click', function() {
            const rawResults = document.getElementById('raw-results');
            if (rawResults) {
                const text = rawResults.innerText;
                navigator.clipboard.writeText(text).then(() => {
                    alert('Результаты скопированы в буфер обмена');
                }).catch(err => {
                    alert('Ошибка копирования: ' + err);
                });
            }
        });
    }

    // ---------- Поделиться (заглушка) ----------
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
                if (container) {
                    const htmlContent = data.aggregated_answer_html || data.aggregated_answer || 'Ответ не получен.';
                    container.innerHTML = `
                        <div class="mt-3">
                            <h5>Агрегированный ответ</h5>
                            <div class="card">
                                <div class="card-body">
                                    ${htmlContent}
                                </div>
                            </div>
                        </div>
                    `;
                }
                button.style.display = 'none';
            })
            .catch(error => {
                console.error('Ошибка агрегации:', error);
                alert('Ошибка агрегации: ' + error.message);
                button.disabled = false;
                button.innerHTML = 'Агрегировать результаты';
            });
        });
    }

    // ---------- Автоматическая агрегация после загрузки страницы ----------
    if (typeof aggregateData !== 'undefined' && aggregateData && historyId) {
        // Показываем индикатор загрузки для агрегации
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
            // Скрываем индикатор
            if (loadingIndicator) {
                loadingIndicator.style.display = 'none';
            }
            // Вставляем агрегированный ответ
            const container = document.getElementById('aggregated-container');
            if (container) {
                const htmlContent = data.aggregated_answer_html || data.aggregated_answer || 'Ответ не получен.';
                container.innerHTML = `
                    <div class="mt-3">
                        <h5>Агрегированный ответ</h5>
                        <div class="card">
                            <div class="card-body">
                                ${htmlContent}
                            </div>
                        </div>
                    </div>
                `;
            }
            // Обновить историю можно будет через отдельный эндпоинт (опционально)
        })
        .catch(error => {
            console.error('Ошибка агрегации:', error);
            if (loadingIndicator) {
                loadingIndicator.innerHTML = '<p class="text-danger">Ошибка агрегации. Попробуйте позже.</p>';
            }
        });
    }

    // ---------- Инициализация ----------
    if (workspacesSelect.selectedOptions.length > 0) {
        loadDocuments();
    }
});