# Голосовые модели для LED Hub

Документ для пользователей: как устроено голосовое управление в LED Hub сейчас,
где взять официальную модель Vosk и какие есть альтернативы (пока не встроенные).

---

## 1. Как голос работает в LED Hub сейчас

- Приложение поддерживает **только Vosk-совместимые модели**. Python-пакет `vosk`
  уже входит в Windows-сборку, отдельно устанавливать его не нужно.
- **Модель не хранится в репозитории** — она скачивается в пользовательский кэш.
- По умолчанию приложение ищет модель в нескольких местах:
  - `%LOCALAPPDATA%\LEDHub\models\vosk-model-small-ru-0.22` (основное место);
  - рядом с exe;
  - в `_MEIPASS` (распакованные ресурсы сборки);
  - в корне репозитория;
  - в текущей рабочей папке (cwd);
  - по переменным окружения `LEDHUB_VOSK_MODEL` или `LED_HUB_VOSK_MODEL`;
  - по явному пути, если он передан.
- Каталог моделей можно переопределить переменной окружения `LEDHUB_MODELS_DIR`.
- **Кнопка микрофона:** если модель не найдена, LED Hub предложит:
  - «Скачать модель (~45 МБ)» — скачивание с прогрессом в пользовательский кэш,
    после чего микрофон запускается сразу;
  - «Открыть страницу моделей Vosk» — открыть официальный список в браузере;
  - «Отмена».
- **CLI-загрузчик** (из корня репозитория):
  - `python tools/download_vosk_model.py` — скачать модель по умолчанию;
  - `python tools/download_vosk_model.py --model vosk-model-ru-0.42` — другая модель;
  - `python tools/download_vosk_model.py --print-urls` — показать источники скачивания;
  - `--dir <путь>` — указать каталог для моделей.
  - Источники: зеркало на GitHub Releases + официальный сайт alphacephei.com.
- **Лицензия:** Vosk (код и API) и официальные модели Vosk распространяются под
  лицензией Apache 2.0:
  - https://github.com/alphacep/vosk
  - https://github.com/alphacep/vosk-api
  - https://alphacephei.com/vosk/models

---

## 2. Официальные модели Vosk

### Ссылки

- Страница моделей: https://alphacephei.com/vosk/models
- Архивная копия страницы (если основной сайт недоступен):
  https://web.archive.org/web/20260108143117/https://alphacephei.com/vosk/models
- Код и API: https://github.com/alphacep/vosk ,
  https://github.com/alphacep/vosk-api (Apache-2.0)
- PyPI: https://pypi.org/project/vosk/

### Прямые ссылки на zip-архивы (русские модели)

| Модель | Ссылка | Размер архива | Примечание |
|---|---|---|---|
| `vosk-model-small-ru-0.22` | https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip | ~45 МБ (распакованная ~87 МБ, ~300 МБ RAM) | основной вариант, лёгкая и быстрая |
| `vosk-model-ru-0.42` | https://alphacephei.com/vosk/models/vosk-model-ru-0.42.zip | ~1.8 ГБ | точнее, но до ~16 ГБ RAM |
| `vosk-model-ru-0.22` | https://alphacephei.com/vosk/models/vosk-model-ru-0.22.zip | ~1.5 ГБ | большая модель |
| `vosk-model-ru-0.10` | https://alphacephei.com/vosk/models/vosk-model-ru-0.10.zip | ~2.5 ГБ | старая большая модель |

### Small vs big

| Параметр | `vosk-model-small-ru-0.22` | `vosk-model-ru-0.42` (и другие большие) |
|---|---|---|
| Размер архива | ~45 МБ | ~1.8 ГБ (ru-0.42), 1.5–2.5 ГБ (другие) |
| Размер на диске | ~87 МБ | гигабайты |
| Потребление RAM | ~300 МБ | до ~16 ГБ |
| Скорость на слабом ПК | высокая | заметно ниже, возможны зависания/нехватка памяти |
| Точность | хорошая для команд | заметно выше для свободной речи |
| Когда выбирать | ноутбуки, слабые ПК, голосовые команды | мощный ПК с большим объёмом RAM |

> **Важно про RAM.** Большие модели требуют много оперативной памяти
> (для `vosk-model-ru-0.42` — до ~16 ГБ). На компьютерах с 4–8 ГБ RAM
> используйте `vosk-model-small-ru-0.22`.

### Как подключить другую Vosk-модель

