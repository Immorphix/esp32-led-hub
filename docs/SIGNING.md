# Подпись Windows-релиза через SignPath Foundation

Проект подготовлен к бесплатной подписи OSS-релизов через SignPath Foundation. В репозитории уже есть:

- `LICENSE` — MIT (OSI-совместимая лицензия, требуется для SignPath Foundation);
- `CODE_SIGNING_POLICY.md` — публичная политика подписи, роли и privacy policy;
- `packaging/signpath-artifact-config.xml` — конфигурация артефакта для PE-файла `LED_Hub.exe`;
- `.github/workflows/sign-windows.yml` — сборка exe → SignPath → проверка подписи → сборка прошивки и релизных ассетов.

## Что нужно сделать один раз (владельцу проекта)

1. Убедиться, что в GitHub включена 2FA (это условие SignPath Foundation).
2. Подать заявку на https://signpath.org/apply:
   - проект: `Immorphix/esp32-led-hub`;
   - лицензия: MIT (`LICENSE`);
   - ссылка на политику: `CODE_SIGNING_POLICY.md`;
   - подписываемый файл: `LED_Hub.exe` (Windows-приложение).
3. После одобрения в SignPath.io:
   - добавить доверенную систему сборки `GitHub.com` и привязать её к проекту;
   - установить SignPath GitHub App и выдать доступ к репозиторию `Immorphix/esp32-led-hub`;
   - создать/проверить проект и signing policy, запомнить их slug;
   - создать API-токен с правом submit для этого проекта/policy;
   - в настройках артефактов проекта открыть artifact configuration, вставить содержимое `packaging/signpath-artifact-config.xml` и сделать конфигурацию используемой по умолчанию. Параметр `version` уже описан в XML; workflow передаёт его как `inputs.version`.
4. В GitHub: Settings → Secrets and variables → Actions:
   - secret `SIGNPATH_API_TOKEN` — API-токен SignPath;
   - variable `SIGNPATH_ORGANIZATION_ID` — ID организации SignPath (UUID);
   - variable `SIGNPATH_PROJECT_SLUG` — slug проекта;
   - variable `SIGNPATH_SIGNING_POLICY_SLUG` — slug signing policy.

## Как выпускать подписанный релиз

1. Поднять версию (`FW_VERSION` в `firmware/src/config.h`, README/docs/HANDOFF/TODO), закоммитить и запушить в `main`. Версия должна совпадать с входным параметром workflow.
2. Actions → **Sign Windows release** → Run workflow → указать версию (например `2.7.3`).
3. Workflow на GitHub-hosted `windows-latest`:
   - собирает `LED_Hub.exe` (PyInstaller);
   - проверяет PE-метаданные `ProductName=LED Hub`, `ProductVersion=<версия>`;
   - загружает unsigned exe как artifact и отправляет запрос в SignPath;
   - ждёт ручного одобрения запроса в SignPath;
   - заменяет exe на подписанный и проверяет `Get-AuthenticodeSignature` (`Status=Valid`);
   - собирает прошивку gateway/node, скачивает Vosk-модель из последнего GitHub Release, собирает и проверяет 4 релизных ассета через `make_release.py`/`verify_release.py`;
   - выкладывает готовые ассеты в artifact Actions `ledhub-<версия>-signed`.
4. Скачать artifact `ledhub-<версия>-signed`, при необходимости проверить подпись `Get-AuthenticodeSignature LED_Hub.exe` и опубликовать GitHub Release вручную (workflow специально не публикует релиз без подтверждения).

## Если SignPath ещё не одобрен

Обычный локальный релиз продолжает работать как раньше (`build_exe.bat` → `make_release.py` → `verify_release.py`), exe остаётся без подписи. Workflow `Sign Windows release` запускать без настроенных secrets/vars не нужно: он завершится ошибкой на шаге SignPath.

## Ограничения

- Подпись покрывает `LED_Hub.exe`; прошивка ESP32 подписывается отдельно (OTA SHA-256 уже есть, но это не Authenticode).
- Бесплатный сертификат SignPath Foundation выдаётся на организацию SignPath Foundation; издатель в Windows будет `SignPath Foundation`, а связь с репозиторием обеспечивается проверкой происхождения сборки.
- Каждый релиз требует ручного одобрения signing request в SignPath.
