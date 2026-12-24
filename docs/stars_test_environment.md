# Проверка оплаты Stars в тестовой среде Telegram

Тестовая среда Telegram полностью отделена от обычной: свои аккаунты, свой @BotFather, свои
боты и токены. Telegram пишет: «You can freely test payments in Telegram Stars by connecting
your bot to Telegram's dedicated test environment»
(https://core.telegram.org/bots/payments-stars). Бот обращается к ней по адресу
`https://api.telegram.org/bot<token>/test/<метод>`.

> В production тестовая среда невозможна: при `TELEGRAM_TEST_ENVIRONMENT=true` и
> `ENVIRONMENT=production` бот не запустится.

## 1. Тестовый аккаунт

Документация Telegram (https://core.telegram.org/bots/features#testing-your-bot):

- **Telegram Desktop:** ☰ Settings → зажмите Shift + Alt, нажмите правой кнопкой «Add Account» →
  «Test Server».
- **iOS:** нажмите 10 раз на значок Settings → Accounts → Login to another account → Test.
- **macOS:** нажмите 10 раз на значок Settings (откроется Debug Menu), ⌘ + клик по «Add Account».
- Android в документации не описан.

Нужен номер телефона. Это новый аккаунт: ваш обычный аккаунт и обычные боты там не видны.

## 2. Тестовый бот

1. В тестовом аккаунте откройте @BotFather и создайте бота: `/newbot`. Токен будет новый.
2. Для кнопки «Отправить другу» там же: `/setinline` и `/setinlinefeedback` → `100%`.

## 3. Настройки

В `.env` (только на вашем компьютере, не на сервере):

```
BOT_TOKEN=<токен тестового бота>
ENVIRONMENT=development
TELEGRAM_TEST_ENVIRONMENT=true
PRESALE_ENABLED=true
ADMIN_IDS=[]
```

Запустите `docker compose up --build`. В логе будет предупреждение
`Using Telegram's TEST environment`.

Напишите боту `/start` с тестового аккаунта и дайте согласие. Узнайте свой ID в тестовой среде
(он отличается от обычного):

```powershell
docker compose exec postgres psql -U bot -d bot -c "select telegram_id from users;"
```

Впишите его в `ADMIN_IDS=[...]` и перезапустите бота.

## 4. Сценарии

Таблица покупок для проверки после каждого шага:

```powershell
docker compose exec postgres psql -U bot -d bot -c "select id, user_id, telegram_user_id, status, refund_reason, session_code, access_until from purchases order by id;"
```

**Оплата**

1. `/buy`: предзаказ со стартом 01.02.2027, ценой 500 ⭐ и фразой «Возвращаются Stars, а не деньги».
2. Выберите сессию, нажмите «Принимаю условия», появится счёт.
3. Оплатите. Если Telegram попросит данные настоящей банковской карты, **остановитесь**:
   документация не описывает, как пополняются тестовые Stars, и настоящие деньги тратить не нужно.
4. Бот пишет «Предзаказ оплачен…». В таблице строка со `status = paid`.
5. `/purchases`: «оплачено 1».

**Возврат**

1. `/paysupport`: срок возврата и кнопка «Вернуть Stars».
2. Нажмите её: «Stars возвращены. Доступ закрыт.»
3. В таблице `status = refunded`, `refund_reason = user`.
4. `/purchases`: «возвращено 1».

**Повторная покупка**

1. Снова `/buy`, сессия, оплата. Условия второй раз не спрашиваются.
2. В таблице новая строка `paid`, старая осталась `refunded`.
3. Повторная доставка того же платежа (Telegram иногда присылает событие дважды) вручную не
   воспроизводится; её проверяют автотесты `test_repeated_successful_payment_is_ignored` и
   `test_successful_payment_twice_creates_one_purchase`.

**/delete_me с действующей покупкой**

1. `/delete_me`: предупреждение, что доступ пропадёт, и три кнопки.
2. «Удалить всё равно»: бот сначала возвращает Stars, затем удаляет профиль.
3. В таблице у последней покупки `status = refunded`, `refund_reason = delete_me`,
   `user_id` пустой, `telegram_user_id` сохранён.
4. `select count(*) from users;` → 0.

**Админ-возврат** (необязательно): оплатите ещё раз и отправьте `/refund <charge_id>`.
`charge_id` можно взять из
`select telegram_payment_charge_id from purchases order by id desc limit 1;`.

## 5. После проверки

Верните в `.env` обычный токен, `TELEGRAM_TEST_ENVIRONMENT=false` и `PRESALE_ENABLED=false`.
