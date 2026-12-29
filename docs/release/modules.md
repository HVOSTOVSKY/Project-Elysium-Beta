# Проверка модулей публичной сборки

## Срез 212 · Навыки

В [каталоге](../../bundled_skills) присутствуют 47 руководств разработчика и дополнительный навык публичной партии `gm-campaign`. В русском профиле 48 навыков, из них 41 доступен для автоматического подбора. В английском, японском и китайском профилях доступны 43 навыка, из них 36 для автоматического подбора. Семь черновиков открываются вручную. [Примеры и обновление](../skills.ru.md).

## Срез 146 · Linux

В каталоге 51 модуль. [Студия 3D](../../modules/studio/mesh3d/plugin.toml) устанавливается по выбору. Восемь файлов Python из исходного модуля включены в архив. Студия использует локальный интерфейс Workstation и административный маршрут `/api/mesh3d`. Отдельных инструментов в чате нет. Условия запуска и выбор движка описаны в [руководстве](../guide.ru.md#mesh3d).

## Срез 115 · Linux

В стандартном профиле с веб-клиентом загрузились 29 модулей и зарегистрировались 112 инструментов. Ещё семь модулей установлены и выключены до явного выбора. В отдельном профиле с GM и Telegram загрузился 31 модуль, зарегистрировался 171 инструмент. Из них 49 относятся к GM и 10 к Telegram.

Для проверки поставки установили все 50 ZIP напрямую в отдельный профиль без подключения к внешним сервисам. 47 модулей загрузились и зарегистрировали 263 инструмента. Аватару потребовался Blender, GameSmith не нашёл среду Steam, а прежний HTTP-клиент Imagine не смог подключиться к ComfyUI. При обычном выборе Imagine установщик использует `imagegen` и `comfyui`. Результат HTTP-клиента относится к `--external-comfy`.

В первых четырёх числовых столбцах показаны файлы и объявления из [статической сверки](parity.json). Следующие два столбца показывают число зарегистрированных инструментов у каждого модуля в стандартном профиле и в проверке всех ZIP. Прочерк означает, что модуль не был выбран. «Выкл.» обозначает отключённый модуль, «Ошибка» означает сбой загрузки. Ноль соответствует успешно загруженному модулю без собственных инструментов в этом профиле. В последнем столбце указано число инструментов, у которых изменились параметры.

[Сценарии приёмки](full-port.md) · [Проверка установки](runtime-audit.md#gm-115)

| Модуль | Python в исходнике | Python в сборке | Инструменты в исходнике | Инструменты в сборке | Стандартный профиль | Все ZIP | Изменены параметры |
|---|---:|---:|---:|---:|---:|---:|---:|
| [abilities](../../modules/agent/abilities/plugin.toml) | 1 | 1 | 1 | 1 | 1 | 1 | 0 |
| [affect](../../modules/companion/affect/plugin.toml) | 2 | 3 | 1 | 1 | 1 | 1 | 0 |
| [avatar](../../plugins/avatar/plugin.toml) | 0 | 2 | 0 | 1 | — | Ошибка | 0 |
| [briefing](../../modules/agent/briefing/plugin.toml) | 1 | 1 | 1 | 1 | 1 | 1 | 0 |
| [codemap](../../modules/development/codemap/plugin.toml) | 3 | 3 | 4 | 4 | 4 | 4 | 0 |
| [comfyui](../../modules/studio/comfyui/plugin.toml) | 1 | 1 | 4 | 4 | — | 4 | 0 |
| [daily](../../modules/agent/daily/plugin.toml) | 1 | 1 | 5 | 5 | 5 | 5 | 0 |
| [design](../../modules/studio/design/plugin.toml) | 11 | 11 | 6 | 6 | — | 6 | 0 |
| [desktop](../../modules/integrations/desktop/plugin.toml) | 8 | 8 | 22 | 22 | Выкл. | 22 | 0 |
| [engine](../../modules/diagnostics/engine/plugin.toml) | 7 | 7 | 2 | 2 | 2 | 2 | 0 |
| [fs](../../modules/development/fs/plugin.toml) | 1 | 1 | 5 | 5 | Выкл. | 5 | 0 |
| [gamesmith](../../plugins/gamesmith/plugin.toml) | 0 | 5 | 0 | 1 | — | Ошибка | 0 |
| [git](../../modules/development/git/plugin.toml) | 1 | 1 | 5 | 5 | Выкл. | 5 | 0 |
| [gm](../../plugins/gm/plugin.toml) | 485 | 72 | 42 | 49 | — | 49 | 41 |
| [goals](../../modules/agent/goals/plugin.toml) | 8 | 8 | 10 | 10 | 10 | 10 | 0 |
| [governor](../../modules/diagnostics/governor/plugin.toml) | 1 | 1 | 1 | 1 | 1 | 1 | 0 |
| [habits](../../modules/memory/habits/plugin.toml) | 1 | 2 | 4 | 4 | 4 | 4 | 0 |
| [imagegen](../../modules/studio/imagegen/plugin.toml) | 39 | 39 | 7 | 7 | — | 7 | 0 |
| [imagine](../../plugins/imagine/plugin.toml) | 0 | 1 | 0 | 2 | — | Ошибка | 0 |
| [local_web](../../modules/communications/local_web/plugin.toml) | 34 | 35 | 0 | 0 | 0 | 0 | 0 |
| [logwatch](../../modules/diagnostics/logwatch/plugin.toml) | 2 | 2 | 2 | 2 | 2 | 2 | 0 |
| [mcp](../../modules/development/mcp/plugin.toml) | 1 | 1 | 0 | 0 | Выкл. | 0 | 0 |
| [memory](../../modules/agent/memory/plugin.toml) | 19 | 21 | 25 | 25 | 25 | 25 | 0 |
| [miniapp](../../modules/communications/miniapp/plugin.toml) | 3 | 3 | 0 | 0 | — | 0 | 0 |
| [models](../../plugins/models/plugin.toml) | 1 | 1 | 3 | 4 | 4 | 4 | 0 |
| [music](../../modules/studio/music/plugin.toml) | 29 | 30 | 16 | 16 | — | 16 | 0 |
| [pulse](../../modules/agent/pulse/plugin.toml) | 1 | 1 | 1 | 1 | 1 | 1 | 0 |
| [research](../../modules/integrations/research/plugin.toml) | 1 | 1 | 7 | 7 | 7 | 7 | 0 |
| [router](../../plugins/router/plugin.toml) | 3 | 4 | 3 | 4 | 4 | 4 | 0 |
| [rss](../../modules/integrations/rss/plugin.toml) | 2 | 2 | 1 | 1 | 1 | 1 | 0 |
| [sandbox](../../modules/development/sandbox/plugin.toml) | 4 | 4 | 8 | 8 | Выкл. | 8 | 0 |
| [scheduler](../../modules/agent/scheduler/plugin.toml) | 1 | 1 | 5 | 5 | 5 | 5 | 0 |
| [selfdev](../../modules/development/selfdev/plugin.toml) | 8 | 8 | 8 | 8 | Выкл. | 8 | 0 |
| [shell](../../modules/development/shell/plugin.toml) | 1 | 1 | 4 | 4 | Выкл. | 4 | 0 |
| [sims](../../modules/agent/sims/plugin.toml) | 1 | 1 | 2 | 2 | 2 | 2 | 0 |
| [skills](../../modules/agent/skills/plugin.toml) | 6 | 6 | 7 | 7 | 7 | 7 | 0 |
| [stt](../../plugins/stt/plugin.toml) | 3 | 3 | 1 | 1 | — | 1 | 0 |
| [studios](../../modules/studio/studios/plugin.toml) | 3 | 3 | 4 | 4 | — | 4 | 0 |
| [telegram](../../modules/communications/telegram/plugin.toml) | 32 | 35 | 10 | 10 | — | 10 | 0 |
| [tom](../../modules/companion/tom/plugin.toml) | 1 | 2 | 1 | 1 | 1 | 1 | 0 |
| [toolbox](../../modules/agent/toolbox/plugin.toml) | 1 | 1 | 1 | 1 | 0 | 0 | 0 |
| [trace](../../modules/diagnostics/trace/plugin.toml) | 1 | 1 | 2 | 2 | 2 | 2 | 0 |
| [traits](../../modules/companion/traits/plugin.toml) | 3 | 3 | 3 | 3 | 3 | 3 | 0 |
| [tts](../../plugins/tts/plugin.toml) | 5 | 7 | 1 | 1 | — | 1 | 0 |
| [verify](../../plugins/verify/plugin.toml) | 9 | 11 | 4 | 4 | 4 | 4 | 0 |
| [video](../../modules/studio/video/plugin.toml) | 12 | 12 | 0 | 1 | — | 1 | 0 |
| [voice](../../modules/communications/voice/plugin.toml) | 1 | 1 | 1 | 1 | 1 | 1 | 0 |
| [watchdog](../../modules/diagnostics/watchdog/plugin.toml) | 2 | 3 | 1 | 1 | 1 | 1 | 0 |
| [web](../../modules/integrations/web/plugin.toml) | 3 | 3 | 4 | 4 | 4 | 4 | 0 |
| [will](../../plugins/will/plugin.toml) | 13 | 15 | 1 | 5 | 9 | 9 | 0 |

## За пределами плагинов

Все 56 относительных путей ядра обнаружены. В папках исходного клиента найдено 240 файлов Rust, Slint и таблиц. Проверены пути и совпадение содержимого десяти таблиц. Сравнение исходного кода по хешу для остальных файлов не является критерием совместимости.

Актуальная разбивка по языкам и статусам навыков приведена в начале документа.

[GameSmith](../gamesmith.md) теперь включён в архив модуля с исходниками приложения, интерфейсом Qt и лицензией. В таблице выше учитывается только код плагина. Для отдельного приложения, ядра и плагинов добавлена [сверка определений](parity.json) в разделе `python_surfaces`. Определение сопоставляется по пути, классу и имени функции. Для сравнения тела используется дерево синтаксиса Python. Переезд кода и разрешённая замена реализации тоже дают расхождения. Эти числа нельзя считать процентом готовности.

## Изменённые вызовы GM

[Таблица миграции и проверки](gm-calls.md)

Состояние изолируется по собеседнику и идентификатору партии. Старый вызов без идентификатора нельзя автоматически направлять в последнюю партию. Кроме этого, изменилось назначение некоторых операций. Например, в открытой версии `gm_create` создаёт мир, а `gm_hero` добавляет героя в выбранную партию. Для каждого вызова требуется проверка со старыми аргументами и проверка итогового состояния в базе.

`gm_attack`, `gm_backstory`, `gm_body`, `gm_bonuses`, `gm_check`, `gm_clock`, `gm_combat`, `gm_combat_end`, `gm_craft`, `gm_create`, `gm_damage`, `gm_death_save`, `gm_enemies`, `gm_enemies_clear`, `gm_enemy`, `gm_form`, `gm_freeplay`, `gm_hero`, `gm_item`, `gm_look`, `gm_mode`, `gm_note`, `gm_npc`, `gm_npcs`, `gm_party`, `gm_place`, `gm_places`, `gm_portrait`, `gm_resources`, `gm_revive`, `gm_scene`, `gm_sheet`, `gm_sheet_show`, `gm_skill`, `gm_thing`, `gm_things`, `gm_title`, `gm_traits`, `gm_turn`, `gm_use`, `gm_wear`.

Скрипт [compare_public.py](../../tools/compare_public.py) сохраняет [отчёт](parity.json) с отдельными числами для рабочей установки. Строгая проверка возвращает ненулевой код при расхождении параметров, состава приложений, исходных навыков и путей определений. Отдельно проверяются определения функций без декораторов. Оценка поведения и качества требует сценариев приёмки.

### Инструмент поиска

В строке `toolbox` ноль означает, что общая команда `tool_search` зарегистрирована за `router`. В стандартной сборке она вызывает поиск из `toolbox`. При отдельной установке модуля он регистрирует команду сам. В сравнении по именам для него отмечено одно расхождение. Прежний расчёт близости для каждого кандидата по отдельности заменён одним запросом по списку разрешённых инструментов при отсутствии совпадений по тексту. Проверки обеих конфигураций находятся в [тестах поиска](../../tests/modules/test_tool_discovery.py).
