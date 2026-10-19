"""Карта мудборда для редактора: один PDF из исходников кода (веса, тексты, паспорта, промпт).

Пересобрать после правки весов, текстов или паспортов (из backend/):
  .venv/bin/python ../docs/research/mood-2026-10-10/map/build.py /tmp/map.html
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer \
    --print-to-pdf=../docs/research/mood-2026-10-10/moodboard-map-<дата>.pdf file:///tmp/map.html
"""

import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, "tests")

from app.services import moodboard_bridge as port  # noqa: E402
from app.services import moodboard_package as pkg  # noqa: E402
from app.services import moodboard_vocab as vocab  # noqa: E402

REPO = Path("..").resolve()
OUT = Path(sys.argv[1])
e = html.escape

DRAFT_DIRECTIONS = {2, 5, 7, 8, 9, 14}
DRAFT_SUBTYPES = {("тёплая романтика", "солнечная богема"): 5, ("тёплая романтика", "регентство"): 2}


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def fmt_w(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x).replace(".", ",")


def votes_cells(rows):
    full = [cap(w) for w, wt in rows if wt == 1]
    half = [cap(w) for w, wt in rows if wt != 1]
    return (", ".join(full) or "<span class='dash'>нет</span>", ", ".join(half) or "<span class='dash'>—</span>")


# ---- лендинг: подсказки уточнения животных ---------------------------------------------------
content = (REPO / "frontend-landing/src/lib/moodboard/content.ts").read_text(encoding="utf-8")
ANIMAL_HINTS = {
    m.group(1): (m.group(2), m.group(3))
    for m in re.finditer(r"\{ slug: '(\w+)', name: '([^']+)', refineTitle: '[^']*', hint: '([^']*)' \}", content)
}
passports = json.loads((REPO / "backend/assets/moodboard/passports.json").read_text(encoding="utf-8"))["passports"]

parts: list[str] = []
add = parts.append

# ---- обложка ----------------------------------------------------------------------------------
add("""
<section class="cover">
  <div class="kicker">Анкета «Твой мудборд» · рабочая карта</div>
  <h1>Мудборд целиком</h1>
  <p class="sub">Что спрашиваем, как считаем, что уходит в ChatGPT. Веса, паспорта, промпт.<br>
  Редакция 14 октября 2026. Всё, что здесь, собрано прямо из рабочих файлов.</p>
  <div class="box">
    <p><b>Как читать.</b> Разделы идут в том порядке, в каком данные проходят путь: анкета
    (раздел 2), расчёт по ответам (3–6), передача в ChatGPT (7), паспорта направлений (8),
    черновое и открытые вопросы (9), промпт целиком (приложение).</p>
    <p><b>Пометка «черновик»</b> стоит у строк, которые мы проставили по аналогии и ждём от вас:
    голоса шести новых направлений и два добавления в подвиды.</p>
  </div>
  <h2 class="toc-h">Содержание</h2>
  <ol class="toc">
    <li>Общая схема</li><li>Анкета: шаги и вопросы</li><li>Как читаются ответы</li>
    <li>Полюса</li><li>Миры и голоса</li><li>Подвиды, палитра, правила одежды</li>
    <li>Что уходит в ChatGPT</li><li>Паспорта 14 направлений</li><li>Черновое и вопросы к вам</li>
    <li>Приложение: промпт для ChatGPT (английский)</li>
  </ol>
</section>
""")

# ---- 1. схема ------------------------------------------------------------------------------------
add("""
<section>
<h2><span class="n">1</span>Общая схема</h2>
<div class="flow">
  <div class="step"><b>Анкета на сайте</b><span>8 шагов: 14 направлений, фото и рост, драпинг,
  животные, растения, 7 вопросов, среда</span></div>
  <div class="arrow">↓</div>
  <div class="step"><b>Расчёт по ответам</b><span>ядро из двух полюсов; рейтинг 14 миров по
  голосам направлений, полюсов, растений и среды; подвид; базовая палитра по драпингу</span></div>
  <div class="arrow">↓</div>
  <div class="step"><b>Пакет из CRM</b><span>текст для чата (промпт, ответы, расчёт, паспорта
  понравившихся направлений, три мира-кандидата), анфас и карточки выбранных животных и растений</span></div>
  <div class="arrow">↓</div>
  <div class="step"><b>ChatGPT</b><span>выбирает ведущий мир из трёх кандидатов, глядя на анфас;
  пишет концепцию и список фрагментов; рисует коллаж 2:3 с пустой ячейкой под портрет</span></div>
  <div class="arrow">↓</div>
  <div class="step"><b>Оператор</b><span>проверяет фрагменты, вклеивает анфас в пустую ячейку
  без ретуши</span></div>
</div>
<p class="small">Мир по лицу (семь осей из ранбука) в автоматический расчёт не входит: эту часть
теперь делает ChatGPT по анфасу, выбирая из трёх лучших миров по ответам.</p>
</section>
""")

