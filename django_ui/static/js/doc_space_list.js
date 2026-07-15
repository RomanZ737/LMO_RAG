// static/js/doc_space_list.js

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
    // ---------- Удаление пространства ----------
    document.querySelectorAll('.delete-space-btn').forEach(btn => {
        btn.addEventListener('click', function() {
            const id = this.dataset.id;
            const name = this.dataset.name;
            if (confirm(`Удалить пространство "${name}"? Все документы внутри будут удалены.`)) {
                const csrftoken = getCookie('csrftoken');
                fetch(`/doc_spaces/delete/${id}/`, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': csrftoken,
                        'Content-Type': 'application/json'
                    },
                    credentials: 'same-origin'
                })
                .then(response => {
                    if (response.ok) {
                        const card = this.closest('.card');
                        if (card) card.remove();
                    } else {
                        response.text().then(text => {
                            alert('Ошибка при удалении: ' + text);
                        });
                    }
                })
                .catch(err => {
                    alert('Ошибка соединения: ' + err);
                });
            }
        });
    });

    // ---------- Редактирование (пока просто переход на страницу редактирования) ----------
    document.querySelectorAll('.edit-space-btn').forEach(btn => {
        btn.addEventListener('click', function() {
            const id = this.dataset.id;
            window.location.href = `/doc_spaces/update/${id}/`;
        });
    });
});