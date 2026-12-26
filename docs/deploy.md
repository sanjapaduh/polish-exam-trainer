# Запуск на Oracle Cloud Always Free: пошаговая инструкция

Для новичка. Команды можно копировать. Где написано `<...>`, подставьте своё значение.

Сервер сначала **VM.Standard.E2.1.Micro** (x86, 1 ГБ, для малой нагрузки, решение владельца
2026-12-25), регион **Germany Central (Frankfurt)**: шаги те же, отличия в
[разделе 17](#17-временный-вариант-e21micro-x86-1-гб). Если нагрузка вырастет раньше, переезжаем
на **VM.Standard.A1.Flex** (ARM64, 1 OCPU и 3 ГБ, если он есть во Франкфурте) или на OVH:
[раздел 18](#18-переезд-с-micro-на-a1-или-ovh). Перед предпродажей переезжаем на OVHcloud VPS-1:
[migrate.md](migrate.md).

> **Бесплатный сервер могут забрать в любой момент.** Поэтому копии базы каждый день
> уходят на ваш компьютер (шаг 13). Для продаж нужна ещё копия во внешнем хранилище (шаг 13в):
> без обеих свежих копий бот работает, но новые продажи закрыты.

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
3. Меню команд (что Telegram показывает при вводе `/`) бот ставит сам при каждом запуске:
   отдельно для всех и для администраторов. `/setcommands` в @BotFather не нужен.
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

## 7. Код из репозитория

Репозиторий публичный, ключ для скачивания не нужен:

```bash
git clone https://github.com/sanjapaduh/polish-exam-trainer.git
cd polish-exam-trainer
mkdir -p backups questions deletions   # до первого запуска, чтобы папки принадлежали вам
```

Полная база вопросов (`questions/`) и `.env` в репозитории не лежат: их копируете вы (шаги ниже).

## 8. Ключ шифрования копий (на вашем компьютере)

Копии шифруются на сервере **открытым** ключом. Расшифровать их можно только **закрытым**
ключом, который есть лишь у вас. В PowerShell:

```powershell
winget install FiloSottile.age
# откройте новое окно PowerShell, чтобы команда age нашлась
cd <папка проекта>\scripts\windows
.\create-keys.ps1
```

Скрипт создаёт в `$HOME\.age` два ключа: `polish-exam-backup.txt` (age) и
`polish-exam-deletion-key.txt` (ключ отметок удаления, `DELETION_HMAC_KEY`). Существующие ключи он
не перезаписывает, секретное на экран не выводит. Показывает только открытый ключ `age1...`:
он пойдёт на сервер (`BACKUP_AGE_RECIPIENT`). Закрытый ключ на экран не выводите.

### 8а. Вторая копия закрытого ключа

Без закрытого ключа копии не расшифровать. Если компьютер сломается, а ключ был только на
нём, копии станут бесполезны. Поэтому сразу сделайте вторую копию **вне компьютера**:

- на флешку, которую храните отдельно (`Copy-Item $HOME\.age\polish-exam-*.txt E:\`),
  или в менеджер паролей как вложение или заметку.

Куда закрытый ключ попадать **не должен**:

- на сервер (там только открытый ключ `age1...` в `.env`);
- в git и в папку проекта;
- в логи, скриншоты, почту и любые чаты, в том числе в переписку с ИИ-помощником.

Что вторая копия действительно работает, проверите на шаге 13б, когда появится первая
резервная копия.

**Вместе с ключом age сохраните ключ отметок удаления** (`polish-exam-deletion-key.txt` из шага 8, это `DELETION_HMAC_KEY`): в ту же флешку или в тот же
менеджер паролей. Этим ключом бот узнаёт отметки `/delete_me` (папка `deletions/`). После
восстановления базы из копии бот по ним снова удаляет тех, кто удалил себя после этой копии.
Без того же ключа на новом сервере отметки не сработают, и эти люди вернутся.

## 9. Настройки `.env`

На сервере:

```bash
cp .env.server.example .env
chmod 600 .env
openssl rand -hex 24      # пароль базы, скопируйте
nano .env
```

Заполните пустые значения по пояснениям в файле:

- `BOT_TOKEN`: токен production-бота из шага 1;
- `POSTGRES_PASSWORD`: пароль из openssl;
- `ADMIN_IDS`: `[<ваш Telegram ID>]`;
- `BACKUP_AGE_RECIPIENT`: открытый ключ `age1...` из шага 8;
- `DELETION_HMAC_KEY`: содержимое `polish-exam-deletion-key.txt` из шага 8;
- `PRIVACY_POLICY_URL` и `SUPPORT_CONTACT`: до того, как пускать людей.

`ENVIRONMENT=production` и выключенные `PRESALE_ENABLED`, `SALES_ENABLED`, `TRAINER_ENABLED` уже
стоят в шаблоне, их не меняйте.

Сохранить: Ctrl+O, Enter; выйти: Ctrl+X.
Бот **не запустится** без `ADMIN_IDS` или с паролем базы по умолчанию. Без
`DELETION_HMAC_KEY` он запустится, но будет каждый день писать администратору. Без свежих копий он
запустится, но новые продажи будут закрыты (шаг 13в).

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
4. хранит копии 14 дней (как сервер и внешнее хранилище);
5. если свежей копии нет 3 дня, показывает уведомление Windows. Бот в Telegram тоже напишет, что
   отметка устарела.

Проверка на сервере: `cat backups/OFFSITE_PULLED_AT`.

### 13б. Сразу проверьте, что копию можно восстановить

Скрипт ещё не проверен с настоящим сервером, поэтому после установки задачи проверьте
всю цепочку: скачать, расшифровать, восстановить в тестовую базу. Нужен Docker Desktop
на компьютере. В PowerShell, в папке проекта:

```powershell
# 1. Скачать: запустить задачу и убедиться, что файл пришёл
Start-ScheduledTask -TaskName PolishExamTrainer-Backups
Start-Sleep -Seconds 30
Get-Content $HOME\PolishExamBackups\pull.log -Tail 5      # строки "downloaded ..." и "server marked"
Get-ChildItem $HOME\PolishExamBackups\*.dump.age

# 2-3. Расшифровать ВТОРОЙ копией ключа (флешка из шага 8а) и восстановить во временную базу
.\scripts\windows\verify-backup.ps1 -AgeKey "E:\polish-exam-backup.txt"
```

В конце должно быть `OK: the copy restores (migration ...)` и число строк по таблицам
(`users`, `events` и другие). Так проверено сразу всё: скачивание работает, вторая копия
ключа расшифровывает копию, а копия восстанавливается. Расшифрованный файл и временная
база удаляются сами. Повторяйте эту проверку раз в месяц.

## 13в. Внешнее хранилище копий (обязательно перед продажами, вместе с переездом на OVH)

Копии на вашем компьютере для продаж **недостаточно**. Новые продажи (предпродажа и
обычная) открываются, только если **обе** копии свежие, не старше 3 дней:

| Где копия | Отметка на сервере | Кто ставит |
|---|---|---|
| ваш компьютер | `backups/OFFSITE_PULLED_AT` | задача Планировщика (шаг 13) |
| внешнее хранилище | `backups/EXTERNAL_COPIED_AT` | `backup.sh` после загрузки |

Если хотя бы одной копии нет, бот всё равно работает: тест, покупатели, возвраты,
`/paysupport` и `/delete_me` в порядке. Закрыты только новые продажи: кнопок покупки нет,
оплата отклоняется, а вам приходит сообщение. Как только появятся обе свежие копии,
продажи откроются сами.

Хранилище подключается при переезде на OVHcloud ([migrate.md](migrate.md)), до включения
`PRESALE_ENABLED`. Рекомендую **OVHcloud Object Storage** (S3) у того же провайдера, что и VPS-1.
Подойдёт и любое другое, которое понимает rclone (Hetzner Storage Box, Backblaze B2). Туда
уходит **только зашифрованная** копия `*.dump.age`: провайдер хранилища прочитать её не может.

1. В панели OVHcloud: **Object Storage** → создайте бакет `polish-exam-backups` в регионе ЕС →
   создайте пользователя S3 с доступом к этому бакету. Сохраните **Access key**,
   **Secret key** и **Endpoint** (адрес вида `https://s3.<регион>.io.cloud.ovh.net`, точный
   адрес показан в панели).
2. На сервере:
   ```bash
   cd ~/polish-exam-trainer
   mkdir -p rclone && chmod 700 rclone
   nano rclone/rclone.conf
   ```
   Вставьте и подставьте свои значения:
   ```
   [ovh]
   type = s3
   provider = Other
   access_key_id = <Access key>
   secret_access_key = <Secret key>
   endpoint = <Endpoint>
   region = <регион, например gra>
   ```
   ```bash
   chmod 600 rclone/rclone.conf
   ```
   Папка `rclone/` в `.gitignore`, в git она не попадёт.
3. В `.env` добавьте `BACKUP_RCLONE_REMOTE=ovh:polish-exam-backups`.
4. Проверка:
   ```bash
   docker compose -f docker-compose.prod.yml up -d --build backup
   docker compose -f docker-compose.prod.yml run --rm --entrypoint sh backup /scripts/backup.sh
   cat backups/EXTERNAL_COPIED_AT
   ```
   В выводе должна быть строка `backup: external copy ovh:polish-exam-backups/bot-....dump.age`,
   а отметка должна показывать время этой копии. В хранилище копии старше 14 дней удаляются сами.
5. Только после этого включайте `PRESALE_ENABLED=true` и перезапускайте бота
   (`docker compose -f docker-compose.prod.yml up -d bot`). В `/buy` должна появиться
   предпродажа. Если вместо неё «Продажа ещё не открыта», значит, одна из отметок старше 3 дней.

## 14. Обновление бота

Если сервер ставили до отметок удаления, один раз создайте их папку (иначе Docker создаст её
от root, и бот не сможет в неё писать):

```bash
mkdir -p ~/polish-exam-trainer/deletions && sudo chown 1000:1000 ~/polish-exam-trainer/deletions
```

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

При запуске бот читает `deletions/marks.jsonl` и снова удаляет тех, кто сделал `/delete_me`
после этой копии (отметки хранятся 30 дней). Если такие были, администратор получит сообщение;
оплаченные покупки этих людей проверьте в `/purchases`: возврат мог пройти после копии.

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

## 17. Временный вариант: E2.1.Micro (x86, 1 ГБ)

Только для малой нагрузки, пока нет A1. Замер (20 одновременных тестов и копия): память
хватает (пик ~300 МБ из 720 МБ лимитов), но процессор на грани: 1/8 OCPU = 0,25 CPU на весь
сервер, по документации Oracle E2.1.Micro
[не может временно брать больше](https://docs.oracle.com/en-us/iaas/Content/Compute/References/burstable-instances.htm).
Бот сам напишет админам, если 95% нажатий за 10 минут дольше 2 секунд: это сигнал переезжать
(раздел 18).

Шаги 0–16 те же, кроме этих:

**Шаг 3, создание.** Image: **Canonical Ubuntu 24.04** (x86_64). Shape: **Change shape** →
**Virtual machine** → **Specialty and previous generation** → **VM.Standard.E2.1.Micro**,
отметка **Always Free-eligible**.

**После шага 4: swap 2 ГБ.** Защищает систему, если памяти не хватит на миг. Контейнерам swap
не даётся (лимиты в `docker-compose.micro.yml`), чтобы бот не «тормозил на диске» незаметно.

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swappiness.conf
sudo sysctl --system
free -h      # строка Swap: 2.0Gi
```

**Образы на сервере не собираем**, только готовые для linux/amd64 (сборка на 1 ГБ и 0,25 CPU
идёт очень долго и может упасть по памяти):

1. GitHub → репозиторий → **Actions** → **Images** → **Run workflow**, platforms
   `linux/amd64` → дождаться зелёной галочки.
2. Запомните первые 7 символов коммита (видно в запуске), например `e155eb3`.
3. Если на сервере `docker pull` пишет `denied`, пакет закрыт: войдите на сервере
   `docker login ghcr.io -u <ваш логин GitHub>` с токеном, у которого только право
   `read:packages`. Токен создаёте и вводите вы сами, никому его не пересылайте.

**Шаг 9, `.env`.** Всё как там, плюс две строки (тег из пункта 2):

```
BOT_IMAGE=ghcr.io/sanjapaduh/polish-exam-trainer-bot:<7 символов коммита>
BACKUP_IMAGE=ghcr.io/sanjapaduh/polish-exam-trainer-backup:<7 символов коммита>
```

`CARD_RENDER_LIMIT=1` (одна картинка результата за раз) уже задан в `docker-compose.micro.yml`.

**Шаг 11 и все команды дальше: оба файла и без `--build`.** Удобно завести сокращение:

```bash
echo "alias dc='docker compose -f docker-compose.prod.yml -f docker-compose.micro.yml'" >> ~/.bashrc
source ~/.bashrc
dc pull
dc up -d --no-build
dc ps
dc logs -f bot      # выход: Ctrl+C
```

Лимиты памяти (из замера, сумма 720 МБ, ~300 МБ остаётся системе): бот 256 МБ, PostgreSQL
320 МБ, Redis 48 МБ, копия 96 МБ. Лимитов процессора по контейнерам нет: машина сама даёт
0,25 CPU на всех, а деление между контейнерами в замере приводило к таймаутам Redis.

**Шаг 14, обновление:** снова **Actions → Images → Run workflow**, затем на сервере

```bash
cd ~/polish-exam-trainer
git pull
nano .env           # новый тег в BOT_IMAGE и BACKUP_IMAGE
dc pull
dc up -d --no-build
```

### 17а. Проверка после установки

Выполните по очереди и пришлите вывод (в нём нет секретов):

```bash
lscpu | grep -E 'Model name|^CPU\(s\)'     # процессор: AMD EPYC 7551, 7742 или 7J13
free -h; swapon --show                      # память около 1 ГБ, swap 2 ГБ
docker stats --no-stream                    # память каждого контейнера
```

Перезапуск после падения. `docker kill` для проверки не подходит: Docker считает его ручной
остановкой и не перезапускает. Падение изображает `kill -9` процесса с хоста:

```bash
sudo kill -9 "$(docker inspect -f '{{.State.Pid}}' "$(dc ps -q bot)")"
sleep 10
dc ps bot                                                   # снова Up
docker inspect -f 'restarts={{.RestartCount}}' "$(dc ps -q bot)"   # restarts=1
```

Админам придёт «Бот запущен». Начатый тест продолжится с того же вопроса (прогресс в базе).

Копия и проверка восстановления:

```bash
time dc run --rm --entrypoint sh backup /scripts/backup.sh     # в конце «restore-check: OK», время
```

## 18. Переезд с Micro на A1 или OVH

Делается по [migrate.md](migrate.md) так же, как любой переезд: новый сервер готовят, пока
старый работает, бот одновременно запущен только на одном. Отличия:

1. **Новый сервер** настраивайте по шагам 0–13в этой инструкции **без раздела 17**: без
   `docker-compose.micro.yml`, без swap-шага (на A1 и OVH памяти хватает), образ можно
   собирать на месте (`--build`), A1 это ARM64.
2. **В `.env` нового сервера** строки `BOT_IMAGE` и `BACKUP_IMAGE` не нужны. Остальное
   перенесите как есть, пароль базы можно взять новый.
3. **На старом (Micro)** в шагах 2–3 migrate.md используйте оба файла:

   ```bash
   dc stop bot
   dc run --rm --entrypoint sh backup /scripts/backup.sh      # последняя копия, «restore-check: OK»
   ```

4. Дальше migrate.md с шага 4: перенести копию, восстановить, проверить, запустить.
   Копия переносится между x86 и ARM без изменений (это `pg_dump`, а не файлы базы).
5. Когда новый бот ответил и прошла первая копия, на Micro: `dc down` и удалить машину в
   консоли Oracle (migrate.md, шаг 9). Задачу Планировщика на компьютере переключите на новый
   адрес (migrate.md, шаг 8).