# ---- 2. анкета ---------------------------------------------------------------------------------
add("<section><h2><span class='n'>2</span>Анкета: шаги и вопросы</h2>")
add("<p>Тексты ровно те, что видит человек. Порядок вариантов в вопросах при показе перемешивается.</p>")

add("<h3>Шаг 2. Направления, 14 досок</h3>")
add("<p>Каждое направление показано доской-мудбордом. Оценка: <b>Нравится</b>, <b>Нейтрально</b>, "
    "<b>Не моё</b>, плюс комментарий своими словами. После «Нравится» и «Нейтрально» нужно хотя бы "
    "три символа комментария. Номер направления — номер паспорта (раздел 8).</p>")
add("<table><thead><tr><th>№</th><th>Направление</th><th>Коротко (вводная фраза паспорта)</th></tr></thead><tbody>")
for p in passports:
    add(f"<tr><td class='num'>{p['n']:02d}</td><td class='name'>{e(p['title'])}</td><td class='why'>{e(p['lead'])}</td></tr>")
add("</tbody></table>")

add("<h3>Шаг 3. Фото и рост</h3><p>Анфас, профиль и полный рост при дневном свете без фильтров, "
    "плюс одно-два любимых фото; рост 140–200 см. В ChatGPT уходит только анфас.</p>")

add("<h3>Шаг 4. Драпинг</h3><p>Человек прикладывает вещь нужного цвета к лицу у окна. У каждого "
    f"вопроса третий вариант: «{e(pkg._UNKNOWN)}».</p><table><thead><tr><th>Вопрос</th><th>Варианты</th></tr></thead><tbody>")
for text, opts in pkg.DRAPING.values():
    add(f"<tr><td>{e(text)}</td><td>{e(' / '.join(opts.values()))}</td></tr>")
add("</tbody></table>")

add("<h3>Шаг 5. Животные</h3><p>12 карточек в случайном порядке. На каждой два переключателя: "
    "<b>Это я</b> и <b>Хочу такой образ</b>, до двух в каждой категории, можно никого. Если никто "
    "не подходит, можно написать своё животное. Потом необязательное уточнение каждого отмеченного "
    "и до трёх признаков «что узнаёшь».</p>")
add("<table><thead><tr><th>Животное</th><th>Подсказка уточнения</th></tr></thead><tbody>")
for slug in vocab.ANIMALS:
    name, hint = ANIMAL_HINTS[slug]
    if slug == "koshka":
        hint = "типы: " + "; ".join(pkg.CAT_TYPES.values()) + "; или своя порода"
    add(f"<tr><td class='name'>{e(name)}</td><td class='why'>{e(hint)}</td></tr>")
add("</tbody></table>")
add(f"<p class='small'>Признаки: {e('; '.join(pkg.FEATURES.values()))}. Животные голосов мирам не дают: "
    "они идут в коллаж символом (раздел 6).</p>")

add("<h3>Шаг 6. Растения</h3><p>10 карточек: фото и строка описания. Оценка как у направлений. "
    "После «Нравится» второй вопрос: <b>Это тоже я</b> или <b>Хотела бы быть такой</b>. Слова из "
    "описания можно отметить.</p><table><thead><tr><th>Растение</th><th>Описание на карточке</th></tr></thead><tbody>")
for name, desc in pkg.PLANTS.values():
    add(f"<tr><td class='name'>{e(name)}</td><td class='why'>{e(desc)}</td></tr>")
add("</tbody></table>")

add("<h3>Шаг 7. Семь вопросов</h3><table><thead><tr><th>№</th><th>Вопрос</th><th>Варианты (а–д)</th><th>Выбор</th></tr></thead><tbody>")
single = {"4", "5", "6"}
for qid, (text, opts) in pkg.QUESTIONS.items():
    kind = "один" if qid in single else ("несколько или ни одного" if qid == "7" else "несколько")
    add(f"<tr><td class='num'>{qid}</td><td>{e(text)}</td><td class='why'>{e('; '.join(f'{l}) {o}' for l, o in zip(vocab.QUESTION_LETTERS, opts)))}</td><td class='why'>{kind}</td></tr>")
