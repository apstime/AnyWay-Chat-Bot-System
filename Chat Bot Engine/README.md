# AnyWay Chat Bot System — движок .awbs

Движок получает от мессенджера JSON-запрос (id, бот, пользователь, текст, файлы,
state) и возвращает JSON-ответ с тем же `id`, эхом id пользователя `user`, списком
действий (текст, файл, кнопка) и обновлённым `state`. `user` — числовой id
пользователя мессенджера (порядковый номер регистрации, например `42`); движок
возвращает его в ответе в том же виде (числом или строкой), в каком получил.

Данные пользователей движок хранит в папке `Chat Bot Engine\users\<id бота>\<id пользователя>\`:
`data.json` — постоянные данные пользователя с этим ботом (`vars`, `data`, `messages`,
`created_at`, `updated_at`), `times.json` — временные данные сценария (`frames`, `pending` —
позиция выполнения и ожидание ответа на `ask`), `assets\` — файлы пользователя. Оба файла
обновляются после каждой команды и подхватываются при следующей команде того же пользователя;
поле `state` в запросе необязательно (если передано — используется вместо сохранённого состояния
и сохраняется).

## Хранилище пользователей: папка users

```
Chat Bot Engine/
└── users/
    └── official test/          # папка бота (создаётся при установке и при первом обращении)
        ├── 136/                # папка пользователя (id = номер регистрации)
        │   ├── data.json       # постоянные данные пользователя: vars, data, messages, даты
        │   ├── times.json      # временные данные сценария: frames, pending
        │   ├── donations.json  # записи донатов (donations) и уведомлений sparks (notifications)
        │   └── assets/         # файлы, загруженные пользователем
        └── 8479/ ...
```

- `users\<id бота>\` создаётся автоматически при установке бота и при первом сообщении боту.
- `users\<id бота>\<user>\` создаётся при первом сообщении пользователя; id санитизируется
  (нельзя выйти за пределы `users`).
- `data.json`: `user`, `bot`, `messages` (число сообщений), `vars`, `data`, `created_at`, `updated_at`.
  `vars` — глобальные переменные пользователя для этого бота (общие для всех сценариев:
  `set`, `ask`, `http` пишут сюда); `data` — то, что передано через `goto ... data { ... }`.
- `times.json`: `user`, `bot`, `frames` (позиция выполнения сценария), `pending` (ожидание
  ответа на `ask`), `updated_at`. Старые `frames`/`pending` из `data.json` при первом
  обращении переносятся в `times.json`.
- `donations.json`: `user`, `bot`, `donations` (записи донатов: `button`, `name`, `amount`,
  `user`, `creator`, `bot`, `time`) и `notifications` (уведомления по `sparks`).
- `assets\`: сюда копируются файлы из `files` запроса и файлы, сохранённые `http ... save`
  (в ответе запроса появляется поле `asset` — путь в `assets` пользователя).
- Плейсхолдеры сценария: `{user_dir.assets}` и `{user_assets}` — путь к `assets\` пользователя,
  `{user_dir.dir}` — его папка, `{user_files}` — список сохранённых файлов.
- Сброс данных пользователя — удалить `users\<id бота>\<user>\` (или через `Engine.reset_user`).

## Запуск

Достаточно скопировать папку `Chat Bot Engine`, создать JSON-файл команды
(`id`, `bot`, `user`, `text`) и выполнить `py main.py command.json`
(подробно — инструкция 05 «Подключение движка на сервере»).

```powershell
py main.py command.json              # ответ в stdout
py main.py command.json answer.json  # ответ в файл
py main.py < command.json > response.json
py main.py --bot "official test" --user 42 --text "/start"
py main.py --install https://github.com/<owner>/<repo>   # бот по ссылке GitHub
py main.py --list-bots
py ..\test\test\smoke.py   # автотесты движка (папка test/test рядом с test/app)
```

## Подключение бота по ссылке GitHub

Для работы достаточно ссылки на GitHub-репозиторий бота: движок скачивает
архив репозитория и кладёт бота в `bots/work/<id бота>/`, а ссылку сохраняет в
`bots/importers/<id бота>.txt`. Если папки бота нет, но файл
`bots/importers/<id бота>.txt` со ссылкой есть, реестр скачает бота сам при
первом обращении. Требование к репозиторию: `profile/id.txt` в корне; ветка
`main` (иначе `master` или `/tree/<ветка>` в ссылке).

Папка `Chat Bot Engine\bots`:

- `work/` — импортированные боты, которые уже работают (их и запускает движок);
- `importers/` — txt-файлы со ссылками на GitHub-репозитории ботов (`<id бота>.txt`);
- `blocked/` — заблокированные боты, требуют модерации (движок их не запускает).

## Контракт

Вход:

```json
{"id": "msg_817", "bot": "official test", "user": 42, "text": "/start", "files": [], "state": null}
```

`state` — необязательное поле: состояние сценария из прошлого ответа. Если его нет,
движок берёт сохранённое состояние из `users\<id бота>\<user>\` (`data.json` + `times.json`;
первая команда — сценарий с начала). Если передано — используется оно и затем сохраняется.

Выход:

```json
{
  "id": "msg_817",
  "user": 42,
  "actions": [
    {"type": "text", "text": "Привет, 42! ..."},
    {"type": "file", "path": "D:/.../hello.txt", "rel": "Scenes/start/assets/hello.txt"},
    {"type": "button", "id": "hello", "name": "Привет", "kind": "goto", "scene": "Привет"},
    {"type": "button", "id": "disk", "name": "Перейти", "kind": "opensite", "url": "https://disk.yandex.ru/"}
  ],
  "state": {"vars": {"visitor": 42}, "data": {}, "frames": [], "pending": null}
}
```

При ошибке добавляется поле `"error": "..."` (действия и состояние, полученные
до ошибки, остаются). Ответ на `ask` в следующей команде подхватывается из `times.json`
(или из переданного `state.pending`); чтобы сбросить диалог, удалите `users\<id бота>\<user>\`.

## Структура

```
Chat Bot Engine/
├── main.py            # CLI и JSON-контракт
├── engine/
│   ├── parser.py      # токенайзер и парсер .awbs
│   ├── interpreter.py # исполнитель: переменные, send, ask, if, goto, http, stop
│   ├── registry.py    # боты: profile/, Scenes/, Mini app/, creator.txt
│   ├── session.py     # форма state сценария
│   ├── users.py       # хранилище users\<бот>\<user>\: data.json, times.json, donations.json, assets
│   ├── worker.py      # Python-воркеры бота: worker\main.py, песочница (без записи файлов)
│   ├── moderation.py  # проверка worker/donate и verified-developer.json
│   ├── net.py         # http get/post, единственное место с сетью
│   ├── installer.py   # установка бота по ссылке GitHub (--install), блокировка в bots\blocked
│   └── app.py         # Engine.process(request) -> response, сохранение данных и notify
├── moderator.exe      # модератор: список bots\blocked и кнопка «Разблокировать»
├── updater.exe        # запускает updater.py: раз в минуту проверяет изменения репозиториев ботов
├── updater.py         # CLI проверки обновлений (--interval, --once, --quiet, --root)
├── verified-developer.json  # список creator-id, которым можно worker/donate без блокировки
├── bots/
│   ├── work/official test/            # работающие боты
│   ├── importers/official test.txt    # ссылка на GitHub-репозиторий бота
│   └── blocked/                       # заблокированные (не запускаются)
└── users/
    └── official test/                 # папка бота; внутри <user>/data.json, times.json, donations.json, assets/
