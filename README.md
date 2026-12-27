# Telegram NFT Offer Manager

A small Telegram bot for composing and tracking NFT-related proposals with a stated Stars amount.

## Important limitations

This project **does not create official Telegram NFT offers, transfer collectible gifts, or charge/pay Telegram Stars**. Telegram's regular Bot API does not expose a general method for a bot to create arbitrary collectible-gift purchase offers or transfer gifts from a user's account. The Accept button only records the recipient's response in this bot and notifies the administrator.

The Stars amount is proposal text only. It is not escrow, payment, or a guaranteed payout. No Stars or TON are spent by this bot.

Use this only for transparent, voluntary proposals. Do not impersonate Telegram system messages or mislead recipients into thinking the proposal is an official Telegram offer.

## Setup

1. Create a bot with `@BotFather` and copy its token.
2. Find your numeric Telegram user ID.
3. In the GitHub repository, open **Settings → Secrets and variables → Actions**.
4. Add:
   - `BOT_TOKEN` — your bot token
   - `ADMIN_IDS` — your numeric Telegram user ID
5. The included GitHub Actions workflow checks dependencies and Python syntax. It does **not** keep a bot running continuously.
6. To run continuously, deploy the Dockerfile to a hosting service that supports persistent processes and set the same environment variables there.

## Commands

- `/start` — start the bot
- `/new` — administrator creates a proposal
- `/offers` — administrator views recent proposals
- `/help` — usage information

For automatic private delivery, the recipient must provide a numeric Telegram ID and must have started the bot first. Telegram bots cannot initiate a private chat with an arbitrary username.

## Local run

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env, then:
python bot.py
```
