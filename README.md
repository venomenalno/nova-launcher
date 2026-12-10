# NOVA Launcher

Портативный лаунчер Minecraft для Windows с современным тёмным интерфейсом на **CustomTkinter**.
Все игровые файлы, Java, кэш и настройки по умолчанию находятся **на диске D:**.

![NOVA Launcher](assets/icon.png)

## Что умеет

- Список релизов и снапшотов Minecraft с поиском, фильтрами и кэшем;
- скачивание и установка выбранной версии с прогресс-баром и статусом;
- установка **Fabric** и **Forge** с выбором базовой версии и версии лоадера;
- оффлайн-аккаунт: никнейм, история ников, корректный offline UUID;
- запуск Minecraft в отдельном процессе и отдельном потоке — интерфейс не зависает;
- автоматическая загрузка Java 8/17/21 в `<папка игры>\runtime` на диске D:;
- настройка RAM, папки игры, кнопки открытия `mods`, логов и `config.json`;
- портативный `config.json` **рядом с .exe** (не в AppData);
- все временные файлы установщиков перенаправлены в `D:\MyMinecraftLauncher\temp`;
- лог игры сохраняется, лаунчер можно закрыть — игра продолжит работать.

## Структура проекта

```text
D:\MyMinecraftLauncher\
├─ main.py                  # точка входа
├─ launcher\
│  ├─ app.py                # главное окно, потоки, события
│  ├─ config.py             # портативные пути, config.json, UUID, RAM
│  ├─ service.py            # minecraft-launcher-lib, установка, Java, запуск
│  ├─ pages.py              # Главная / Версии / Настройки
│  ├─ dialogs.py            # окно Fabric/Forge и ошибок
│  ├─ widgets.py            # карточки, чипы, строки версий
│  └─ theme.py              # цвета, шрифты, логотип, glow
├─ assets\icon.ico
├─ requirements.txt
├─ build.bat
├─ .venv\                   # виртуальное окружение (создаётся один раз)
├─ .minecraft\              # игра, версии, библиотеки, ассеты, mods, runtime
├─ temp\                    # временные установщики (на D:)
├─ logs\                    # логи запусков игры
├─ config.json              # создаётся при первом запуске
└─ launcher.log             # диагностика лаунчера
```

## 1. Подготовка Python

Нужен **Python 3.13 x64**. Проверьте в PowerShell:

```powershell
python --version
py -0p
```

