// static/js/doc_space_update.js

// Функция для получения CSRF-токена из cookies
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

// Показать оверлей с сообщением
function showLoadingOverlay(message = 'Выполняется удаление...') {
    const overlay = document.getElementById('loading-overlay');
    const msgEl = document.getElementById('loading-message');
    if (overlay) {
        msgEl.textContent = message;
        overlay.style.display = 'flex';
    }
}

// Скрыть оверлей
function hideLoadingOverlay() {
    const overlay = document.getElementById('loading-overlay');
    if (overlay) {
        overlay.style.display = 'none';
    }
}

// ---------- Опрос статусов обработки ревизий ----------
function pollRevisionStatuses(workspaceId) {
    console.log('🔄 pollRevisionStatuses вызвана с workspaceId:', workspaceId);
    const statusElements = document.querySelectorAll('.status-badge');
    const revisionIds = Array.from(statusElements).map(el => parseInt(el.dataset.revisionId));
    if (revisionIds.length === 0) {
        console.log('ℹ️ Нет элементов статуса для опроса');
        return;
    }

    console.log(`🔄 Найдено ${revisionIds.length} ревизий для опроса`);

    let interval = setInterval(() => {
        fetch(`${FASTAPI_URL}/documents/revisions/status?workspace_id=${workspaceId}`)
            .then(response => {
                if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
                return response.json();
            })
            .then(statuses => {
                let allCompleted = true;

                revisionIds.forEach(id => {
                    const status = statuses[id];
                    if (!status) return;

                    // Обновляем индикатор статуса
                    const statusSpan = document.querySelector(`.status-badge[data-revision-id="${id}"]`);
                    if (statusSpan) {
                        if (status === 'PROCESSING') {
                            statusSpan.innerHTML = '<i class="bi bi-arrow-repeat text-primary" ' +
                                'style="display: inline-block; animation: spin 1s linear infinite;">' +
                                '</i><span class="badge bg-secondary m-2">обработка</span>';
                        } else if (status === 'COMPLETED') {
                            statusSpan.innerHTML = '<span class="badge bg-success">✓ Готов</span>';
                        } else if (status === 'FAILED') {
                            statusSpan.innerHTML = '<span class="badge bg-danger">✗ Ошибка</span>';
                        } else {
                            statusSpan.innerHTML = '<span class="badge bg-warning">В очереди</span>';
                        }
                    }

                    // Включаем/выключаем кнопки
                    const editBtn = document.querySelector(`.edit-revision-btn[data-revision-id="${id}"]`);
                    const delBtn = document.querySelector(`.delete-revision-btn[data-revision-id="${id}"]`);
                    const isReady = (status === 'COMPLETED' || status === 'FAILED');
                    if (editBtn) editBtn.disabled = !isReady;
                    if (delBtn) delBtn.disabled = !isReady;

                    if (status !== 'COMPLETED' && status !== 'FAILED') {
                        allCompleted = false;
                    }
                });

                if (allCompleted) {
                    clearInterval(interval);
                    console.log('✅ Все ревизии обработаны, опрос остановлен');
                }
            })
            .catch(error => {
                console.error('❌ Ошибка получения статусов:', error);
            });
    }, 2000);

    return interval;
}

