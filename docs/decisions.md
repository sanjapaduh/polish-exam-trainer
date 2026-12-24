# Decisions

## 1. Why a Telegram bot

The target users (Ukrainian, Belarusian and Russian-speaking residents of Poland) already use Telegram
every day, and expat communities live in Telegram groups. A bot needs no install, no sign-up and no
separate website, and a result card can be forwarded to a group chat in one tap, which is the main
growth channel. A mobile app or a web cabinet would add cost before the idea is validated.

## 2. Why Telegram Stars for payments

Telegram requires digital goods sold inside a bot to be paid in Telegram Stars (currency `XTR`).
Card, BLIK or Stripe payments for in-bot digital access would break the platform rules and put the bot
at risk. Stars also give one-tap payment without entering card details, and refunds go through the
Bot API (`refundStarPayment`). The trade-off is a platform fee and a slower payout, which is acceptable
for validating demand. The price in Stars lives in settings, not in code.

## 3. Why AI writing feedback is hidden behind `WritingEvaluator`

The AI provider is the least stable part of the system: prices, models and APIs change. The bot depends
only on a small `WritingEvaluator` interface that returns a validated result. This allows us to
switch providers without touching handlers, to test the whole writing flow with a fake evaluator and
no network, and to keep privacy rules (no names or Telegram IDs in prompts) in one place.
