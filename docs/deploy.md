# Запуск на сервере: пошаговая инструкция

Для новичка. Все команды можно копировать. Где написано `<...>`, подставьте своё значение.
Сервер: любой VPS в ЕС с Ubuntu 24.04, 2 vCPU и от 2 ГБ памяти (лучше 4 ГБ). Варианты и
цены: [servers.md](servers.md).

## 0. Что понадобится

- Компьютер с Windows и PowerShell (команды ниже для него), аккаунт на GitHub с доступом
  к приватному репозиторию.
- Телефон с Telegram.
- Около часа.

## 1. Отдельный бот для production

Production-бот всегда **отдельный**, со своим токеном. Токен тестового бота на сервер не кладём.

1. В Telegram откройте @BotFather → `/newbot`, задайте имя и username. Сохраните токен.
2. `/setinline` → выберите бота → введите `result` (для кнопки «Отправить другу»).
3. `/setinlinefeedback` → выберите бота → `100%` (для учёта «поделился»).
4. `/setcommands` → выберите бота → вставьте:
   ```
   start - начать
   quiz - тест о Польше
   review - разбор ошибок
   buy - тренажёр B1
   terms - условия покупки
   paysupport - помощь с оплатой
   unsubscribe - не сообщать о старте
   delete_me - удалить мои данные
   ```
5. Узнайте свой Telegram ID: напишите @userinfobot. Он понадобится для `ADMIN_IDS`.

## 2. Ключ SSH на вашем компьютере

Ключ позволяет входить на сервер без пароля. В PowerShell:

```powershell
ssh-keygen -t ed25519 -C "polish-exam-trainer"
# Enter три раза: путь по умолчанию, пароль к ключу можно задать или оставить пустым
Get-Content $HOME\.ssh\id_ed25519.pub
```

Последняя команда покажет **публичный** ключ (строка `ssh-ed25519 ...`). Его можно
давать провайдеру. Файл `id_ed25519` без `.pub` никому не отправляйте.

## 3. Сервер

1. У выбранного провайдера создайте сервер: регион в ЕС, образ **Ubuntu 24.04**,
   в поле SSH key вставьте публичный ключ из шага 2.
2. Запишите IP-адрес сервера.
3. Войдите:
   ```powershell
   ssh root@<IP>
   ```
   На вопрос `Are you sure you want to continue connecting` ответьте `yes`.

## 4. Первая настройка сервера

Все команды дальше выполняются **на сервере**.

```bash
# Обновления системы
apt update && apt upgrade -y
apt install -y ufw unattended-upgrades git

# Автоматические обновления безопасности
dpkg-reconfigure -plow unattended-upgrades   # ответьте Yes

# Пользователь для бота (не работаем под root)
adduser --disabled-password --gecos "" deploy
mkdir -p /home/deploy/.ssh
cp /root/.ssh/authorized_keys /home/deploy/.ssh/
chown -R deploy:deploy /home/deploy/.ssh
chmod 700 /home/deploy/.ssh && chmod 600 /home/deploy/.ssh/authorized_keys

# Межсетевой экран: снаружи открыт только SSH. Боту входящие порты не нужны (long polling).
ufw allow OpenSSH
ufw --force enable

# Вход по паролю выключаем, по ключу оставляем
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
systemctl restart ssh
```

Проверьте в **новом** окне PowerShell, что вход работает: `ssh deploy@<IP>`. Старое окно не
закрывайте, пока не убедитесь.

## 5. Docker

Под root на сервере (официальный установочный скрипт Docker):

```bash
curl -fsSL https://get.docker.com | sh
usermod -aG docker deploy
```

Дальше работаем под `deploy`: `ssh deploy@<IP>`. Проверка: `docker run --rm hello-world`.

## 6. Код из приватного репозитория

