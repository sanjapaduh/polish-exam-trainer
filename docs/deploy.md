# Запуск на Oracle Cloud Always Free: пошаговая инструкция

Для новичка. Команды можно копировать. Где написано `<...>`, подставьте своё значение.

Сервер: **VM.Standard.A1.Flex** (ARM64, Ampere), **1 OCPU и 3 ГБ памяти**, Ubuntu 24.04,
регион **Germany Central (Frankfurt)**. Перед предпродажей переезжаем на OVHcloud VPS-1:
[migrate.md](migrate.md).

> **Бесплатный сервер могут забрать в любой момент.** Поэтому копии базы каждый день
> уходят на ваш компьютер (шаг 13). Без этого предпродажу включить нельзя: бот не запустится.

## 0. Лимиты Always Free и почему сервер могут остановить

По [документации Oracle](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
и [странице Free Tier](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm):

- Ampere A1: **не больше 2 OCPU и 12 ГБ памяти суммарно** на все A1-машины аккаунта. Наш сервер
  (1 OCPU, 3 ГБ) в лимите. Если превысить лимит, Oracle отключает A1-машины и через 30 дней
  удаляет их. Вторую A1-машину не создавайте, размер не увеличивайте.
- **Простаивающие машины Oracle может забрать:** если за 7 дней 95-й перцентиль загрузки CPU
  ниже 20 %, сети ниже 20 %, а для A1 ещё и памяти ниже 20 %. Маленький бот может так выглядеть.
  **Искусственную нагрузку не создаём**: это против смысла правил. Вместо этого копии на
  компьютере и инструкция по переезду.
- Ресурсы Always Free доступны только в домашнем регионе, который выбирается при регистрации.
  Выберите **Germany Central (Frankfurt)**.
- Аккаунт не переводите на Pay As You Go, если не решили платить.

## 1. Отдельный бот для production

Production-бот **отдельный**, со своим токеном. Токен тестового бота на сервер не кладём.

1. В Telegram: @BotFather → `/newbot`. Сохраните токен.
2. `/setinline` → бот → `result`; `/setinlinefeedback` → бот → `100%`.
3. `/setcommands` → бот → вставьте:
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
4. Свой Telegram ID узнайте у @userinfobot (для `ADMIN_IDS`).

## 2. Ключ SSH на вашем компьютере

В PowerShell:

```powershell
ssh-keygen -t ed25519 -C "polish-exam-trainer"
# Enter на все вопросы (путь по умолчанию)
Get-Content $HOME\.ssh\id_ed25519.pub
```

Последняя строка `ssh-ed25519 ...` это **публичный** ключ, его можно вставлять в Oracle.
Файл `id_ed25519` без `.pub` никому не давайте.

## 3. Создание сервера

1. Зарегистрируйтесь на cloud.oracle.com, домашний регион **Germany Central (Frankfurt)**.
2. Меню ☰ → **Compute** → **Instances** → **Create instance**.
3. **Name:** `polish-exam-bot`.
4. **Image and shape** → **Edit**:
   - Image: **Change image** → **Ubuntu** → **Canonical Ubuntu 24.04** (сборка для aarch64
     подставится сама, когда выберете A1).
   - Shape: **Change shape** → **Ampere** → **VM.Standard.A1.Flex** → **1 OCPU, 3 GB memory**.
     Должна быть отметка **Always Free-eligible**.
5. **Networking:** создать новую VCN и публичную подсеть, **Assign a public IPv4 address**: да.
6. **Add SSH keys** → **Paste public keys** → вставьте ключ из шага 2.
7. **Boot volume:** размер по умолчанию (около 47 ГБ, в пределах бесплатного).
8. **Create**. Через минуту-две статус **Running**, на странице машины **Public IP address**.

### Если «Out of host capacity»

Это значит, что в Франкфурте сейчас нет свободных ARM-машин. Oracle
[советует](https://docs.oracle.com/en-us/iaas/Content/Compute/known-issues.htm):
«Capacity usually becomes available soon». Что делать:

- в разделе **Placement** выбрать другой **Availability domain** (AD-1, AD-2, AD-3);
- не указывать **Fault domain**;
- подождать несколько минут или попробовать в другое время суток (рано утром часто свободнее).

Скрипты, которые автоматически долбят создание машину за машиной, не используйте.

## 4. Вход и обновления безопасности

```powershell
ssh ubuntu@<IP>
```

На вопрос `Are you sure you want to continue connecting` ответьте `yes`. Дальше команды на сервере:

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git unattended-upgrades
sudo reboot        # подождите минуту и войдите снова: ssh ubuntu@<IP>
```

Автоматические обновления безопасности с перезагрузкой ночью, если она нужна:

```bash
sudo dpkg-reconfigure -plow unattended-upgrades          # ответьте Yes
sudo tee /etc/apt/apt.conf.d/52polish-exam-reboot <<'EOF'
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
EOF
```

После перезагрузки контейнеры поднимаются сами (`restart: always`), а вам приходит
«✅ Бот запущен».

## 5. Наружу открыт только SSH

- В Oracle входящий трафик режет **security list** сети. По умолчанию он пропускает только
  TCP 22 (SSH) ([документация](https://docs.oracle.com/en-us/iaas/Content/Network/Concepts/securitylists.htm)).
  **Ничего туда не добавляйте.**
- Бот работает через long polling и сам ходит в Telegram. Входящие порты ему не нужны.
- `docker-compose.prod.yml` не публикует порты Postgres и Redis: они доступны только внутри
  сети контейнеров.
- В образах Ubuntu от Oracle есть свои правила iptables. Не меняйте их и не ставьте `ufw`.

Проверка после запуска (шаг 12): снаружи слушать должен только SSH:

```bash
sudo ss -tlnp | grep -v 127.0.0
```

В выводе только `:22`.

## 6. Docker

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu
exit
```

Войдите снова (`ssh ubuntu@<IP>`) и проверьте: `docker run --rm hello-world`.
Образы бота собираются под ARM64. Это проверяет CI, задание `docker-arm64`.

## 7. Код из приватного репозитория

```bash
ssh-keygen -t ed25519 -f ~/.ssh/github_deploy -N ""
cat ~/.ssh/github_deploy.pub
```

GitHub → репозиторий → **Settings → Deploy keys → Add deploy key** → вставьте ключ,
**Allow write access не отмечайте**.

```bash
cat >> ~/.ssh/config <<'EOF'
Host github.com
  IdentityFile ~/.ssh/github_deploy
EOF
git clone git@github.com:sanjapaduh/polish-exam-trainer.git
cd polish-exam-trainer
mkdir -p backups questions   # до первого запуска, чтобы папки принадлежали вам
```

## 8. Ключ шифрования копий (на вашем компьютере)

Копии шифруются на сервере **открытым** ключом. Расшифровать их можно только **закрытым**
ключом, который есть лишь у вас. В PowerShell:

```powershell
winget install FiloSottile.age
# откройте новое окно PowerShell, чтобы команда age нашлась
mkdir $HOME\.age
age-keygen -o $HOME\.age\polish-exam-backup.txt
Get-Content $HOME\.age\polish-exam-backup.txt
```

Строка `# public key: age1...` это открытый ключ, он пойдёт на сервер.
**Файл `polish-exam-backup.txt` сохраните ещё в одном месте** (флешка, менеджер паролей).
Без него копии не расшифровать.

## 9. Настройки `.env`

На сервере:

```bash
cp .env.example .env
chmod 600 .env
openssl rand -hex 24      # пароль базы, скопируйте
nano .env
```

Выставьте:

```
BOT_TOKEN=<токен production-бота из шага 1>
ENVIRONMENT=production
TELEGRAM_TEST_ENVIRONMENT=false
POSTGRES_PASSWORD=<пароль из openssl>
BACKUP_AGE_RECIPIENT=<age1... из шага 8>
ADMIN_IDS=[<ваш Telegram ID>]
PRIVACY_POLICY_URL=<ссылка на политику, когда юрист её проверит>
SUPPORT_CONTACT=@<аккаунт поддержки>
PRESALE_ENABLED=false
SALES_ENABLED=false
TRAINER_ENABLED=false
```

Сохранить: Ctrl+O, Enter; выйти: Ctrl+X.
Бот **не запустится** без `ADMIN_IDS`, с паролем базы по умолчанию, а с `PRESALE_ENABLED=true`
ещё и без копии на вашем компьютере за последние 3 дня.

## 10. Вопросы

Полная база вопросов не хранится в git. С компьютера (PowerShell, папка проекта):

```powershell
scp -r questions/* ubuntu@<IP>:~/polish-exam-trainer/questions/
```

## 11. Запуск

На сервере в `~/polish-exam-trainer`:

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f bot      # выход: Ctrl+C
```

Первая сборка на 1 OCPU займёт несколько минут.

## 12. Проверка

- В логе бота `Start polling`, вам пришло «✅ Бот запущен (production)».
- `docker compose -f docker-compose.prod.yml logs backup`: `restore-check: OK`,
  `backup: encrypted copy ...`, `backup: done`.
- `ls -lh backups/` показывает пару `bot-<дата>.dump` и `bot-<дата>.dump.age`.
- `sudo ss -tlnp | grep -v 127.0.0` показывает только `:22`.
- В Telegram: `/start`, тест, `/stats` (вам как администратору).
- Ресурсы: `free -h` и `docker stats --no-stream` (бот, Postgres и Redis вместе обычно
  занимают несколько сотен МБ из 3 ГБ).

## 13. Ежедневная копия на ваш компьютер

В PowerShell, в папке проекта:

```powershell
.\scripts\windows\install-backup-task.ps1 -Server ubuntu@<IP> -AgeKey "$HOME\.age\polish-exam-backup.txt"
Start-ScheduledTask -TaskName PolishExamTrainer-Backups
Get-Content $HOME\PolishExamBackups\pull.log -Tail 5
```

Что делает задача (каждый день в 10:00 и при входе в Windows, если день был пропущен):

1. скачивает новые `*.dump.age` в `%USERPROFILE%\PolishExamBackups`;
2. проверяет, что каждая копия расшифровывается вашим ключом (расшифрованное не сохраняет);
3. ставит на сервере отметку `backups/OFFSITE_PULLED_AT` со временем самой свежей скачанной копии;
4. хранит копии 30 дней;
5. если свежей копии нет 3 дня, показывает уведомление Windows. Бот в Telegram тоже напишет, что
   отметка устарела.

Проверка на сервере: `cat backups/OFFSITE_PULLED_AT`.

## 14. Обновление бота

```bash
cd ~/polish-exam-trainer
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

## 15. Восстановление на этом же сервере

```bash
cd ~/polish-exam-trainer
ls backups/
docker compose -f docker-compose.prod.yml stop bot
docker compose -f docker-compose.prod.yml run --rm --entrypoint sh backup \
  /scripts/restore.sh /backups/bot-<ДАТА>.dump
docker compose -f docker-compose.prod.yml start bot
```

Если сервер пропал: [migrate.md](migrate.md), раздел «Старого сервера нет».

## 16. Если что-то не так

| Симптом | Что сделать |
|---|---|
| Бот не отвечает | `docker compose -f docker-compose.prod.yml logs --tail 100 bot` |
| `Refusing to start in production` | Исправьте `.env`, как написано в строке лога, и `up -d` |
| `TelegramConflictError` | Этот токен запущен где-то ещё. Остановите второй экземпляр |
| Машина в статусе Stopped в консоли Oracle | Её остановил Oracle (простой). Нажмите **Start**; если не выходит, переезжайте |
| Пришло «Бот запущен», хотя вы ничего не делали | Перезагрузка после обновлений (ночью) или падение. Смотрите логи |
| Уведомление «No fresh database copy» на компьютере | `Get-Content $HOME\PolishExamBackups\pull.log -Tail 20`, проверьте, что сервер жив |