add("</tbody></table>")

add(f"<h3>Шаг 8. Среда</h3><p>«{e(pkg.ENV_QUESTION)}» Потом для каждого места разновидность "
    "(или своё) и одна атмосфера на всё.</p><table><thead><tr><th>Место</th><th>Разновидности</th></tr></thead><tbody>")
for slug, label in pkg.SPACES.items():
    varieties = ", ".join(cap(v) for v in vocab.SPACES[slug][1].values())
    add(f"<tr><td class='name'>{e(label)}</td><td>{e(varieties)}, своё</td></tr>")
add("</tbody></table>")
add(f"<p>Атмосферы: {e('; '.join(cap(a) for a in vocab.ATMOSPHERES.values()))}.</p></section>")

# ---- 3. типы ответов ---------------------------------------------------------------------------
add("""
<section>
<h2><span class="n">3</span>Как читаются ответы</h2>
<p>Каждый ответ получает тип. Тип решает, где ответ окажется в коллаже. Эту таблицу получает и ChatGPT.</p>
<table><thead><tr><th>Тип</th><th>Что значит</th><th>Место в коллаже</th></tr></thead><tbody>
<tr><td class="name">A «Это я»</td><td>То, что человек связывает с собой</td><td>Основа мудборда</td></tr>
<tr><td class="name">B «Мне нравится»</td><td>Нравится, но не обязательно про неё</td><td>Второстепенный акцент</td></tr>
<tr><td class="name">C «Хотела бы быть такой»</td><td>Желаемый образ</td><td>Один малый фрагмент, в тени; не в центре</td></tr>
<tr><td class="name">D «Точно нет»</td><td>Явный отказ</td><td>Запрет: ничего в коллаже не может ему противоречить</td></tr>
</tbody></table>
<table><thead><tr><th>Ответ анкеты</th><th>Тип</th></tr></thead><tbody>
<tr><td>Животное «Это я», его уточнение, признаки, текст; своё животное</td><td>A</td></tr>
<tr><td>Животное «Хочу такой образ»</td><td>C</td></tr>
<tr><td>Растение «Нравится» + «Это тоже я»</td><td>A</td></tr>
<tr><td>Растение «Нравится» + «Хотела бы быть такой»</td><td>C</td></tr>
<tr><td>Растение «Нравится» без второго ответа</td><td>B</td></tr>
<tr><td>Вопросы 1, 4, 5, 6</td><td>A</td></tr>
<tr><td>Вопрос 2 (как хочет произвести впечатление)</td><td>B; может задать режим «по случаю»</td></tr>
<tr><td>Вопрос 3 (одежда в обычной жизни)</td><td>правило для одежды (раздел 6)</td></tr>
<tr><td>Вопрос 7 (чего точно не хочет)</td><td>D</td></tr>
<tr><td>Место, разновидность, атмосфера</td><td>A</td></tr>
<tr><td>Драпинг</td><td>A для цвета</td></tr>
<tr><td>Направление «Нравится»</td><td>B. Оговорка в комментарии («только на работу», «под настроение») делает его режимом, а не основным образом</td></tr>
<tr><td>Направление или растение «Нейтрально»</td><td>только то, что названо в комментарии</td></tr>
<tr><td>Направление или растение «Не моё»</td><td>D; то, что принято в комментарии («а вот это да»), остаётся B</td></tr>
</tbody></table>
<p>Порядок важности: отказы (D) всегда; её прямые слова о себе (A); расчёт; устойчивые повторы;
отдельные «нравится» (B); желаемое (C).</p>
</section>
""")

# ---- 4. полюса ---------------------------------------------------------------------------------
add("<section><h2><span class='n'>4</span>Полюса</h2><p>Пять полюсов: живая, сексуальная, спокойная, "
    "нежная, дикая. Вопросы 1, 2, 4, 5, 6 голосуют за полюса так:</p>")
add("<table><thead><tr><th>Вопрос</th>" + "".join(f"<th>{l}</th>" for l in vocab.QUESTION_LETTERS) + "</tr></thead><tbody>")
for q, row in port.POLE_OF.items():
    opts = pkg.QUESTIONS[str(q)][1]
    cells = "".join(f"<td><b>{e(row[l])}</b><br><span class='small'>{e(o)}</span></td>" for l, o in zip(vocab.QUESTION_LETTERS, opts))
    add(f"<tr><td class='num'>{q}</td>{cells}</tr>")
