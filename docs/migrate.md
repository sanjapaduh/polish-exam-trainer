# Переезд на другой сервер (Oracle → OVHcloud VPS-1 или любой другой)

Главное правило: **два бота с одним токеном одновременно не работают.** Telegram отдаёт
обновления только одному получателю, у второго в логе будет `TelegramConflictError`, а
сообщения пользователей потеряются. Поэтому порядок такой: старый бот остановлен и удалён,
только потом запускается новый.

Время простоя: обычно 10–20 минут. Пользователи в это время не получают ответов.

## 1. Подготовить новый сервер (старый ещё работает)

Пройдите [deploy.md](deploy.md) до шага 10 включительно: Docker, код, `mkdir -p backups questions`,
`.env`, вопросы. **Шаг 11 (запуск) не делайте.**

- `BOT_TOKEN` тот же, production-бот не меняется.
- `POSTGRES_PASSWORD` новый.
- `BACKUP_AGE_RECIPIENT` тот же, ключ на компьютере не меняется.

Для OVHcloud: пользователь по умолчанию может быть не `ubuntu`. Смотрите в письме OVHcloud
или в панели и подставляйте его вместо `ubuntu`. Перед покупкой проверьте, какую архитектуру
даёт VPS-1 (обычно amd64): образы собираются и под amd64, и под arm64.

## 2. Остановить старого бота

На **старом** сервере:

```bash
cd ~/polish-exam-trainer
docker compose -f docker-compose.prod.yml stop bot
docker compose -f docker-compose.prod.yml rm -f bot
docker compose -f docker-compose.prod.yml ps        # bot в списке быть не должно
```

`rm` нужен, потому что у контейнера `restart: always`: остановленный, но не удалённый
контейнер снова запустится после перезагрузки сервера.

## 3. Последняя копия на старом сервере

```bash
docker compose -f docker-compose.prod.yml run --rm --entrypoint sh backup /scripts/backup.sh
ls -t backups/*.dump | head -1      # имя свежей копии
```

В выводе должно быть `restore-check: OK`.

## 4. Перенести копию

С **вашего компьютера** (PowerShell). Копия идёт через SSH, по дороге зашифрована:

```powershell
mkdir $HOME\migration
scp ubuntu@<СТАРЫЙ_IP>:polish-exam-trainer/backups/bot-<ДАТА>.dump $HOME\migration\
scp $HOME\migration\bot-<ДАТА>.dump <пользователь>@<НОВЫЙ_IP>:polish-exam-trainer/backups/
scp ubuntu@<СТАРЫЙ_IP>:polish-exam-trainer/deletions/marks.jsonl $HOME\migration\
scp $HOME\migration\marks.jsonl <пользователь>@<НОВЫЙ_IP>:polish-exam-trainer/deletions/
```

`marks.jsonl` это отметки `/delete_me`. В `.env` нового сервера нужен тот же `DELETION_HMAC_KEY`,
что на старом.

### Старого сервера нет (Oracle забрал машину)

Возьмите самую свежую зашифрованную копию с компьютера и расшифруйте её:

```powershell
ls $HOME\PolishExamBackups\*.dump.age | sort LastWriteTime | select -Last 1
age --decrypt --identity $HOME\.age\polish-exam-backup.txt --output $HOME\migration\bot.dump $HOME\PolishExamBackups\bot-<ДАТА>.dump.age
scp $HOME\migration\bot.dump <пользователь>@<НОВЫЙ_IP>:polish-exam-trainer/backups/bot-<ДАТА>.dump
```

Отметки `/delete_me` той же даты (`deletions-<ДАТА>.jsonl.age`) тоже расшифруйте и положите на
новый сервер. `DELETION_HMAC_KEY` в `.env` возьмите из второй копии ключей (deploy.md, шаг 8а):

```powershell
age --decrypt --identity $HOME\.age\polish-exam-backup.txt --output $HOME\migration\marks.jsonl $HOME\PolishExamBackups\deletions-<ДАТА>.jsonl.age
scp $HOME\migration\marks.jsonl <пользователь>@<НОВЫЙ_IP>:polish-exam-trainer/deletions/marks.jsonl
Remove-Item $HOME\migration\bot.dump, $HOME\migration\marks.jsonl
```

Данные с момента этой копии до пропажи сервера потеряны (до суток). Так же могут потеряться
удаления `/delete_me` за это время: такие люди вернутся (риск принят владельцем).

## 5. Восстановить на новом сервере

На **новом** сервере:

```bash
cd ~/polish-exam-trainer
docker compose -f docker-compose.prod.yml up -d --build postgres redis
docker compose -f docker-compose.prod.yml build backup
docker compose -f docker-compose.prod.yml run --rm --entrypoint sh backup \
  /scripts/restore.sh /backups/bot-<ДАТА>.dump
```

Сначала скрипт проверит копию пробным восстановлением, потом заменит пустую базу.
В конце будет `restore: done`.

## 6. Проверить перед запуском

```bash
docker compose -f docker-compose.prod.yml exec postgres psql -U bot -d bot -c \
  "select (select count(*) from users) users, (select count(*) from purchases) purchases, (select version_num from alembic_version) migration;"
```

Числа должны совпасть со старым сервером, а для пропавшего сервера с последней копией.

## 7. Запустить

Убедитесь ещё раз, что старый бот удалён (шаг 2), затем на новом сервере:

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml logs -f bot
```

- В логе `Start polling` и нет `TelegramConflictError`.
- Вам пришло «✅ Бот запущен (production)».
- В Telegram: `/start`, `/stats` (цифры как раньше), `/purchases`.
- `docker compose -f docker-compose.prod.yml logs backup`: `backup: done`.

## 8. Перенастроить копии на компьютере

```powershell
.\scripts\windows\install-backup-task.ps1 -Server <пользователь>@<НОВЫЙ_IP> -AgeKey "$HOME\.age\polish-exam-backup.txt"
Start-ScheduledTask -TaskName PolishExamTrainer-Backups
Get-Content $HOME\PolishExamBackups\pull.log -Tail 5
Remove-Item -Recurse $HOME\migration      # незашифрованная копия больше не нужна
```

## 8а. Внешнее хранилище (при переезде на OVH)

Настройте его на новом сервере по [deploy.md](deploy.md), шаг 13в, и проверьте строку
`backup: external copy`. Предпродажу включайте только после этого: без свежих копий и на
компьютере, и во внешнем хранилище новые продажи остаются закрытыми.

## 9. Убрать старый сервер

Подождите неделю. Если всё в порядке:

1. на старом сервере `docker compose -f docker-compose.prod.yml down`;
2. GitHub → Settings → Deploy keys: удалите ключ старого сервера;
3. удалите машину в консоли Oracle (**Terminate**, с удалением boot volume).

## Если по ошибке запущены два бота

В логах `TelegramConflictError`. Немедленно остановите и удалите бота на **старом** сервере
(шаг 2). Данные, которые старый бот успел записать после копии, в новую базу не попали:
проверьте `/purchases` на обоих и при расхождении напишите разработчику до любых возвратов.
