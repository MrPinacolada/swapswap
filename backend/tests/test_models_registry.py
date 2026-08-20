"""Каждая модель обязана быть в `Base.metadata` после ГОЛОГО `import app.models`.

Мотив (ревью правок 2026-08-20, P1-6): `AdminAuditLog` (D-113) не был зарегистрирован в
`app/models/__init__.py`. В `Base.metadata` он попадал только транзитивно — через цепочку
`app.main → api.admin → audit_service → models.admin_audit_log`.

Почему это тихо и опасно. `alembic/env.py` делает `from app.models import Base` и берёт
`Base.metadata` как эталон схемы. Незарегистрированная таблица в эталон не попадает, значит для
autogenerate она «лишняя в БД» — и он честно выпишет `op.drop_table('admin_audit_log')`. Первая же
автогенерённая миграция снесла бы трёхлетний юридический журнал модераторских действий.

Ни один существующий тест этого не ловил: `conftest.py` строит схему через
`Base.metadata.create_all` ПОСЛЕ импорта приложения, поэтому таблица там есть всегда, а миграции
в тестах не исполняются вовсе.

Тест — про КЛАСС ошибки, а не про одну модель: он ходит по файлам `app/models/*.py`, поэтому
следующая забытая регистрация покраснеет сама.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

# ПОДПРОЦЕСС ОБЯЗАТЕЛЕН, и это не перестраховка. Первая версия теста делала проверку прямо здесь —
# и проходила ДАЖЕ БЕЗ регистрации, потому что `conftest.py` к этому моменту уже импортировал
# `app.main`, а с ним и всю транзитивную цепочку: таблица оказывалась в `Base.metadata` независимо
# от `__init__.py`. Пустой тест, поймано на проверке откатом (ревью правок 2026-08-20).
#
# Свежий интерпретатор воспроизводит ровно то окружение, в котором работает `alembic/env.py`:
# он импортирует ТОЛЬКО `app.models` и больше ничего.
_PROBE = """
import json, sys
import app.models
from app.models.base import Base
print(json.dumps(sorted(Base.metadata.tables)))
"""


def _tables_seen_by_alembic() -> set[str]:
    """Таблицы в Base.metadata после ГОЛОГО `import app.models`, в чистом процессе."""
    import json

    root = Path(__file__).resolve().parents[1]
    res = subprocess.run(  # noqa: S603 — фиксированная команда, ввода снаружи нет
        [sys.executable, "-c", _PROBE], cwd=root, capture_output=True, text=True, check=True
    )
    return set(json.loads(res.stdout))


def test_every_model_module_is_registered_in_the_package() -> None:
    """Все таблицы из `app/models/*.py` видны после голого `import app.models`."""
    import importlib
    import pkgutil

    import app.models

    declared: dict[str, str] = {}  # table name → модуль, где объявлена
    for mod in pkgutil.iter_modules(app.models.__path__):
        module = importlib.import_module(f"app.models.{mod.name}")
        for obj in vars(module).values():
            table = getattr(obj, "__tablename__", None)
            # Только классы, ОБЪЯВЛЕННЫЕ здесь: импортированные чужие модели не считаем.
            if table and getattr(obj, "__module__", None) == module.__name__:
                declared[table] = mod.name

    registered = _tables_seen_by_alembic()
    missing = {t: m for t, m in declared.items() if t not in registered}

    assert missing == {}, (
        "Таблицы объявлены, но не попадают в Base.metadata через `import app.models` — "
        "autogenerate выпишет им DROP TABLE. Добавь импорт в app/models/__init__.py: "
        f"{missing}"
    )