add("</tbody></table>")
add("<p><b>Ядро</b>: два полюса с наибольшим числом голосов. Ничья за место: выше тот, у кого есть "
    "голос в вопросе 4, дальше по алфавиту. Полюс без голосов в ядро не идёт.</p>")
add("<table><thead><tr><th>Полюс ядра</th><th>Мир, 1</th><th>Мир, 0,5</th></tr></thead><tbody>")
for pole, rows in port.VOTES["poles"].items():
    f, h = votes_cells(rows)
    add(f"<tr><td class='name'>{cap(pole)}</td><td>{f}</td><td>{h}</td></tr>")
add("</tbody></table></section>")

# ---- 5. миры и голоса --------------------------------------------------------------------------
add("<section><h2><span class='n'>5</span>Миры и голоса</h2>")
add("<p><b>Мир</b> — атмосфера всего коллажа: свет, место, символы. Это не стиль одежды: стиль задают "
    "направления. Миров 14.</p><table><thead><tr><th>Мир</th><th>Описание</th></tr></thead><tbody>")
for w in port.WORLDS:
    add(f"<tr><td class='name'>{e(cap(w))}</td><td class='why'>{e(port.WORLD_DESCRIPTIONS[w])}</td></tr>")
add("</tbody></table>")
add("<h3>Как считаются голоса</h3><ul>"
    "<li>Вес <b>1</b> — точное соответствие, <b>0,5</b> — «условно», «частично», «только при…». "
    "Условие в скобках расчёт не проверяет: 0,5 засчитывается как есть.</li>"
    "<li>Направление «Нравится» добавляет миру голоса из таблицы, «Не моё» вычитает те же голоса, "
    "«Нейтрально» не даёт ничего. Оговорки в комментариях расчёт не читает, их читает ChatGPT.</li>"
    "<li>Растение даёт голоса за «Нравится», кроме «Хотела бы быть такой»: желаемое в мир не идёт.</li>"
    "<li>Полюса дают голоса двумя полюсами ядра. Среда даёт голоса только за разновидность места (до двух); "
    "место в целом и атмосфера голосов не дают, они идут в коллаж.</li>"
    "<li>Доля мира = его голоса ÷ максимум, который он может набрать, но не меньше чем ÷ "
    f"{fmt_w(port.CAP_FLOOR)}. Иначе мир с маленьким максимумом выигрывал бы от одного полуголоса.</li>"
    "<li>Три мира с наибольшей долей уходят в ChatGPT кандидатами.</li></ul>")

add("<h3>Направления → миры</h3><table><thead><tr><th>№</th><th>Направление</th><th>Мир, 1</th><th>Мир, 0,5</th><th>Откуда</th></tr></thead><tbody>")
for n, rows in port.VOTES["directions"].items():
    f, h = votes_cells(rows)
    src = "<span class='tag'>черновик</span>" if n in DRAFT_DIRECTIONS else "ваша таблица"
    add(f"<tr><td class='num'>{n:02d}</td><td class='name'>{e(vocab.DIRECTIONS[n])}</td><td>{f}</td><td>{h}</td><td class='why'>{src}</td></tr>")
add("</tbody></table>")

add("<h3>Растения → миры</h3><table><thead><tr><th>Растение</th><th>Мир, 1</th><th>Мир, 0,5</th></tr></thead><tbody>")
for name, rows in port.VOTES["plants"].items():
    f, h = votes_cells(rows)
    add(f"<tr><td class='name'>{e(cap(name))}</td><td>{f}</td><td>{h}</td></tr>")
add("</tbody></table>")

add("<h3>Среда → миры</h3><p class='small'>Разновидности без голосов: "
    + e(", ".join(cap(k) for k, v in port.VOTES["env"].items() if not v)) + ".</p>"
    "<table><thead><tr><th>Разновидность</th><th>Мир, 1</th><th>Мир, 0,5</th></tr></thead><tbody>")
for key, rows in port.VOTES["env"].items():
    if rows:
        f, h = votes_cells(rows)
        add(f"<tr><td class='name'>{e(cap(key))}</td><td>{f}</td><td>{h}</td></tr>")
add("</tbody></table>")

