// static/js/history.js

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

document.addEventListener('DOMContentLoaded', function() {
    // ---------- Копирование сырых результатов ----------
    document.querySelectorAll('.copy-raw-btn').forEach(btn => {
        btn.addEventListener('click', function() {
            const targetSelector = this.dataset.target;
            const container = document.querySelector(targetSelector);
            if (container) {
                const text = container.innerText;
                navigator.clipboard.writeText(text).then(() => {
                    alert('Сырые результаты скопированы в буфер обмена');
                }).catch(err => {
                    alert('Ошибка копирования: ' + err);
                });
            }
        });
    });

    // ---------- Копирование агрегированного ответа ----------
    document.querySelectorAll('.copy-aggregated-btn').forEach(btn => {
        btn.addEventListener('click', function() {
            const targetSelector = this.dataset.target;
            const container = document.querySelector(targetSelector);
            if (container) {
                const text = container.innerText;
                navigator.clipboard.writeText(text).then(() => {
                    alert('Агрегированный ответ скопирован в буфер обмена');
                }).catch(err => {
                    alert('Ошибка копирования: ' + err);
                });
            }
        });
    });

    // ---------- Поделиться (заглушка) ----------
    document.querySelectorAll('.share-raw-btn, .share-aggregated-btn').forEach(btn => {
        btn.addEventListener('click', function() {
            alert('Функция "Поделиться" будет реализована позже.');
        });
    });

    // ---------- Удаление записи истории через AJAX ----------
    document.querySelectorAll('.delete-history-btn').forEach(btn => {
        btn.addEventListener('click', function() {
            const id = this.dataset.id;
            const query = this.dataset.query;
            if (confirm(`Удалить запись "${query}" из истории?`)) {
                const csrftoken = getCookie('csrftoken');
                fetch(`/history/delete/${id}/`, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': csrftoken,
                        'Content-Type': 'application/json'
                    },
                    credentials: 'same-origin'
                })
                .then(response => {
                    if (response.ok) {
                        // Удаляем карточку из DOM
                        const card = this.closest('.card');
                        if (card) card.remove();
                        //alert('Запись удалена');
                    } else {
                        return response.json().then(data => {
                            alert('Ошибка: ' + (data.error || 'Неизвестная ошибка'));
                        });
                    }
                })
                .catch(err => {
                    alert('Ошибка соединения: ' + err);
                });
            }
        });
    });
});