1. Скачайте zip выбранной модели и распакуйте его.
2. Внутри распакованного каталога должны быть подпапки `am/` и `conf/` —
   именно их наличие приложение считает признаком установленной модели.
3. Положите каталог модели в `%LOCALAPPDATA%\LEDHub\models\<имя>`
   (например, `%LOCALAPPDATA%\LEDHub\models\vosk-model-ru-0.42`).
4. Либо укажите путь к каталогу модели переменной окружения `LEDHUB_VOSK_MODEL`.
5. Перезапустите LED Hub. Приложение само найдёт модель по умолчанию, а если её
   нет — другую установленную Vosk-модель в каталоге моделей.

---

## 3. Альтернативные движки и модели

> **Внимание: перечисленные ниже движки и модели пока НЕ встроены в LED Hub.**
> Для их использования потребуется отдельная интеграция. Это обзор вариантов
> и ссылки для самостоятельного ознакомления.

### GigaAM (Сбер / Salute)

- Код: https://github.com/salute-developers/GigaAM (MIT)
- Коллекция на Hugging Face: https://huggingface.co/collections/ai-sage/gigaam
- Модели: https://huggingface.co/ai-sage/GigaAM-v3 ,
  https://huggingface.co/ai-sage/GigaAM-v4
- Русский и английский, форматы ONNX; v4 — ~1.4 ГБ, ~486M параметров.
- Хорошее качество русского, но нужны `torch`/`onnxruntime`/`ffmpeg`.

### faster-whisper

- Код: https://github.com/SYSTRAN/faster-whisper (MIT)
- Русские и мультиязычные модели Whisper, например:
  - https://huggingface.co/mitchelldehaven/whisper-medium-ru
  - https://huggingface.co/mitchelldehaven/whisper-large-v2-ru
- Качество выше, но заметно тяжелее на CPU.

### OpenAI Whisper

- Код: https://github.com/openai/whisper (MIT)

### whisper.cpp

- Код: https://github.com/ggml-org/whisper.cpp (MIT; C/C++, движок ggml)
- Размеры моделей: tiny ~75 MiB, base ~142 MiB, small ~466 MiB,
  medium ~1.5 ГБ, large ~2.9 ГБ.
- Русский поддерживается мультиязычными моделями.

### T-one (Т-Банк)

- Код: https://github.com/voicekit-team/T-one (Apache-2.0)
- Hugging Face: https://huggingface.co/t-tech/T-one
- Стриминг с задержкой ~300 мс, но KenLM не имеет официальной поддержки Windows.

### Silero

- VAD: https://github.com/snakers4/silero-vad (MIT)
- Модели: https://github.com/snakers4/silero-models (MIT)
- В основном VAD и лёгкие модели; русский STT слабее.

### NVIDIA NeMo

- Код: https://github.com/NVIDIA-NeMo/Speech (Apache-2.0)
- Русские модели — через ONNX/sherpa; интеграция сложнее.

### Kaldi

- Код: https://github.com/kaldi-asr/kaldi
- Не рекомендуется: C++, готовых русских моделей в официальном списке нет.

---

## 4. Сравнительная таблица

| Движок | Ссылка | Лицензия | Русский офлайн | Размер / требования | Интеграция в LED Hub | Вердикт |
|---|---|---|---|---|---|---|
| **Vosk small-ru** | https://alphacephei.com/vosk/models | Apache-2.0 | да | ~45 МБ архив, ~300 МБ RAM | уже встроен | основной вариант |
| **Vosk ru-0.42** | https://alphacephei.com/vosk/models | Apache-2.0 | да | ~1.8 ГБ, до ~16 ГБ RAM | уже поддерживается | точнее, если хватает RAM |
| **GigaAM** | https://github.com/salute-developers/GigaAM | MIT | да | v4 ~1.4 ГБ, ~486M параметров; torch/onnxruntime/ffmpeg | не встроен | лучший русский компромисс среди альтернатив, но тяжелее |
| **faster-whisper** | https://github.com/SYSTRAN/faster-whisper | MIT | да | зависит от модели; тяжелее на CPU | не встроен | альтернатива для качества, нужен мощный ПК |
| **OpenAI Whisper** | https://github.com/openai/whisper | MIT | да | зависит от модели; тяжёлый на CPU | не встроен | справочно, для GPU/мощных ПК |
| **whisper.cpp** | https://github.com/ggml-org/whisper.cpp | MIT | да | tiny 75 MiB … large 2.9 ГБ | не встроен | лёгкий/быстрый вариант вне Vosk |
| **T-one** | https://github.com/voicekit-team/T-one | Apache-2.0 | да | стриминг ~300 мс; KenLM без официальной поддержки Windows | не встроен | для низкой задержки/телефонии, но ограничения на Windows |
| **Silero** | https://github.com/snakers4/silero-vad | MIT | частично (VAD силён, STT слабее) | лёгкие модели | не встроен | подходит для VAD, не для основного STT |
| **NVIDIA NeMo** | https://github.com/NVIDIA-NeMo/Speech | Apache-2.0 | да (через ONNX/sherpa) | тяжёлый стек | не встроен | сложная интеграция |
| **Kaldi** | https://github.com/kaldi-asr/kaldi | — | нет готовых русских моделей в официальном списке | C++ | не встроен | не рекомендуется |