Серверу нужен свой ключ только для чтения репозитория (deploy key):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/github_deploy -N ""
cat ~/.ssh/github_deploy.pub
```

На GitHub: репозиторий → Settings → Deploy keys → Add deploy key → вставьте ключ,
**Allow write access не отмечайте**.

```bash
cat >> ~/.ssh/config <<'EOF'
Host github.com
  IdentityFile ~/.ssh/github_deploy
EOF
git clone git@github.com:sanjapaduh/polish-exam-trainer.git
cd polish-exam-trainer
```

## 7. Настройки `.env`

```bash
cp .env.example .env
chmod 600 .env
openssl rand -hex 24     # это будет пароль базы, скопируйте его
nano .env
```

В `nano` выставьте (остальное можно оставить как есть):

```
BOT_TOKEN=<токен production-бота из шага 1>
ENVIRONMENT=production
TELEGRAM_TEST_ENVIRONMENT=false
POSTGRES_PASSWORD=<пароль из openssl>
ADMIN_IDS=[<ваш Telegram ID>]
PRIVACY_POLICY_URL=<ссылка на политику, когда юрист её проверит>
SUPPORT_CONTACT=@<аккаунт поддержки>
PRESALE_ENABLED=false
SALES_ENABLED=false
TRAINER_ENABLED=false
```

Сохранить: Ctrl+O, Enter. Выйти: Ctrl+X.

Бот **не запустится** в production, если `ADMIN_IDS` пустой или у базы пароль по умолчанию.

## 8. Вопросы

Полная база вопросов не хранится в git. Скопируйте её **со своего компьютера** (PowerShell,
из папки проекта):

```powershell
scp -r questions deploy@<IP>:~/polish-exam-trainer/
```

## 9. Запуск

На сервере в папке `polish-exam-trainer`:

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f bot     # выход: Ctrl+C
```

Что должно произойти:

- в логе бота `Questions: ... in files` и `Start polling`;
- вам в Telegram придёт «✅ Бот запущен (production)»;
- в логе `backup` строки `restore-check: OK` и `backup: done`:
  ```bash
  docker compose -f docker-compose.prod.yml logs backup
  ls -lh backups/
  ```

Проверьте в Telegram: `/start`, тест, `/stats` (только вам как администратору).

## 10. Обновление бота

```bash
cd ~/polish-exam-trainer
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

Миграции базы применяются сами при запуске.

## 11. Резервные копии

- Каждый день в 03:00 UTC (и сразу при запуске) контейнер `backup` делает копию в
  `~/polish-exam-trainer/backups/` и **проверяет её восстановлением** во временную базу.
  Хранятся 14 дней. Если копия или проверка не удалась, бот пишет первому администратору.
- Копии лежат на том же сервере. Если сервер пропадёт, пропадут и они. Скопируйте
  их к себе или в хранилище (варианты в [servers.md](servers.md)). С компьютера:
  ```powershell
  scp -r deploy@<IP>:~/polish-exam-trainer/backups ./server-backups
  ```

### Восстановление после аварии

```bash
cd ~/polish-exam-trainer
ls backups/                                   # выберите файл
docker compose -f docker-compose.prod.yml stop bot
docker compose -f docker-compose.prod.yml run --rm --entrypoint sh backup \
  /scripts/restore.sh /backups/bot-<ДАТА>.dump
docker compose -f docker-compose.prod.yml start bot
```

Скрипт сначала проверяет файл копии и не тронет базу, если копия испорчена.

## 12. Если что-то не так

| Симптом | Что сделать |
|---|---|
| Бот не отвечает | `docker compose -f docker-compose.prod.yml logs --tail 100 bot` |
| В логе `Refusing to start in production` | Исправьте `.env`, как написано в строке лога, и снова `up -d` |
| `TelegramConflictError` | Этот токен запущен где-то ещё (например, на вашем компьютере). Остановите второй экземпляр |
| Пришло «Бот запущен», хотя вы ничего не делали | Бот упал и поднялся сам. Смотрите логи около этого времени |
| Мало места | `df -h`, `docker system prune` (удаляет старые образы, не данные) |