cap_all = port.vote_capacity()
add("<h3>Максимум голосов мира</h3><p>Все его направления, два лучших полюса, все растения и две "
    "лучшие разновидности среды. По этому числу считается доля.</p><table><thead><tr><th>Мир</th>"
    "<th class='c'>Направления</th><th class='c'>Полюса</th><th class='c'>Растения</th><th class='c'>Среда</th><th class='c'>Всего</th></tr></thead><tbody>")
for w in sorted(port.WORLDS, key=lambda w: -cap_all[w]):
    d = sum(port._weight(v, w) for v in port.VOTES["directions"].values())
    p = sum(sorted((port._weight(v, w) for v in port.VOTES["poles"].values()), reverse=True)[:2])
    pl = sum(port._weight(v, w) for v in port.VOTES["plants"].values())
    en = sum(sorted((port._weight(v, w) for v in port.VOTES["env"].values()), reverse=True)[:2])
    add(f"<tr><td class='name'>{e(cap(w))}</td><td class='c'>{fmt_w(d)}</td><td class='c'>{fmt_w(p)}</td><td class='c'>{fmt_w(pl)}</td><td class='c'>{fmt_w(en)}</td><td class='c'><b>{fmt_w(cap_all[w])}</b></td></tr>")
add("</tbody></table>")

# Пример расчёта на одной анкете.
ex_hearts, ex_crosses = [2, 5], [10]
ex_q = {1: ["а", "в"], 2: ["д"], 4: ["г"], 5: ["б"], 6: ["г"]}
ex_plants = ["тёмный морозник", "ирис"]
ex_env = ["лес/хвойный"]
core, score = port.poles_core(ex_q)
ranking = port.world_by_answers(ex_hearts, core, ex_plants, ex_env, ex_crosses)
add("<h3>Пример расчёта</h3><div class='box'><p>Ответы: «Нравится» у Структурной классики и Природной "
    "непринуждённости, «Не моё» у Rock Feminine (остальные направления «Не моё» не трогаем, чтобы "
    "пример был коротким). Вопросы: 1 — живая и спокойная; 2 — спокойная, дорогая; 4 — уверенность; "
    "5 — прохладная и спокойная; 6 — элегантность. Растения «Нравится»: тёмный морозник («это тоже "
    "я»), ирис; протея с «хотела бы» в расчёт не идёт. Место: хвойный лес.</p>"
    f"<p>Полюса: {e(', '.join(f'{k} {v}' for k, v in score.items()))} → ядро: <b>{e(', '.join(core))}</b>.</p></div>")
add("<table><thead><tr><th>Мир</th><th class='c'>Голоса</th><th class='c'>Максимум</th><th class='c'>Доля</th></tr></thead><tbody>")
for i, (w, share, votes) in enumerate(ranking[:6]):
    mark = " <span class='tag'>кандидат</span>" if i < port.CANDIDATES else ""
    add(f"<tr><td class='name'>{e(cap(w))}{mark}</td><td class='c'>{fmt_w(votes)}</td><td class='c'>{fmt_w(cap_all[w])}</td><td class='c'>{str(share).replace('.', ',')}</td></tr>")
add("</tbody></table><p class='small'>Доля = голоса ÷ максимум (но не меньше чем ÷ 3). "
    "Три верхних мира уходят в ChatGPT, он выбирает ведущий по анфасу.</p></section>")

# ---- 6. подвиды, палитра, одежда --------------------------------------------------------------
add("<section><h2><span class='n'>6</span>Подвиды, палитра, правила одежды</h2>")
add("<h3>Подвиды</h3><p>У двух миров есть подвиды. Счёт по ответам: каждое совпадение из списка даёт "
    "балл; выше тот, у кого больше. Ничья: ChatGPT выбирает по анфасу и ответам.</p>"
    "<table><thead><tr><th>Мир</th><th>Подвид</th><th>Направления (❤️)</th><th>Растения (❤️)</th><th>Полюса</th><th>Среда</th><th>Атмосфера</th></tr></thead><tbody>")
for world, subs in port.SUBTYPES.items():
    first = True
    for name, rule in subs.items():
        dirs = []
        for n in rule["directions"]:
            t = e(vocab.DIRECTIONS[n])
            if DRAFT_SUBTYPES.get((world, name)) == n:
                t += " <span class='tag'>черновик</span>"
            dirs.append(t)
        add("<tr>"
            f"<td class='name'>{e(cap(world)) if first else ''}</td><td class='name'>{e(cap(name))}</td>"
            f"<td>{', '.join(dirs)}</td><td>{e(', '.join(cap(x) for x in rule['plants']))}</td>"
            f"<td>{e(', '.join(rule['poles']))}</td><td>{e(', '.join(cap(x) for x in rule['env']))}</td>"
            f"<td>{e(', '.join(cap(x) for x in rule['atmosphere']))}</td></tr>")
        first = False