document.addEventListener('DOMContentLoaded', function() {
    console.log('🔥 doc_space_update.js загружен и выполняется!');

    // ---------- DOM-элементы ----------
    const uploadForm = document.getElementById('upload-form');
    const uploadBtn = document.getElementById('upload-btn');
    const uploadStatus = document.getElementById('upload-status');
    const documentsList = document.getElementById('documents-list');

    // ---------- Загрузка документа ----------
    if (uploadForm) {
        uploadForm.addEventListener('submit', function(e) {
            e.preventDefault();

            if (uploadBtn.disabled) {
                console.warn('⛔ Кнопка уже заблокирована, повторный клик игнорируется');
                return;
            }

            const formData = new FormData(this);
            const workspaceId = this.dataset.workspaceId;
            if (!workspaceId) {
                uploadStatus.innerHTML = '<div class="alert alert-danger">Не удалось определить ID пространства</div>';
                return;
            }
            formData.append('workspace_id', workspaceId);

            const docTitle = formData.get('document_title');
            const docType = formData.get('document_type');
            const revLabel = formData.get('revision_label');
            const revNumber = formData.get('revision_number') || '';

            uploadBtn.disabled = true;
            uploadBtn.innerHTML = 'Загрузка...';
            uploadBtn.classList.remove('disabled');
            uploadStatus.innerHTML = '';

            console.log('📤 Отправка запроса на загрузку...');

            fetch(`${FASTAPI_URL}/documents/upload`, {
                method: 'POST',
                body: formData,
            })
            .then(response => {
                console.log('📥 Получен ответ, статус:', response.status);
                if (!response.ok) {
                    return response.text().then(text => {
                        console.error('❌ Ответ сервера (не OK):', text);
                        throw new Error(`HTTP ${response.status}: ${text}`);
                    });
                }
                return response.json().catch(err => {
                    console.error('❌ Ошибка парсинга JSON:', err);
                    return response.text().then(text => {
                        console.error('❌ Тело ответа:', text);
                        throw new Error('Невалидный JSON от сервера');
                    });
                });
            })
            .then(data => {
                console.log('✅ Документ загружен, revision_id:', data.revision_id);
                addDocumentToList(docTitle, docType, revLabel, revNumber, data.revision_id, workspaceId);
                uploadStatus.innerHTML = `<div class="alert alert-success">Документ загружен, ревизия ID: ${data.revision_id}</div>`;
                uploadForm.reset();
            })
            .catch(error => {
                console.error('❌ Ошибка загрузки:', error);
                uploadStatus.innerHTML = `<div class="alert alert-danger">Ошибка: ${error.message}</div>`;
            })
            .finally(() => {
                console.log('🔓 finally выполнен, разблокировка кнопки');
                uploadBtn.disabled = false;
                uploadBtn.classList.remove('disabled');
                uploadBtn.innerHTML = 'Загрузить';
            });
        });
    }

    // ---------- Функции добавления документов в список ----------
    function addDocumentToList(title, docType, revLabel, revNumber, revisionId, workspaceId) {
        console.log('📝 Добавление документа в список:', title, revisionId);
        const existingDoc = findDocumentByTitle(title);

        if (existingDoc) {
            console.log('📎 Документ с таким названием уже существует, добавляем ревизию');
            addRevisionToExistingDoc(existingDoc, revLabel, revNumber, revisionId);
            updateDocCounter(existingDoc);
        } else {
            console.log('📄 Создаём новый документ');
            const newDocHtml = createDocumentHtml(title, docType, revLabel, revNumber, revisionId);
            if (documentsList) {
                const ul = documentsList.querySelector('ul');
                if (ul) {
                    ul.insertAdjacentHTML('beforeend', newDocHtml);
                } else {
                    documentsList.innerHTML = `<ul class="list-group">${newDocHtml}</ul>`;
                }
            }
            // Запускаем опрос статусов для новой ревизии
            const statusElements = document.querySelectorAll('.status-badge');
            let hasPending = false;
            statusElements.forEach(el => {
                const status = el.dataset.status;
                if (status && status !== 'COMPLETED' && status !== 'FAILED') {
                    hasPending = true;
                }
            });
            if (hasPending && workspaceId) {
                console.log('🔄 Запускаем опрос статусов');
                pollRevisionStatuses(workspaceId);
            }
        }
    }

    function findDocumentByTitle(title) {
        const items = document.querySelectorAll('.doc-item');
        for (let item of items) {
            const titleSpan = item.querySelector('strong');
            if (titleSpan && titleSpan.textContent.trim().toLowerCase() === title.trim().toLowerCase()) {
                return item;
            }
        }
        return null;
    }

    function addRevisionToExistingDoc(docItem, revLabel, revNumber, revisionId) {
        let revList = docItem.querySelector('ul');
        if (!revList) {
            revList = document.createElement('ul');
            revList.className = 'list-unstyled mt-2 ps-4';
            docItem.appendChild(revList);
        }
        const revHtml = createRevisionHtml(revLabel, revNumber, revisionId);
        revList.insertAdjacentHTML('beforeend', revHtml);
    }

    function updateDocCounter(docItem) {
        const revList = docItem.querySelector('ul');
        const badge = docItem.querySelector('.badge.bg-secondary');
        if (badge) {
            const count = revList ? revList.children.length : 0;
            badge.textContent = `Ревизий: ${count}`;
        }
    }

    function createDocumentHtml(title, docType, revLabel, revNumber, revisionId) {
        const typeDisplay = getDocumentTypeDisplay(docType);
        return `
            <li class="list-group-item doc-item">
                <div class="d-flex justify-content-between align-items-center doc-header">
                    <div>
                        <button class="btn btn-sm btn-outline-secondary me-2 toggle-revisions-btn"
                                type="button"
                                data-bs-toggle="collapse"
                                data-bs-target="#revisions-new-${revisionId}"
                                aria-expanded="false"
                                aria-controls="revisions-new-${revisionId}">
                            <i class="bi bi-plus-circle"></i>
                        </button>
                        <strong>${escapeHtml(title)}</strong>
                        <span class="badge bg-info ms-2">${typeDisplay}</span>
                        <span class="badge bg-secondary ms-2">Ревизий: 1</span>
                    </div>
                    <div>
                        <button class="btn btn-sm btn-outline-secondary edit-doc-btn me-1"
                                data-doc-id="new-${revisionId}"
                                data-doc-title="${escapeHtml(title)}"
                                data-doc-type="${docType}"
                                data-doc-code=""
                                data-doc-aircraft="">
                            <i class="bi bi-pencil"></i>
                        </button>
                        <button class="btn btn-sm btn-danger delete-doc-btn"
                                data-doc-id="new-${revisionId}"
                                data-doc-title="${escapeHtml(title)}">
                            <i class="bi bi-trash"></i>
                        </button>
                    </div>
                </div>
                <div class="collapse" id="revisions-new-${revisionId}">
                    <ul class="list-unstyled mt-2 ps-4">
                        ${createRevisionHtml(revLabel, revNumber, revisionId, true)}
                    </ul>
                </div>
            </li>
        `;
    }

    function createRevisionHtml(revLabel, revNumber, revisionId, isNew = false) {
        const statusBadge = `
            <span class="badge status-badge" data-revision-id="${revisionId}" data-status="PENDING">
                <span class="badge bg-warning">В очереди</span>
            </span>
        `;
        return `
            <li class="d-flex justify-content-between align-items-center py-1 border-bottom revision-item">
                <span>
                    <a href="/static/pdfjs/web/viewer.html?file=/pdf-proxy/${revisionId}/" target="_blank">
                        ${escapeHtml(revLabel)}
                    </a>
                    (без даты)
                    <span class="badge bg-secondary">0 стр.</span>
                    <span class="badge bg-secondary revision-number-badge">№${escapeHtml(revNumber || '—')}</span>
                </span>
                ${statusBadge}
                <div>
                    <button class="btn btn-sm btn-outline-secondary edit-revision-btn"
                            data-revision-id="${revisionId}"
                            data-revision-label="${escapeHtml(revLabel)}"
                            data-effective-date=""
                            data-revision-number=""
                            disabled>
                        <i class="bi bi-pencil"></i>
                    </button>
                    <button class="btn btn-sm btn-danger delete-revision-btn"
                            data-revision-id="${revisionId}"
                            data-doc-title=""
                            data-rev-label="${escapeHtml(revLabel)}"
                            disabled>
                        <i class="bi bi-trash"></i>
                    </button>
                </div>
            </li>
        `;
    }

    function escapeHtml(text) {
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    function getDocumentTypeDisplay(docType) {
        return window.DOCUMENT_TYPE_MAP?.[docType] || docType;
    }

    // ---------- Делегирование событий ----------
    if (documentsList) {
        // Удаление ревизии
        documentsList.addEventListener('click', function(e) {
            const btn = e.target.closest('.delete-revision-btn');
            if (!btn) return;
            const revId = btn.dataset.revisionId;
            const docTitle = btn.dataset.docTitle || 'документ';
            const revLabel = btn.dataset.revLabel || '';
            if (!confirm(`Удалить ревизию "${revLabel}" документа "${docTitle}"?`)) {
                return;
            }
            showLoadingOverlay(`Удаление ревизии "${revLabel}"...`);

            const csrftoken = getCookie('csrftoken');
            fetch(`/doc_spaces/api/revision/${revId}/delete/`, {
                method: 'POST',
                headers: {
                    'X-CSRFToken': csrftoken,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({}),
                credentials: 'same-origin'
            })
            .then(response => {
                if (!response.ok) {
                    return response.text().then(text => Promise.reject(new Error(text)));
                }
                return response.json();
            })
            .then(data => {
                const row = btn.closest('li');
                if (row) row.remove();
                const docItem = btn.closest('.doc-item');
                if (docItem) {
                    const revList = docItem.querySelector('ul');
                    if (revList && revList.children.length === 0) {
                        docItem.remove();
                    } else {
                        updateDocCounter(docItem);
                    }
                }
                hideLoadingOverlay();
            })
            .catch(error => {
                hideLoadingOverlay();
                alert(`Ошибка удаления: ${error.message}`);
            });
        });

        // Удаление всего документа
        documentsList.addEventListener('click', function(e) {
            const btn = e.target.closest('.delete-doc-btn');
            if (!btn) return;
            const docId = btn.dataset.docId;
            const docTitle = btn.dataset.docTitle || 'документ';
            if (!confirm(`Удалить документ "${docTitle}" и все его ревизии?`)) {
                return;
            }
            showLoadingOverlay(`Удаление документа "${docTitle}"...`);

            const csrftoken = getCookie('csrftoken');
            fetch(`/doc_spaces/api/document/${docId}/delete/`, {
                method: 'DELETE',
                headers: {
                    'X-CSRFToken': csrftoken,
                    'Content-Type': 'application/json'
                },
                credentials: 'same-origin'
            })
            .then(response => {
                if (!response.ok) {
                    return response.text().then(text => Promise.reject(new Error(text)));
                }
                return response.json();
            })
            .then(data => {
                const docItem = btn.closest('.doc-item');
                if (docItem) docItem.remove();
                hideLoadingOverlay();
            })
            .catch(error => {
                hideLoadingOverlay();
                alert(`Ошибка удаления документа: ${error.message}`);
            });
        });

        // Редактирование документа – открытие модалки
        documentsList.addEventListener('click', function(e) {
            const btn = e.target.closest('.edit-doc-btn');
            if (!btn) return;
            // Заполняем модалку
            const docId = btn.dataset.docId;
            const title = btn.dataset.docTitle;
            const docType = btn.dataset.docType;
            const code = btn.dataset.docCode || '';
            const aircraft = btn.dataset.docAircraft || '';

            document.getElementById('edit-doc-id').value = docId;
            document.getElementById('edit-doc-title').value = title;
            document.getElementById('edit-doc-code').value = code;
            document.getElementById('edit-doc-aircraft').value = aircraft;

            const editDocType = document.getElementById('edit-doc-type');
            const options = editDocType.options;
            for (let i = 0; i < options.length; i++) {
                if (options[i].value === docType) {
                    options[i].selected = true;
                    break;
                }
            }
            new bootstrap.Modal(document.getElementById('editDocumentModal')).show();
        });

        // Редактирование ревизии – открытие модалки
        documentsList.addEventListener('click', function(e) {
            const btn = e.target.closest('.edit-revision-btn');
            if (!btn) return;
            if (btn.disabled) return;

            const revId = btn.dataset.revisionId;
            const revLabel = btn.dataset.revisionLabel;
            const effDate = btn.dataset.effectiveDate || '';
            const revNumber = btn.dataset.revisionNumber || '';

            document.getElementById('edit-revision-id').value = revId;
            document.getElementById('edit-revision-label').value = revLabel;
            document.getElementById('edit-effective-date').value = effDate;
            document.getElementById('edit-revision-number').value = revNumber;

            new bootstrap.Modal(document.getElementById('editRevisionModal')).show();
        });
    }

    // ---------- Сохранение изменений документа (модалка) ----------
    document.getElementById('save-doc-changes').addEventListener('click', function() {
        const docId = document.getElementById('edit-doc-id').value;
        const csrftoken = getCookie('csrftoken');

        const data = {
            title: document.getElementById('edit-doc-title').value,
            document_type: document.getElementById('edit-doc-type').value,
            document_code: document.getElementById('edit-doc-code').value,
            aircraft_type: document.getElementById('edit-doc-aircraft').value,
        };

        fetch(`/doc_spaces/api/document/${docId}/update/`, {
            method: 'POST',
            headers: {
                'X-CSRFToken': csrftoken,
                'Content-Type': 'application/json'
            },
            body: JSON.stringify(data),
            credentials: 'same-origin'
        })
        .then(response => {
            if (!response.ok) {
                return response.json().then(err => Promise.reject(err));
            }
            return response.json();
        })
        .then(data => {
            if (data.error) {
                alert('Ошибка: ' + data.error);
                return;
            }
            const editBtn = document.querySelector(`button[data-doc-id="${docId}"]`);
            if (editBtn) {
                const docItem = editBtn.closest('.doc-item');
                if (docItem) {
                    const titleSpan = docItem.querySelector('strong');
                    const typeBadge = docItem.querySelector('.badge.bg-info');
                    if (titleSpan) titleSpan.textContent = data.title;
                    if (typeBadge) typeBadge.textContent = data.document_type_display || data.document_type;
                    editBtn.dataset.docTitle = data.title;
                    editBtn.dataset.docType = data.document_type;
                    editBtn.dataset.docCode = data.document_code || '';
                    editBtn.dataset.docAircraft = data.aircraft_type || '';
                }
            }
            bootstrap.Modal.getInstance(document.getElementById('editDocumentModal')).hide();
        })
        .catch(error => {
            alert('Ошибка при сохранении: ' + (error.error || error.message || 'Неизвестная ошибка'));
        });
    });

    // ---------- Сохранение изменений ревизии (модалка) ----------
    document.getElementById('save-revision-changes').addEventListener('click', function() {
        const revId = document.getElementById('edit-revision-id').value;
        const csrftoken = getCookie('csrftoken');

        const data = {
            revision_label: document.getElementById('edit-revision-label').value,
            effective_date: document.getElementById('edit-effective-date').value || null,
            revision_number: document.getElementById('edit-revision-number').value || null,
        };
        console.log('📤 Отправляемые данные:', data);

        if (!data.revision_label.trim()) {
            alert('Метка ревизии обязательна');
            return;
        }

        fetch(`/doc_spaces/api/revision/${revId}/update/`, {
            method: 'POST',
            headers: {
                'X-CSRFToken': csrftoken,
                'Content-Type': 'application/json'
            },
            body: JSON.stringify(data),
            credentials: 'same-origin'
        })
        .then(response => {
            if (!response.ok) {
                return response.json().then(err => Promise.reject(err));
            }
            return response.json();
        })
        .then(data => {
            if (data.error) {
                alert('Ошибка: ' + data.error);
                return;
            }
            const revRow = document.querySelector(`button[data-revision-id="${revId}"]`).closest('li');
            if (revRow) {
                // Обновляем метку
                const link = revRow.querySelector('a');
                if (link) {
                    link.textContent = data.revision_label || revRow.dataset.revisionLabel;
                }
                // Обновляем дату
                const dateSpan = revRow.querySelector('span:nth-child(2)');
                if (dateSpan && data.effective_date) {
                    const dateObj = new Date(data.effective_date);
                    dateSpan.textContent = `(${dateObj.toLocaleDateString('ru-RU')})`;
                }
                // Обновляем номер
                const numberSpan = revRow.querySelector('.revision-number-badge');
                if (numberSpan && data.revision_number !== undefined) {
                    numberSpan.textContent = data.revision_number ? `№${data.revision_number}` : '—';
                }
                // Обновляем data-атрибуты кнопки редактирования
                const editBtn = revRow.querySelector('.edit-revision-btn');
                if (editBtn) {
                    editBtn.dataset.revisionLabel = data.revision_label;
                    editBtn.dataset.effectiveDate = data.effective_date || '';
                    editBtn.dataset.revisionNumber = data.revision_number || '';
                }
                // Обновляем data-атрибут кнопки удаления (метка)
                const delBtn = revRow.querySelector('.delete-revision-btn');
                if (delBtn) {
                    delBtn.dataset.revLabel = data.revision_label;
                }
            }
            bootstrap.Modal.getInstance(document.getElementById('editRevisionModal')).hide();
        })
        .catch(error => {
            alert('Ошибка при сохранении ревизии: ' + (error.error || error.message || 'Неизвестная ошибка'));
        });
    });

    // ---------- Переключение иконок плюс/минус для ревизий ----------
    document.querySelectorAll('.collapse').forEach(function(collapse) {
        collapse.addEventListener('show.bs.collapse', function() {
            const btn = this.closest('.doc-item').querySelector('.toggle-revisions-btn');
            if (btn) {
                btn.innerHTML = '<i class="bi bi-dash-circle"></i>';
            }
        });
        collapse.addEventListener('hide.bs.collapse', function() {
            const btn = this.closest('.doc-item').querySelector('.toggle-revisions-btn');
            if (btn) {
                btn.innerHTML = '<i class="bi bi-plus-circle"></i>';
            }
        });
    });

    // ---------- Подсветка блоков при наведении на кнопки ----------
    document.addEventListener('mouseover', function(e) {
        const btn = e.target.closest('.edit-doc-btn, .delete-doc-btn');
        if (btn) {
            const docHeader = btn.closest('.doc-header');
            if (docHeader) {
                docHeader.classList.add('shadow-sm', 'bg-light');
            }
        }
        const revBtn = e.target.closest('.edit-revision-btn, .delete-revision-btn');
        if (revBtn) {
            const revItem = revBtn.closest('.revision-item');
            if (revItem) {
                revItem.classList.add('shadow-sm', 'bg-light');
            }
        }
    });

    document.addEventListener('mouseout', function(e) {
        const btn = e.target.closest('.edit-doc-btn, .delete-doc-btn');
        if (btn) {
            const docHeader = btn.closest('.doc-header');
            if (docHeader) {
                docHeader.classList.remove('shadow-sm', 'bg-light');
            }
        }
        const revBtn = e.target.closest('.edit-revision-btn, .delete-revision-btn');
        if (revBtn) {
            const revItem = revBtn.closest('.revision-item');
            if (revItem) {
                revItem.classList.remove('shadow-sm', 'bg-light');
            }
        }
    });

    // ---------- ЗАПУСК ОПРОСА СТАТУСОВ ----------
    const uploadFormForPoll = document.getElementById('upload-form');
    if (uploadFormForPoll) {
        const workspaceId = uploadFormForPoll.dataset.workspaceId;
        if (workspaceId) {
            const statusElements = document.querySelectorAll('.status-badge');
            console.log('🔍 Найдено элементов статуса:', statusElements.length);
            let hasPending = false;
            statusElements.forEach(el => {
                const status = el.dataset.status;
                console.log(`   Элемент ${el.dataset.revisionId}: статус "${status}"`);
                if (status && status !== 'COMPLETED' && status !== 'FAILED') {
                    hasPending = true;
                }
            });
            if (hasPending) {
                console.log('🔄 Есть незавершённые ревизии, запускаем опрос');
                pollRevisionStatuses(workspaceId);
            } else {
                console.log('✅ Все ревизии завершены, опрос не требуется');
            }
        } else {
            console.warn('⚠️ workspaceId не найден в data-атрибуте формы');
        }
    }
});