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

Готовая папка появится в `dist/WC3ObjectEditor`. `MPQEditor.exe` входит в Windows-пакет и обязателен для работы с картами. Для этого он хранится рядом с `map_editor.py`.

## Выпуск обновления

Каждый push в `master`/`main`, pull request и ручной запуск workflow собирают Windows x64 zip как Actions artifact. Чтобы опубликовать версию для пользователей, отправьте тег формата `vX.Y.Z`, например `v26.0.1`: GitHub Actions соберёт приложение и прикрепит zip к GitHub Release. В приложении пункт **Справка → Проверить обновления GitHub** проверяет последний стабильный релиз и предлагает открыть страницу загрузки.

Репозиторий релизов задан в `utils/github_updates.py`. Для tagged release сборка берёт номер версии из Git tag; локальная версия для разработки хранится в `utils/version.py`.