add("</tbody></table>")

add("<h3>Палитра по драпингу</h3><table><thead><tr><th>Ответы 1–3</th><th>Температура</th><th>Металл</th><th>База палитры</th></tr></thead><tbody>")
for label, d in [
    ("серебро, чёрный освежает, роза и шалфей делают уставшей", {"q1": "silver", "q2": "fresh", "q3": "tired"}),
    ("золото, чёрный гасит, роза и шалфей гармонируют", {"q1": "gold", "q2": "dull", "q3": "fits"}),
    ("два ответа в одну сторону, третий «не знаю»", None),
    ("любое другое сочетание", {"q1": "silver", "q2": "dull", "q3": "unknown"}),
]:
    if d is None:
        add(f"<tr><td>{e(label)}</td><td colspan='3'>как у этой стороны</td></tr>")
        continue
    b = port.palette_base(d)
    add(f"<tr><td>{e(label)}</td><td>{e(b['temperature'])}</td><td>{e(b['metal'])}</td><td class='why'>{e(b['base'])}</td></tr>")
add("</tbody></table>")
add("<p>Вопрос 4 решает яркость акцентов: «Оживляет» — чистые яркие акценты до 30 % палитры; "
    "«Забивает» и «Не знаю» — только приглушённые. Рядом с портретом не ставятся цвета, которые ей не "
    "идут по драпингу: чёрный, если «гасит»; пыльная роза и шалфей, если «делает уставшей»; яркие "
    "чистые, если «забивает». Палитры паспортов — палитры стилей, не её: из них берутся только оттенки, "
    "которые подходят к её базе.</p>")

add("<h3>Вопрос 3: правила для одежды</h3><table><thead><tr><th>Ответ</th><th>Правило</th></tr></thead><tbody>"
    "<tr><td>Удобно и легко двигаться; Одежда не отвлекает от жизни</td><td>ничего жёсткого и суетного</td></tr>"
    "<tr><td>Подчёркивает фигуру</td><td>облегающее можно</td></tr>"
    "<tr><td>Что-то необычное</td><td>один необычный акцент</td></tr>"
    "<tr><td>Красиво даже без усилий</td><td>отдельного правила нет</td></tr></tbody></table>")
add("<h3>Вопрос 7: стоп-лист</h3><p>Отмеченное режет любой стиль, даже понравившийся.</p>"
    "<table><thead><tr><th>Ответ</th><th>Чего нет в коллаже</th></tr></thead><tbody>"
    "<tr><td>Слишком милой</td><td>бантов, рюшей, сахарной пастели, милых предметов</td></tr>"
    "<tr><td>Слишком строгой</td><td>жёсткого кроя и офисной строгости</td></tr>"
    "<tr><td>Слишком сексуальной</td><td>открытой и подчёркнуто телесной одежды</td></tr>"
    "<tr><td>Слишком правильно и скучно</td><td>безопасных предсказуемых сочетаний</td></tr>"
    "<tr><td>Слишком эксцентрично</td><td>театральных и экспериментальных форм</td></tr></tbody></table>")
add("<h3>Животные и растения в коллаже</h3><ul>"
    "<li>Животное «Это я» — главный символ, того типа, который она уточнила. Если отмечены два — то, "
    "о котором она написала больше; если поровну — ближе к ведущему миру. Никого не отметила и не "
    "назвала — животного в коллаже нет.</li>"
    "<li>Признак, который она узнаёт, задаёт кадр: взгляд — крупно глаза; линии или силуэт — чистый "
    "силуэт; движение — животное в движении; шерсть и перья — макро фактуры; поза — характерная поза; "
    "пропорции — всё тело в масштабе.</li>"
    "<li>Растение «Это тоже я» — в форме и оттенке карточки из анкеты. «Хочу такой образ» и «Хотела бы "
    "быть такой» — один малый фрагмент в тени.</li></ul></section>")