---

## 5. Краткие рекомендации

- **Основной вариант** — Vosk `vosk-model-small-ru-0.22`: уже поддерживается,
  ~45 МБ, ~300 МБ RAM, подходит для голосовых команд на большинстве ПК.
- **Точнее, оставаясь на Vosk** — `vosk-model-ru-0.42` (~1.8 ГБ, до ~16 ГБ RAM).
- **Лучший русский компромисс среди альтернатив** — GigaAM или faster-whisper,
  но они тяжелее и требуют отдельной интеграции.
- **Лёгкий/быстрый вариант вне Vosk** — whisper.cpp; для детекции речи (VAD) —
  Silero VAD.
- **T-one** — для низкой задержки и телефонии, но с оглядкой на ограничения
  Windows-поддержки KenLM.

---

## 6. Важно: альтернативы не заработают простым копированием

Текущий код `ledhub/voice/recognition.py` использует API Vosk
(`vosk.Model`, `vosk.KaldiRecognizer`). Просто положить файлы GigaAM, Whisper
или другой модели в `%LOCALAPPDATA%\LEDHub\models` недостаточно — приложение
их не увидит и не сможет запустить. Для подключения альтернативных движков
нужна отдельная интеграция в коде (issue/PR приветствуются).

---

## 7. Краткий технический блок

- Поиск модели (`ledhub/voice/recognition.py`):
  - `model_candidates(explicit=None)` — порядок: явный путь → `LEDHUB_VOSK_MODEL`,
    `LED_HUB_VOSK_MODEL` → `exe_dir/<default>` (frozen) → `models_root()/<default>`
    → другие установленные модели из `models_root()` (сортировка по имени) →
    `_MEIPASS/<default>` (frozen) → корень репозитория → cwd; дубликаты убираются.
  - `find_model_path(explicit=None)` — первый существующий каталог (явный путь
    не подменяется; проверяется только `is_dir()`).
- Каталог моделей (`ledhub/voice/model_manager.py`):
  - `models_root()` = `LEDHUB_MODELS_DIR` → `%LOCALAPPDATA%\LEDHub\models`
    → `~/.local/share/LEDHub/models`;
  - `is_model_installed(path)` = существуют подпапки `am/` и `conf/`;
  - `download_urls(name)`: для `vosk-model-small-ru-0.22` — зеркало GitHub
    Releases + официальный URL; для остальных — только официальный URL;
    имя проверяется регулярным выражением `[A-Za-z0-9._-]+`;
  - `download_model(name, dest_root=None, urls=None, progress=None, timeout=30.0)`:
    скачивание во временный staging `.vosk-dl-*` в `dest_root`, проверка путей
    zip на безопасность и единый корневой каталог, распаковка, перенос в
    `dest_root/<name>`, очистка staging;
  - `ensure_model(name)` — возвращает установленный путь или вызывает
    `download_model`.
- Загрузчик модели: `ledhub/voice/model_manager.py` (бэкенд),
  `tools/download_vosk_model.py` (CLI), `ledhub/ui/qt/model_download_dialog.py`
  (диалог и фоновый `ModelDownloadWorker` на `QThread`).
- Голосовой сервис: `ledhub/ui/qt/voice_service.py` (`VoiceService.start()`
  проверяет `recognition.find_model_path()`, при отсутствии модели эмитит
  ошибку со ссылкой на страницу Vosk и путём `model_dir()`).
- Лицензии альтернатив: GigaAM — MIT; faster-whisper — MIT; OpenAI Whisper —
  MIT; whisper.cpp — MIT; Silero — MIT; T-one — Apache-2.0; NeMo — Apache-2.0.
