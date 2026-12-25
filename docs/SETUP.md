# Налаштування середовища (для тебе, не для Claude Code)

Ці кроки робиш ти сам один раз. Далі весь код пише Claude Code за `CLAUDE.md`.

## 1. Windows

1. Онови драйвер NVIDIA для RTX 4050 до останньої версії (NVIDIA App або nvidia.com).
   **Не** став окремий драйвер NVIDIA всередині Ubuntu: WSL використовує драйвер Windows.
2. PowerShell від адміністратора:
   ```powershell
   wsl --install -d Ubuntu-24.04
   ```
   Перезавантаж ноут, відкрий «Ubuntu 24.04» у Windows Terminal, створи користувача й пароль.
3. (Необов'язково) Якщо під час обробки довгих відео WSL забирає забагато пам'яті, створи файл
   `C:\Users\<ти>\.wslconfig`:
   ```ini
   [wsl2]
   memory=10GB
   ```
   і виконай `wsl --shutdown`.

## 2. Ubuntu (WSL)

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y build-essential git curl unzip ffmpeg gh

nvidia-smi                      # має показати RTX 4050; якщо ні — драйвер у Windows
ffmpeg -version | head -1

curl -LsSf https://astral.sh/uv/install.sh | sh    # uv для Python
source ~/.bashrc
uv --version
```

Node.js: встанови nvm за інструкцією на github.com/nvm-sh/nvm, потім:
```bash
nvm install --lts
npm install -g corepack         # з Node 25+ corepack не входить у комплект
corepack enable                 # вмикає pnpm
pnpm --version
```

Git і GitHub:
```bash
git config --global user.name  "Твоє ім'я"
git config --global user.email "твій@email"
gh auth login
```

Claude Code: встанови **всередині Ubuntu** і перевір, що `claude` запускається:
```bash
curl -fsSL https://claude.ai/install.sh | bash
claude --version
```
Модель: або вхід через підписку Claude (`/login`), або DeepSeek через `~/.claude/settings.json`
(блок `env` з `ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic`, `ANTHROPIC_AUTH_TOKEN`,
`ANTHROPIC_MODEL=deepseek-v4-pro[1m]`; див. інструкцію DeepSeek для Claude Code). Ключ живе лише
в цьому файлі, ніколи в репозиторії.

## 3. Репозиторій

Репозиторій уже є на GitHub, тому клонуємо його у файлову систему WSL (не в `/mnt/c` чи `/mnt/d`,
там усе в рази повільніше):
```bash
mkdir -p ~/projects && cd ~/projects
gh repo clone Nzchupa/VolleyTrack volleytrack
```

Файли WSL у провіднику Windows: `\\wsl$\Ubuntu-24.04\home\<користувач>\projects\volleytrack`.
Відео **не** тримай на `C:\` — копіюй у `data/samples/` всередині WSL, так читання значно швидше.

## 4. Тестові відео

- `data/samples/` (у .gitignore) — сюди 1–2 короткі (2–5 хв) кліпи ваших ігор з нерухомою камерою.
- Публічний бенчмарк: SportsMOT (волейбольна частина), github.com/MCG-NJU/SportsMOT або
  Hugging Face `MCG-NJU/SportsMOT`. Ліцензія CC BY-NC 4.0 — лише для некомерційного тестування.

## 5. Робота з Claude Code

```bash
cd ~/projects/volleytrack
claude
```

Кожен мілестоун розбитий на частини (M0a, M0b, …, див. ROADMAP). **Одна сесія = одна частина.**
Перед кожною частиною починай нову сесію (`/clear` або новий `claude`).

Запит для частини:
> Прочитай CLAUDE.md і всі файли в docs/. Виконай частину M0a з docs/ROADMAP.md за правилами
> CLAUDE.md §8 і зупинись.

Після кожної частини:
1. Прочитай новий розділ у `docs/progress/M<N>-log.md` і перевір команди звідти.
2. Наступний запит: «Виконай частину M<N>b …».

Після останньої частини мілестоуну:
1. Прочитай `docs/progress/M<N>-report.md` (розділ «how to verify»).
2. Перевір руками, що працює.
3. Змердж PR на GitHub (`gh pr merge`), потім `git checkout main && git pull`.
4. Наступний запит: «Виконай частину M<N+1>a …».

Застосунок відкривається у браузері Windows: http://localhost:5173.

## 6. Запуск одним кліком (Windows)

`scripts/windows/start.bat` робить усе, що раніше робилося вручну в трьох вкладках:

1. перевіряє, що є WSL, дистрибутив `Ubuntu-24.04` і репозиторій `~/projects/volleytrack`;
2. якщо VolleyTrack уже працює, просто відкриває браузер;
3. ставить залежності, лише коли вони змінилися: `uv sync --extra gpu` (з torch і ultralytics,
   без них детекція не працює) і `pnpm install`; застосовує міграції (`alembic upgrade head`);
4. запускає API, worker і фронтенд у трьох вкладках Windows Terminal (якщо `wt.exe` немає,
   то в трьох окремих вікнах);
5. чекає, поки API і фронтенд відповідають, і відкриває http://127.0.0.1:5173.

Зупинити все: `scripts/windows/stop.bat` (або закрити вкладки, або Ctrl+C у кожній).

**Ярлик на робочому столі:** правий клік на робочому столі → «Створити» → «Ярлик», у полі
розташування встав (заміни `nazar`, якщо в WSL інший користувач):
```
\\wsl.localhost\Ubuntu-24.04\home\nazar\projects\volleytrack\scripts\windows\start.bat
```
Назви ярлик «VolleyTrack». Так само можна зробити ярлик для `stop.bat`. Якщо Windows при
запуску показує попередження безпеки, скопіюй `start.bat` і `stop.bat` у звичайну папку
Windows (наприклад `C:\Users\<ти>\VolleyTrack\`) і зроби ярлики на копії: файли не залежать
від свого розташування.

Інший дистрибутив або шлях до репозиторію: задай змінні середовища Windows `VT_DISTRO` і
`VT_REPO` (шлях відносно домашньої теки в WSL) або зміни значення за замовчуванням у рядках
`set "VT_DISTRO=..."` / `set "VT_REPO=..."` у скопійованих bat-файлах.

Під капотом обидва файли викликають `scripts/windows/vt-wsl.sh`, його можна запускати
й напряму в Ubuntu: `bash scripts/windows/vt-wsl.sh setup|api|worker|frontend|wait|stop|reset-password`.

**Забув пароль програми** (якщо вмикав його в «Налаштуваннях»): двічі клацни
`scripts/windows/reset-password.bat` у тій самій папці й натисни `Y`. Матчі й статистика залишаться.

## 7. Пресет «Економний» і замір швидкості

Пресет працює одразу. TensorRT може його пришвидшити, але ставиться окремо (кілька ГБ на диску):
```bash
cd ~/projects/volleytrack
./scripts/setup-tensorrt.sh            # прибрати: ./scripts/setup-tensorrt.sh --remove
```
Під час першої обробки моделі збираються під твою карту, це кілька хвилин на кожну. Далі вони
беруться з `data/models/engines`. Якщо щось не вийде, обробка піде на звичайному PyTorch.

Порівняти «Точний» і «Економний» на хвилині свого відкаліброваного відео (додаток тим часом нічого
не має обробляти; результати в ньому не зміняться):
```bash
cd ~/projects/volleytrack/backend
uv run --no-sync python -m volleytrack.worker.benchmark --seconds 60 --start 60
```
`--no-sync` потрібен, бо звичайний `uv run` може прибрати додаткові пакети.
`--video назва` вибирає інше відео. Температуру, з якої карта відпочиває, змінює `GPU_PAUSE_C` у `.env`.