# ---- 7. ChatGPT --------------------------------------------------------------------------------
add(f"""
<section>
<h2><span class="n">7</span>Что уходит в ChatGPT</h2>
<p>Оператор скачивает пакет анкеты в CRM, вставляет текст в чат одним сообщением и прикладывает
картинки по порядку. Сам архив в чат не грузится: картинки внутри архива ChatGPT не видит.</p>
<table><thead><tr><th>Что</th><th>Куда</th></tr></thead><tbody>
<tr><td>Промпт (приложение) и данные анкеты: вопросы с вариантами, её ответы дословно с типами,
расчёт (полюса, три мира-кандидата с описаниями и подвидами, палитра)</td><td>текстом в сообщение</td></tr>
<tr><td>Паспорта направлений с «Нравится» полностью; с «Не моё» и комментарием коротко; описания трёх миров</td><td>текстом в сообщение</td></tr>
<tr><td>Анфас</td><td>первая картинка</td></tr>
<tr><td>Карточки: животные «Это я» (и тип кошки), растения «Это тоже я» и с «Нравится», одно животное
«Хочу», одно растение «Хотела бы»</td><td>картинками, всего не больше {pkg.MAX_ATTACHMENTS} вместе с анфасом</td></tr>
<tr><td>Доски направлений, отвергнутые карточки, картинки мест, её остальные фото, контакты</td><td>не уходят</td></tr>
</tbody></table>
<h3>Главные правила для ChatGPT</h3>
<ul>
<li><b>Мир</b> выбирается из трёх кандидатов по анфасу: какой из трёх лучше подходит к её окраске,
контрасту и чертам. По умолчанию первый по ответам, если лицо явно не ближе к другому. Второй мир —
другой из трёх или никакого.</li>
<li><b>Портрет не рисуется.</b> Генератор перерисовывает каждый пиксель, и лицо получится не её.
Поэтому ChatGPT оставляет ровную пустую ячейку: одна из двух крупных, вертикальная около 3:4,
примерно четверть кадра, в верхней половине. Оператор вклеивает туда анфас без ретуши.</li>
<li>Формат 2:3, 1024 × 1536; 8–10 ячеек вместе с портретной; разные масштабы: общий план,
предмет, макро. Это коллаж отдельных кадров, а не одна сцена.</li>
<li>Никакого текста в картинке и ни одного лица. Одежда — предметно, раскладкой или фигурой без лица.</li>
<li>Без шаблонов «женственность = розы и банты», «независимость = пантера и чёрная кожа» и т. п.:
любой такой элемент можно, только если он следует из её ответов.</li>
<li>Выдача: концепция в 3–5 предложений по-русски, под ней список фрагментов «что — из какого ответа»,
потом картинка.</li>
</ul>
</section>
""")

# ---- 8. паспорта -------------------------------------------------------------------------------
add("<section><h2><span class='n'>8</span>Паспорта 14 направлений</h2><p>Разделы 1–10 паспортов "
    "владельца. Эти же тексты получает ChatGPT для направлений, которые ей понравились.</p></section>")
for p in passports:
    sw = "".join(
        f"<span class='sw'><i style='background:{c['hex']}'></i>{e(c['name'])} <code>{c['hex']}</code></span>"
        for c in p["palette"]
    )
    rows = "".join(
        f"<tr><th>{k}</th><td>{v}</td></tr>"
        for k, v in [
            ("Ключевые слова", e(", ".join(p["keywords"]))),
            ("Настроение", e(p["mood"])),
            ("Обязательные признаки", e("; ".join(p["features"]))),
            ("Силуэты и пропорции", e(p["silhouettes"])),
            ("Характерные комплекты", e("; ".join(p["outfits"]))),
            ("Палитра", sw),
            ("Материалы", e(", ".join(p["materials"]))),
            ("Аксессуары", e(p["accessories"])),
            ("Среда и атмосфера", e(p["environment"])),
            ("Не путать", e(p["not_confuse"])),
        ]
    )
    f, h = votes_cells(port.VOTES["directions"][p["n"]])
    draft = " <span class='tag'>черновик</span>" if p["n"] in DRAFT_DIRECTIONS else ""
    add(f"<article class='passport'><div class='p-head'><span class='p-num'>{p['n']:02d}</span>"
        f"<div><h3>{e(p['title'])}</h3><div class='small'>{e(p['title_alt'])}</div></div></div>"
        f"<p class='lead'>{e(p['lead'])}</p><table class='kv'>{rows}"
        f"<tr><th>Голоса мирам</th><td>1: {f} · 0,5: {h}{draft}</td></tr></table></article>")

