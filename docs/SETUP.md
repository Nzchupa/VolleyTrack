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
corepack enable                 # вмикає pnpm
pnpm --version
```

Git і GitHub:
```bash
git config --global user.name  "Твоє ім'я"
git config --global user.email "твій@email"
gh auth login
```

Claude Code: встанови **всередині Ubuntu** за офіційною інструкцією (docs.claude.com) і перевір,
що команда `claude` запускається в терміналі Ubuntu.

## 3. Репозиторій

```bash
mkdir -p ~/projects && cd ~/projects
unzip /mnt/c/Users/<ти>/Downloads/volleytrack-docs.zip   # архів зі скачаних у Windows
cd volleytrack
git init -b main
git add . && git commit -m "docs: initial specification"
gh repo create volleytrack --public --source=. --push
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

Перший запит:
> Прочитай CLAUDE.md і всі файли в docs/. Виконай мілестоун M0 з docs/ROADMAP.md за правилами
> CLAUDE.md §8. Наприкінці відкрий PR і зупинись.

Після кожного мілестоуну:
1. Прочитай `docs/progress/M<N>-report.md` (розділ «how to verify»).
2. Перевір руками, що працює.
3. Змердж PR на GitHub (`gh pr merge`), потім `git checkout main && git pull`.
4. Наступний запит: «Виконай M<N+1> …».

Застосунок відкривається у браузері Windows: http://localhost:5173.