```

Тесты лежат рядом с редактором: `test\app\` — редактор (тестовый чат), `test\test\` — `smoke.py` (движок) и `smoke_test.py` (редактор), `test\recordings\` — записи экрана.

## Язык .awbs

```
Use.ChatBot
option trigger = "/start"

lib_
{
    button("tp")_
    {
        name("Перейти")
        type(opensite)
        url("https://disk.yandex.ru/")
    }
}

set visitor = user
send "Привет, {visitor}!" with button("tp")
send_file "assets/hello.txt"
ask "Как тебя зовут?" -> name
if name == "Админ" { send "О, босс" } else { send "Привет, {name}!" }
goto "start" data { name: name }
http get "https://example.com/api" -> resp
send "Статус: {resp.status}"
stop
```

Плейсхолдеры в строках: `{user}`, `{text}`, `{id}`, `{bot}`, `{bot.mini_app}`,
`{vars.x}`, `{data.x}`, `{resp.status}`, `{resp.body}`, `{resp.ok}`,
`{resp.json.name}`, `{resp.json.items.0.id}`, `{resp.headers.x-api}`, `{resp.file}`.
`state` хранит `vars`, `data`, позицию выполнения и ожидание ответа на `ask`.

Выражения и переменные: числа (целые и дробные), строки, переменные, списки
`[1, 2]`, словари `{ key: value }`, скобки, `+ - * / %`, логика `and or not`,
сравнения `contains in`, составные присваивания `set x += 3`. Встроенные функции:
`len upper lower trim replace split join substr get append keys values number text
json tojson round min max random now`. Доступ к элементам через точку:
`{obj.nested.c.1}`, `obj.nested.c.1`.

Интернет: `http get|post|put|patch|delete "<url>" [json <выражение>] [body <выражение>]
[headers { ... }] [timeout <секунды>] [save "<путь>"] -> resp`. У `resp` поля
`ok, status, body, json, headers, error, url` (+ `file, rel` при `save`).

Донат, спарки, воркер: кнопка `type(donate)` с `amount(10)` при нажатии даёт действие
`donate` (пользователь, создатель из `creator.txt`, сумма) и запись в `donations.json`;
команда `sparks 10` даёт действие `sparks`; `worker "<выражение>" -> имя` вызывает
`worker\main.py` (`run(value)`), воркер получает одно значение и возвращает результат,
сеть разрешена, файлы — только чтение своей папки, запись и subprocess запрещены.

Расширения: `scenes/` (папка сценария), триггер берётся из `option trigger`
или имени папки; `/start` ↔ `start` считаются одной командой. На Windows папку
`/start` создать нельзя, поэтому используется `option trigger = "/start"`.
Полное описание — инструкция 02 «Язык сценариев .awbs».

## Сценарий-заглушка `***random`

Если в `Scenes` бота есть сценарий с триггером `***random` (`option trigger` или
имя папки), движок запускает его для любого сообщения, под которое не подошёл
ни один другой сценарий. Внутри доступны `{text}` — текст сообщения — и
`{message.fallback}` (1, если сценарий вызван как заглушка). На Windows папку с
`*` создать нельзя: используйте папку `random` с
`option trigger = "***random"`. Сообщение, равное `***random`, тоже уходит в
этот сценарий. Если сценария `***random` нет, неизвестная команда возвращает
error «сценарий для команды ... не найден».

## Донат, спарки, воркеры и модерация

- `type(donate)` + `amount(10)` в `lib_` — кнопка доната. При нажатии (мессенджер шлёт
  `id` кнопки) движок возвращает серверу действие `{"type":"donate","amount":10,...}` и
  пишет запись в `users\<бот>\<user>\donations.json` (`donations`), в ответе — `notify`.
  Свойство `описание("...")` (или `description`) добавляет текст к кнопке и запросу.
  Перед отправкой `id` мессенджер показывает окно подтверждения с описанием и суммой
  (в редакторе `test` — окно «Оплатить 10?» с текстом описания; в консоли — запрос y/n),
  и отправляет `id` только после подтверждения.
- `type(description)` (синонимы `type(описание)`, `type(desc)`, `type(confirm)`) — кнопка-описание:
  свойства `name`, `описание`/`description` (текст окна), `confirm` («Подтвердить»), `cancel`
  («Отмена»), `scene` (команда после подтверждения). При нажатии движок отвечает действием
  `{"type":"confirm","button":"...","description":"...","confirm":"...","cancel":"...","scene":"..."}`;
  после подтверждения мессенджер отправляет `scene` как сообщение.
- `sparks 10` в сценарии — действие `{"type":"sparks","amount":10,...}` и запись в
  `donations.json` (`notifications`), в ответе — `notify`.
- Воркер бота — папка `worker\` (точка входа `worker\main.py`, можно несколько `.py`).
  В `main.py` функция `run(value)` получает одно значение и возвращает результат;
  песочница: сеть можно, писать файлы и читать вне папки воркера нельзя,
  `subprocess`/`os.system`/`ctypes` запрещены, таймаут 20 с.
- При импорте бот с воркером или донат-кнопкой (`type(donate)`/`type(донат)`) попадает в
  `bots\blocked` и не запускается; разблокировка — `moderator.exe` (список blocked и
  кнопка «Разблокировать» → переносит в `bots\work`). Разработчики из
  `verified-developer.json` (`{"developers": ["creator_001"]}` — id из `creator.txt`)
  публикуются без блокировки.

## Автообновления: updater.exe

Боты устанавливаются из GitHub zip-архивом (git и папки `.git` в движке не используются). `updater.exe` (или `py updater.py`) запускает процесс, который раз в минуту обходит `bots\importers\*.txt`, скачивает архив репозитория, сравнивает sha256 содержимого с прошлым (`updater.json` рядом с движком) и при изменении переустанавливает бота (в `bots\work` или `bots\blocked` — по правилам модерации и `verified-developer.json`). Флаги: `--interval 60`, `--once`, `--quiet`, `--root <папка движка>`.

## Редактор (тестовый чат) и тесты: папка test

- `test\app\start_test.bat` или `py test\app\test_client.py` — GUI на tkinter (редактор): чат, кнопки, файлы, Mini app, вложения.
- `py test\app\console_client.py` — консольный клиент (`/help` — список команд, `/start` уходит боту).
- `test\test\smoke_test.py` — автотесты редактора (ядро, консоль, GUI).
- `test\test\smoke.py` — автотесты движка.
- `test\recordings\` — записи экрана.

Редактор работает с хранилищем движка (`users\<id бота>\<user>\`): кнопка «Сбросить сессию» очищает данные пользователя через `Engine.reset_user`. Тесты редактора используют временную копию движка и реальные `users` не трогают.
