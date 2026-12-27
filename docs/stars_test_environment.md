# Проверка оплаты Stars на тестовом боте за 1 звезду

Проверка идёт в **обычном** Telegram на отдельном тестовом боте. Звёзды настоящие, поэтому
цена 1 ⭐, а после оплаты звезда возвращается.

> Тестовый сервер Telegram не используем: номера `99966XYYYY` с кодом `22222` отключены
> (https://github.com/tdlib/td/issues/3083), хотя документация их ещё описывает.
> `TELEGRAM_TEST_ENVIRONMENT` остаётся `false`.

## 1. Тестовый бот

В обычном @BotFather: `/newbot`. Токен этого бота нужен только для проверки, рабочий токен
сюда не подставляйте. Для кнопки «Отправить другу»: `/setinline` и `/setinlinefeedback` → `100%`.

## 2. Настройки

В `.env` только на вашем компьютере (сохраните копию, чтобы потом вернуть):

```
BOT_TOKEN=<токен тестового бота>
ENVIRONMENT=development
TELEGRAM_TEST_ENVIRONMENT=false
PRESALE_ENABLED=true
PRICE_STARS=1
ADMIN_IDS=[<ваш Telegram ID>]
SUPPORT_CONTACT=@<контакт поддержки>
```

Проверка без вывода секретов:

```
uv run python -c "from polish_exam_trainer.config import Settings as S; s=S(); print('env', s.environment, '| test server', s.telegram_test_environment, '| presale', s.presale_enabled, '| sales', s.sales_enabled, '| price', s.price_stars, '| admins', len(s.admin_ids), '| support', bool(s.support_contact))"
```

Ожидается: `env development | test server False | presale True | sales False | price 1 | admins 1 | support True`.

Запуск: `docker compose up --build`. Ошибки при запуске:

| Признак | Причина |
|---|---|
| `401 Unauthorized` | неверный токен |
| `409 Conflict` | этот бот уже запущен в другом месте или у него включён webhook |

## 3. Сценарии

Таблица покупок для проверки после каждого шага:

```powershell
docker compose exec postgres psql -U bot -d bot -c "select id, user_id, telegram_user_id, status, refund_reason, session_code, access_until from purchases order by id;"
```

**Оплата**

1. `/start`, язык, согласие.
2. `/buy`: предзаказ со стартом 01.02.2027, ценой 1 ⭐ и фразой «Возвращаются Stars, а не деньги».
3. Выберите сессию, нажмите «Принимаю условия», появится счёт на 1 ⭐. Оплатите.
4. Бот пишет «Предзаказ оплачен…». В таблице строка со `status = paid`.
5. `/purchases`: «оплачено 1».

**Возврат администратором**

1. `select telegram_payment_charge_id from purchases order by id desc limit 1;`
2. `/refund <charge_id>`: ответ «Возврат: refunded», звезда вернулась на баланс, в таблице
   `status = refunded`.
3. Тот же `/refund` ещё раз: «Возврат: already_refunded», второго возврата нет.

**Возврат покупателем** (необязательно, ещё 1 ⭐)

1. Снова `/buy` и оплата. Условия второй раз не спрашиваются.
2. `/paysupport` → «Вернуть Stars»: «Stars возвращены. Доступ закрыт.», `refund_reason = user`.

**/delete_me с действующей покупкой** (необязательно, ещё 1 ⭐)

1. Оплатите ещё раз, затем `/delete_me` → «Удалить всё равно».
2. Бот сначала возвращает звезду, затем удаляет профиль: `status = refunded`,
   `refund_reason = delete_me`, `user_id` пустой, `telegram_user_id` сохранён.

Повторную доставку одного и того же платежа вручную не воспроизвести. Её проверяют автотесты
`test_repeated_successful_payment_is_ignored` и `test_successful_payment_twice_creates_one_purchase`.

## 4. После проверки

Верните свой `.env` из копии. Перед запуском для клиентов в `.env` сервера:

- `BOT_TOKEN`: рабочий бот, не тестовый;
- `PRICE_STARS=500` (или уберите строку: 500 по умолчанию);
- `SUPPORT_CONTACT`: настоящий контакт;
- `/terms`: условия проверены юристом;
- `PRESALE_ENABLED=true` только когда решите открыть предзаказ.
