# WC3 Object Editor

## О программе

WC3 Object Editor — настольный редактор Warcraft III для просмотра и изменения
объектов карты и данных игровых объектов. В программе доступны редакторы объектов,
рельефа и 3D-сцены, декораций, меток, областей карты и триггеров.

**Автор:** Лев Бутаков<br>
**Соавтор:** OpenAI Codex<br>
**Discord:** [присоединиться к серверу](https://discord.gg/pwpsqdrXr9)

Экран «О программе» с логотипами авторов находится в меню **Справка**.

## Разработка

Нужен Python 3.12 и [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra build
uv run python map_editor.py
```

uv создаёт локальное окружение `.venv` и фиксирует разрешённые зависимости в `uv.lock`.

## Сборка Windows

```powershell
uv sync --extra build
uv run python build.py --clean
```

Готовая папка появится в `dist/WC3ObjectEditor`. `MPQEditor.exe` входит в Windows-пакет и обязателен для работы с картами. Оптимизатор VXJWTSOPT и его `SFmpq.dll` также входят в пакет в `tools/Wc3MapOptimizer`.

Подробный журнал программы и операций с MPQ находится в `%LOCALAPPDATA%/WC3ObjectEditor/logs/application.log` на Windows и в `~/.local/state/wc3objecteditor/logs/application.log` на Linux. При ошибке релиза путь показывается в сообщении.

## Выпуск обновления

Каждый push в `master`/`main`, pull request и ручной запуск workflow собирают Windows x64 zip как Actions artifact. Чтобы опубликовать версию для пользователей, отправьте тег формата `vX.Y.Z`, например `v26.0.1`: GitHub Actions прикрепит к GitHub Release архив приложения и отдельный `VXJWTSOPT-windows-x64.zip`. В приложении пункт **Справка → Проверить обновления GitHub** проверяет последний стабильный релиз и предлагает открыть страницу загрузки.

Репозиторий релизов задан в `utils/github_updates.py`. Для tagged release сборка берёт номер версии из Git tag; локальная версия для разработки хранится в `utils/version.py`.
