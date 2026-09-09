"""D-142: раннер воркера — две очереди в одном процессе.

Файл существует ради ОДНОЙ регрессии, и она стоила бы гардероба целиком: медиа-воркер
конструировался без `on_startup`, а `remove_background` читает провайдера вырезки и хранилище из
`ctx` по ключу. Каждая задача падала бы на KeyError, вещь оставалась в вечном PENDING, через
полчаса свип переводил бы её в FAILED — и так КАЖДАЯ вещь, потому что после D-142 вся вырезка
уезжает именно в эту очередь. Тестов на раннер не было вовсе, поймал это гейт по партии.
"""

from __future__ import annotations

import inspect

from app.core.config import get_settings
from app.workers import run as worker_run
from app.workers.enqueue import enqueue_bg_removal
from app.workers.wardrobe import remove_background


def test_media_worker_gets_the_context_its_only_task_reads() -> None:
    """Ключи, которые задача берёт из `ctx`, кладёт ровно один хук — он обязан быть у ОБОИХ
    воркеров. Сверяем по исходнику задачи, а не по списку наизусть: добавят третий ключ —
    тест обязан упасть здесь, а не на проде через полчаса после выката."""
    src = inspect.getsource(remove_background)
    for key in ('ctx["bg_removal_provider"]', 'ctx["storage"]'):
        assert key in src, f"задача больше не читает {key} — обнови тест вместе с ней"

    media = worker_run._media_worker()
    main = worker_run._main_worker()
    assert media.on_startup is not None, "медиа-воркер без on_startup — все вырезки упадут"
    assert media.on_startup is main.on_startup, "разные хуки = разный ctx у одной и той же задачи"


def test_the_two_workers_read_different_queues() -> None:
    """Смысл разнесения: вырезка не стоит за нейромодерацией. Совпади имена — партия добавлений
    снова блокировала бы публикацию вещей у всей платформы."""
    media = worker_run._media_worker()
    main = worker_run._main_worker()
    assert media.queue_name == get_settings().arq_media_queue
    assert media.queue_name != main.queue_name


def test_bg_removal_is_still_registered_in_the_main_worker() -> None:
    """Переходное окно выката: задачи, поставленные СТАРЫМ бэкендом в общую очередь, обязан
    доесть основной воркер. Убирать дубль можно через сутки после выката, не раньше."""
    main = worker_run._main_worker()
    assert "remove_background" in {f.name for f in main.functions.values()}


def test_bg_removal_enqueues_into_the_media_queue() -> None:
    """Отправитель и читатель обязаны сойтись на одном имени очереди: разъедься они, задачи
    уходили бы в очередь без читателя и умирали по свипу — молча."""
    src = inspect.getsource(enqueue_bg_removal)
    assert "arq_media_queue" in src