Если Python 3.13 нет — установите его с [python.org](https://www.python.org/downloads/windows/) и включите
«Add Python to PATH». Не используйте Python 3.14 для сборки `.exe`: возможны проблемы с PyInstaller.

## 2. Создание папки и окружения на диске D:

```powershell
mkdir D:\MyMinecraftLauncher
cd D:\MyMinecraftLauncher
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Если PyPI недоступен (таймауты), используйте зеркало:

```powershell
.\.venv\Scripts\python.exe -m pip install --index-url https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com -r requirements.txt
```

Чтобы кэш pip тоже не занимал C::

```powershell
$env:PIP_CACHE_DIR = "D:\MyMinecraftLauncher\.pip-cache"
```

## 3. Запуск из исходников

```powershell
cd D:\MyMinecraftLauncher
.\.venv\Scripts\python.exe main.py
```

При первом запуске:

1. Создаётся `D:\MyMinecraftLauncher\.minecraft`;
2. Создаётся `config.json` рядом с `main.py`;
3. Загружается список версий (кэш — `versions_cache.json`);
4. При нажатии «Играть» скачивается версия, Java и запускается Minecraft.

Для отладочного вывода в консоль:

```powershell
.\.venv\Scripts\python.exe main.py --debug
```

## 4. Сборка .exe через PyInstaller

Самый простой способ:

```powershell
cd D:\MyMinecraftLauncher
.\build.bat
```

Готовый файл:

```text
D:\MyMinecraftLauncher\dist\NOVA-Launcher\NOVA-Launcher.exe
```

Ручная команда (эквивалент `build.bat`):

```powershell
cd D:\MyMinecraftLauncher
$env:PYINSTALLER_CONFIG_DIR = "D:\MyMinecraftLauncher\build\pyinstaller-config"
$env:TEMP = "D:\MyMinecraftLauncher\build\temp"
$env:TMP  = "D:\MyMinecraftLauncher\build\temp"
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed --noupx `
  --name "NOVA-Launcher" `
  --icon "assets\icon.ico" `
  --add-data "assets;assets" `
  --collect-all customtkinter `
  --collect-all minecraft_launcher_lib `
  --distpath "dist" --workpath "build" --specpath "build" `
  "main.py"
```

### Почему `--onedir`, а не `--onefile`

`--onefile` при каждом запуске распаковывает Python и библиотеки во временную папку
`C:\Users\<user>\AppData\Local\Temp`. Это занимает место на системном диске и замедляет старт.
`--onedir` запускается прямо из папки на D: и не трогает C:.

`config.json` создаётся **рядом с `NOVA-Launcher.exe`** (в `dist\NOVA-Launcher`), а игровая папка
по умолчанию остаётся `D:\MyMinecraftLauncher\.minecraft`.

## 5. Где что хранится

| Что | Путь по умолчанию |
|---|---|
| Настройки лаунчера | `config.json` рядом с `.exe` / `main.py` |
| Игра, версии, библиотеки, ассеты | `D:\MyMinecraftLauncher\.minecraft` |
| Моды | `D:\MyMinecraftLauncher\.minecraft\mods` |
| Java | `D:\MyMinecraftLauncher\.minecraft\runtime` |
| Временные установщики | `D:\MyMinecraftLauncher\temp` |
| Логи игры | `D:\MyMinecraftLauncher\logs` |
| Кэш версий | `versions_cache.json` рядом с `.exe` |

Путь к игре можно изменить в «Настройках». Если выбрать диск C:, лаунчер покажет предупреждение,
но не заблокирует выбор — это остаётся решением пользователя.

## 6. Как пользоваться

1. Откройте «Настройки», выставьте RAM (для 16 ГБ ОЗУ обычно 4–6 ГБ).
2. На «Главной» введите никнейм (3–16 символов: `A–Z`, `0–9`, `_`) и нажмите «Сохранить».
3. Перейдите в «Версии», выберите релиз или нажмите «Установить».
4. Для модов нажмите «Fabric / Forge», выберите базовую версию и версию лоадера.
5. Нажмите «Играть». Лаунчер сам скачает версию, Java и запустит игру.

Оффлайн-аккаунт подходит для одиночной игры и серверов с `online-mode=false`.
Для официальных серверов Mojang нужен лицензионный вход Microsoft — в этой версии он не реализован.

## 7. Возможные проблемы

- **PyPI таймаутит** — используйте команду с зеркалом Aliyun выше.
- **Java не скачивается** — проверьте интернет и свободное место на D:; лаунчер попробует системную Java,
  но по умолчанию всё ставит в `runtime` на D:.
- **Forge долго ставится** — это нормально: установщик запускает Java-процессы. Не закрывайте лаунчер.
- **Антивирус ругается на .exe** — это типичная реакция на неподписанный PyInstaller-билд.
- **Сборка не запускается** — запустите `NOVA-Launcher.exe` из PowerShell и посмотрите `launcher.log`.
- **Нужно сбросить игру** — закройте лаунчер и удалите `D:\MyMinecraftLauncher\.minecraft`
  (настройки в `config.json` при этом сохранятся).

## Лицензии

Проект использует:

- [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) — MIT;
- [minecraft-launcher-lib](https://codeberg.org/JakobDev/minecraft-launcher-lib) — BSD-2-Clause;
- [Pillow](https://python-pillow.org/) — HPND;
- [PyInstaller](https://pyinstaller.org/) — GPL с исключением для сборки приложений.

Minecraft является товарным знаком Mojang Studios. Проект не связан с Mojang.
