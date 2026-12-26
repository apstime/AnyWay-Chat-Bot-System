# Результаты тестирования official test — 26.12.2026

Фиксирую по мере тестирования (пользователь tester, бот official test, состояние в `Chat Bot Engine\users\official test\tester\`).

## Наблюдения 21:00

- Тестовое окно редактора запущено (pid 21224), бот выбран Official Test, пользователь tester.
- `data.json`: 16 сообщений, `vars.name = "Даун"`, `vars.visitor = "tester"`, `vars.last = "Даун"`, `vars.bonus = 15`, `vars.choice = "друг Даун"`; `data.name = "Даун"`.
- `times.json`: сценарий «Привет» на `idx: 1`, `pending.var = "name"` — бот ждёт ответ на вопрос «Как тебя зовут?».
- `donations.json`: донатов 0; уведомлений sparks 1 (15, creator_001, 20:41).
- Ранее тестировались: «Привет»/ввод имени, `/start`, `/sparks` (15 спарков), «название» (воркер).

## Наблюдения 21:01–21:02

- `data.json`: 27 сообщений (было 16). `vars`: `visitor="tester"`, `name="/start"`, `last="/start"`, `bonus=15`, `choice="друг Apstime"`, `wres="ok: {\"pong\": true, \"message\": \"сервер ответил: pong\", \"name\": \"Аня\"}"`; `data.name="/start"`.
- `times.json`: `frames=[]`, `pending=null`.
- `donations.json`: `donations=[]`; `notifications`: 3 записи sparks по 15 (creator_001, времена 1798306903, 1798308075, 1798308088).
- Воркер «название» отработал при запущенном `worker/server_demo.py` (в `wres` ответ pong/Аня).
- Наблюдение: ответом на вопрос «Как тебя зовут?» введено «/start» — движок записал это как имя (ask имеет приоритет над командами, пока ждёт ответ). Так задумано сейчас; при желании можно поменять.

## Тест оплаты боту — test\test\test_donate.py (25 проверок, все ok)

- Копия official test во временной папке, `Engine(tmp)`.
- `/start` → кнопка «Оплатить»: `id=pay`, `kind=donate`, `amount=10`, `description="Поблагодарить автора"`, `name="Оплатить"`.
- Нажатие `pay` → действие `donate`: `button/id=pay`, `name="Оплатить"`, `kind=donate`, `amount=10`, `description`, `user=42`, `bot="official test"`, `creator="creator_001"` (из `creator.txt`), `time` (int).
- `notify` в ответе совпадает с запросом (type donate, amount 10, creator, user).
- `users\official test\42\donations.json`: запись в `donations` (type, button, name, amount, user, creator, bot, time); `notifications` не тронуты; `data.json` — `messages=2`.
- Повторное нажатие добавляет второй донат, первый сохраняется.
- `reset_user` очищает `donations` и `notifications`.
- Через редактор (`TestCore`): кнопка donate видна, `button_command` → `pay`, нажатие даёт `donate`, запись в `donations.json` (user "7").
- Обычная кнопка «Привет» (`goto` → сценарий «Привет», по `scene`) не создаёт донат (user "9").
- Вторая часть: кириллический `type(донат)` работает (`kind` нормализуется в `donate`, `amount=25`); без `amount` — сумма 0; обе записи в `donations.json`.

## Исправлено по итогам теста

1. `users.py`: при создании/чтении `donations.json` не было ключа `notifications: []` — добавлен в `ensure()` и `_read_donations()`.
2. `interpreter.py` (`build_object`): `type(донат)` оставлял `kind="донат"` — теперь нормализуется в `"donate"` (как `описание` → `description`).
3. Сам тест: обычная кнопка нажимается по `scene` (как в редакторе), а не по id.

## Окно подтверждения доната — исправление

- Причина: окно подтверждения (`ConfirmDialog`/`ask_confirm`) было только для кнопок `type(description)` (действие `confirm`). Кнопка `type(donate)` при нажатии в редакторе сразу отправляла `id` кнопки (движок возвращал `donate` и писал запись) — окна не было, в чат печаталась строка `[донат] 10 — Оплатить`.
- Исправлено:
  - `test\app\test_client.py` (`_press_button`): при нажатии кнопки `kind == "donate"` открывается окно `ConfirmDialog` с описанием и суммой («Поблагодарить автора\n\nОплатить 10?», кнопки «Оплатить»/«Отмена»); `id` уходит в движок только после подтверждения, при отказе ничего не отправляется и не записывается.
  - `test\app\console_client.py` (`press`): для `kind == "donate"` запрос `y/n` с названием, описанием и суммой; отправка только при `y/yes/д/да`, иначе «Оплата отменена».
- Тесты: `test\test\smoke_test.py` — добавлены проверки в консоли (отказ, запрос с описанием и суммой, подтверждение, одна запись в `donations.json`) и в GUI (отказ без отправки, текст окна, подтверждение, одна запись) — всего 34 ok.
- Документация: обновлены `README.md`, инструкции 02 и 04 (описание окна подтверждения доната, ручная проверка), пересобраны и скопированы в `Инструкции`.

## Все тесты после правок

- `test\test\smoke.py` — 167 ok, 0 fail
- `test\test\smoke_test.py` — 34 ok, 0 fail
- `test\test\test_full_pipeline.py` — 26 ok, 0 fail
- `test\test\test_updater.py` — 11 ok, 0 fail
- `test\test\test_donate.py` — 25 ok, 0 fail
