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