# ---- 9. черновое -------------------------------------------------------------------------------
add("""
<section class="keep">
<h2><span class="n">9</span>Черновое и вопросы к вам</h2>
<ol>
<li><b>Голоса шести новых направлений</b> (раздел 5, пометка «черновик»): Структурная классика,
Природная непринуждённость, Спортивный шик, Gorpcore / Outdoor, Streetwear, Креативный максимализм.
Подтвердить или поправить миры и веса.</li>
<li><b>Подвиды</b> (раздел 6): Природная непринуждённость добавлена в солнечную богему вместо
Французской небрежности, Структурная классика в регентство вместо Тихой роскоши. У готики новых
направлений нет, у сказки и вампа по два направления вместо трёх. Подтвердить или дополнить.</li>
<li><b>Рококо-богомол</b> после снятия Светлой сказки не получает голосов ни от одного направления.
Вернуть ему 0,5 у Нежной романтики (как в версии 2) или оставить?</li>
<li><b>Восемь оставшихся направлений</b> перенесены из вашей таблицы без изменений, но описания в
паспортах переписаны (у Y2K больше нет бельевых деталей и страз, у Итальянской женственности —
кружева). Держатся ли строки?</li>
<li><b>Вопрос 7 и направления.</b> В ранбуке стоп-лист резал направления по старым номерам. Для
коллажа это сейчас не нужно (раздел 6 режет по смыслу), но для будущего списка вещей нужна новая
таблица на номерах паспортов.</li>
</ol>
<div class="box"><p>Ответ можно вписать прямо в таблицы или прислать списком, например:
«Спортивный шик: утилитарный город 0,5, outdoor убрать».</p></div>
</section>
""")

# ---- приложение: промпт ------------------------------------------------------------------------


def md_inline(s: str) -> str:
    s = e(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s


def md_to_html(md: str) -> str:
    out, para, table = [], [], []
    lst: list[str] = []
    lst_tag = ""

    def flush() -> None:
        nonlocal para, table, lst, lst_tag
        if para:
            out.append("<p>" + md_inline(" ".join(para)) + "</p>")
            para = []
        if lst:
            out.append(f"<{lst_tag}>" + "".join(f"<li>{md_inline(x)}</li>" for x in lst) + f"</{lst_tag}>")
            lst, lst_tag = [], ""
        if table:
            rows = [r for r in table if not re.match(r"^\|[\s\-|]+\|$", r)]
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
            h = "".join(f"<th>{md_inline(c)}</th>" for c in cells[0])
            b = "".join("<tr>" + "".join(f"<td>{md_inline(c)}</td>" for c in r) + "</tr>" for r in cells[1:])
            out.append(f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>")
            table = []

    for line in md.split("\n"):
        s = line.rstrip()
        if not s:
            flush()
            continue
        if s.startswith("|"):
            if para or lst:
                flush()
            table.append(s)
            continue
        if table:
            flush()
        if s == "---":
            flush()
            out.append("<hr>")
        elif m := re.match(r"^(#{1,4}) (.*)$", s):
            flush()
            lvl = min(len(m.group(1)) + 2, 6)
            out.append(f"<h{lvl}>{md_inline(m.group(2))}</h{lvl}>")
        elif m := re.match(r"^- (.*)$", s):
            if lst_tag != "ul":
                flush()
                lst_tag = "ul"
            lst.append(m.group(1))
        elif m := re.match(r"^\d+\. (.*)$", s):
            if lst_tag != "ol":
                flush()
                lst_tag = "ol"
            lst.append(m.group(1))
        elif lst and s.startswith("  "):
            lst[-1] += " " + s.strip()
        else:
            if lst:
                flush()
            para.append(s)
    flush()
    return "\n".join(out)


prompt = (REPO / "backend/assets/moodboard/prompt-en.md").read_text(encoding="utf-8")
add("<section class='appendix'><h2><span class='n'>П</span>Приложение: промпт для ChatGPT</h2>"
    "<p class='small'>Рабочая версия из пакета, на английском. В конце вместо плейсхолдера в пакете "
    "стоят данные конкретного человека.</p>" + md_to_html(prompt) + "</section>")

CSS = (Path(__file__).parent / "style.css").read_text(encoding="utf-8")
OUT.write_text(
    "<!doctype html><html lang='ru'><head><meta charset='utf-8'><title>Мудборд целиком</title>"
    f"<style>{CSS}</style></head><body>" + "\n".join(parts) + "</body></html>",
    encoding="utf-8",
)
print("ok", OUT)
