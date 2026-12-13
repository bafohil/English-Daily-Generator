# Инструкции для агентов

Проект: конвейер коротких видеоуроков английского (одно письмо — один выпуск), сначала доводится эталон A. Документы и журнал проекта — на русском.

## Начать сессию

1. Прочитать: `docs/PROJECT_STATE.md`, свежие записи `CHANGELOG.md`, `README.md`, `TECHNICAL_PLAN.md`, `ROADMAP.md`, `docs/PIPELINE.md`, `docs/LESSON_A_REFERENCE.md`, `lessons/lesson_001_A.json`. Перед работой с Piper — ещё `docs/VOICE_MODELS.md`.
2. Не верить чату/памяти и не верить документам вслепую: сверить ветку, SHA `main`, открытые PR и последние запуски Actions. `PROJECT_STATE.md`/`PIPELINE.md` уже отставали от merge'ей — при расхождении правы git-история, workflow-файлы и код.
3. Работа — только в отдельной ветке от актуального `main`. PR сливает владелец; агент не мержит и не закрывает чужие PR.

## Журнал и передача контекста (обязательно, в том же PR)

- Первым отдельным коммитом ветки, до любых других правок: запись «Начало работы» сверху `CHANGELOG.md` (дата, цель, планируемые файлы, блокеры).
- В конце: запись «Результат работы» сверху (сделано, изменённые файлы, фактически запущенные проверки и их результат, что не сделано, следующий конкретный шаг). Старые записи не переписывать; новые — сверху.
- В каждом PR обновлять `docs/PROJECT_STATE.md` (последний merge, ветка/PR, подтверждённые CI, блокеры, точный следующий шаг).
- Различать «реализовано / проверено / запланировано / заблокировано». Не писать, что видео собрано, озвучка прослушана или Telegram работает, если это не подтверждено реальным запуском.

## Жёсткие ограничения

- Утверждённый стек: GitHub + GitHub Actions + Python + FFmpeg + Piper TTS + Telegram Bot API. Молча не менять; если стек мешает — описать проблему владельцу.
- Никаких платных API/подписок/обязательных облаков и коммерческих внешних сервисов текста, картинок, голоса, видео.
- Владелец ничего не устанавливает и не запускает локально: все пользовательские шаги — в GitHub Actions (этим «локальный Piper» отличается от облачного TTS). Не предлагай владельцу локальные команды; тесты гоняются через CI/PR.
- Агент на телефоне тоже не устанавливает локально тяжёлые зависимости (Piper, модели голосов, FFmpeg и т. п.): после `git push` проверять тесты и код через GitHub Actions (`gh run view` / `gh run list` — статус и логи нужного запуска), а не локальной установкой окружения. Лёгкие stdlib-проверки (валидатор, unit-тесты без Piper) локально допустимы.
- Секреты — только GitHub Actions Secrets; не класть токены в репозиторий, JSON, логи или `CHANGELOG.md`, не просить прислать их в чат.
- Лицензии Piper-моделей, картинок, шрифтов и библиотек проверять до включения в репозиторий; случайные картинки из поиска запрещены. Ресурс без проверяемого источника/лицензии не добавлять.

## Реализовано / не реализовано

- Есть: `validator.py`, `audio.py` (Piper), `metadata.py` (описание + SRT), `render.py` (MP4 через FFmpeg), `asset_art.py` (программная генерация картинок), `telegram.py` (отправка MP4 владельцу в Telegram), `assets/objects/*.png` + `assets/registry.json`, тесты, три workflow (`validate`, `generate-audio`, `render-video`). Пока нет: единого production-workflow JSON→Telegram одной кнопкой (рендер-workflow после merge сам запускается на push по путям) и живой проверки Telegram (нужны секреты владельца, см. `docs/TELEGRAM.md`). Готовое видео A владельцем просмотрено, озвучка оценена положительно.
- Не генерировать остальные 25 уроков до приёмки эталона A. Данные урока (JSON) держать отдельно от кода шаблона; не хардкодить букву A и слова Apple/Ant/Alligator в шаблон.
- Идея общей переиспользуемой библиотеки визуальных элементов в `ROADMAP.md` — только предложение, не утверждённая реализация: массово картинки не генерировать без решения владельца.
- Видео: 1080×1920, 9:16, 30 FPS, MP4/H.264, AAC 44.1 kHz, встроенные субтитры, музыка выключена по умолчанию.
- Описание каждого видео — билингвальное (правило для всех следующих уроков): название и основные хештеги по-английски, затем русский блок с поисковыми фразами («учим английский», «буква X для детей», «английский с нуля») и 2–3 русских хештега (`#учиманглийский`, `#английскийдлядетей`). Описание приходит в Telegram автоматически из `description.txt` — отдельно его не придумывать.
- Запуск сборки вручную: Actions → «Сборка видео урока» → Run workflow: поле `letter` (одна буква, напр. `B`) или пусто = следующий урок по очереди (`progress.json` → `queue_after_letter`, обновляет агент после приёмки урока); поле `count` (1–5) — несколько следующих уроков матрицей за один запуск. Полный путь `lessons/lesson_NNN_X.json` владельцу вводить не нужно.
- Визуальный эталон всех роликов и картинок — `docs/VISUAL_STYLE.md` (стиль midcentury-toon из lemomo-ai/lemo-opuscar, адаптирован своими словами; текст/код того репозитория не копировать — лицензия нестандартная). Новый стиль/палитру на отдельный выпуск не изобретать. Картинки генерирует `english_daily_generator/asset_art.py`, реестр — `assets/registry.json`.

## Команды (CI — Python 3.11; lint/typecheck/форматтеров нет, зависимостей вне stdlib у валидатора и metadata нет)

```bash
python -m english_daily_generator.validator lessons/lesson_001_A.json
python -m english_daily_generator.validator lessons/lesson_001_A.json --resources-dir path/to/images
python -m unittest discover -s tests -v              # все тесты
python -m unittest tests.test_metadata               # один модуль (test_lesson_validator, test_audio)
python -m english_daily_generator.metadata lessons/lesson_001_A.json --audio-manifest output/lesson_001_A/audio_manifest.json --output-dir output/lesson_001_A
python -m english_daily_generator.audio lessons/lesson_001_A.json --models-dir models --output-dir output/lesson_001_A   # нужен piper-tts и модели; это делает workflow
```

Файла зависимостей (`pyproject.toml`/`requirements.txt`) нет: версия Piper (`piper-tts==1.9.0`) закреплена только в `.github/workflows/generate-audio.yml` — при правке workflow не добавляй pip-cache с ключом несуществующего файла зависимостей.

## Workflow — триггеры, которые легко упустить

- `.github/workflows/validate.yml`: push/PR в `main` → валидатор урока, затем все тесты.
- `.github/workflows/generate-audio.yml`: только при изменениях `lessons/**`, `english_daily_generator/audio.py`, `english_daily_generator/metadata.py` или самого workflow (+ ручной `workflow_dispatch`). Правка одного `validator.py` Piper не перезапускает.
- Порядок шагов Piper-workflow: скачать модели и обе `MODEL_CARD_*` → валидатор → `audio` → `metadata --audio-manifest` → артефакт `output/lesson_001_A/` (retention 7 дней). Веса моделей в репозиторий не коммитятся; `output/` в `.gitignore`.

## Кодовые ловушки

- Валидатор требует ровно 8 сцен в фиксированном порядке (`EXPECTED_SCENES` в `validator.py`: intro, apple, ant, alligator, target_sound, example, quiz, ending) и согласованность сцен с полями урока. Проверка картинок — только с явным `--resources-dir`; файл ищется по image ID (`apple`, …) с расширением png/jpg/jpeg/webp.
- Piper: лицензионная проверка `MODEL_CARD` идёт ДО импорта Piper (иначе тесты без Piper падают). Требуемые признаки — в `VOICE_CONFIG` (`audio.py`): en — `public domain` + `trained from scratch`, ru — `cc0` + `rdh`; при несовпадении генерация останавливается. `download_voices` не кладёт обычный `MODEL_CARD`, поэтому workflow качает карточки отдельно в `models/MODEL_CARD_<model>`, а `_find_model` ищет карточку рядом с ONNX или по этому имени. Голоса: `en_US-kristin-medium`, `ru_RU-denis-medium`.
- Субтитры: без `--audio-manifest` у `metadata.py` — черновые метки. С манифестом длительности берутся из фактических WAV: английская дорожка, затем русская без наложения (русский cue держится до конца сцены), пауза викторины (`quiz.answer_delay_seconds`, в JSON A — 3 c) — после обеих реплик. Манифест строго сверяется с JSON (порядок сцен, имена, тексты en/ru) — расхождение = ошибка, а не молчаливая подгонка.
- Речь никогда не обрезать ради целевых 55–60 c: если фактическое аудио длиннее, общая длительность растёт. Тайминги сцен считать от реальных WAV (`audio_manifest.json`), а не от констант.
