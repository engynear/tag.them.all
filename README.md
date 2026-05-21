# TagThemAll

Telegram-бот на чистом Python (без `python-telegram-bot`): long polling через `urllib`, хранит список участников в `data.json`.

## Что делает

- В группе на сообщение с `@all` отвечает **реплаем** и тегает всех из своего списка.
- Список задаёте вы: `/setmembers @user1 @user2 ...`
- Дальше бот сам дополняет список по событиям вступления/выхода (`chat_member` и `new_chat_members` / `left_chat_member`).

## Требования

1. Создайте бота у [@BotFather](https://t.me/BotFather), получите токен.
2. Добавьте бота в **группу** (лучше supergroup).
3. Сделайте бота **администратором** — иначе Telegram не пришлёт `chat_member` апдейты о входе/выходе.
4. В BotFather отключите **Privacy Mode** (`/setprivacy` → Disable), если хотите, чтобы бот видел все сообщения с `@all`, а не только команды и упоминания бота.

## Запуск

### Docker (рекомендуется)

```bash
cp .env.example .env
# отредактируйте .env — вставьте BOT_TOKEN

docker compose up -d --build
docker compose logs -f bot
```

Данные бота сохраняются в каталоге `./data/` на хосте (`data.json` внутри volume).

Остановка:

```bash
docker compose down
```

Только Docker без Compose:

```bash
docker build -t tagthemall .
docker run -d --name tagthemall-bot --restart unless-stopped \
  -e BOT_TOKEN="ваш_токен" \
  -v "$(pwd)/data:/app/data" \
  tagthemall
```

### Локально

```bash
export BOT_TOKEN="ваш_токен"
python3 bot.py
```

Или через `.env` (вручную подставьте переменные):

```bash
set -a && source .env && set +a && python3 bot.py
```

## Команды в группе

| Команда | Описание |
|--------|----------|
| `/setmembers @a @b` | Заменить список участников |
| `/addmembers @a` | Добавить в список |
| `/removemembers @a` | Убрать из списка |
| `/members` | Показать текущий список |
| `/help` | Справка |

В любом сообщении напишите `@all` — бот отметит всех из списка ответом на это сообщение.

## Данные

Файл `data.json` (путь задаётся `DATA_PATH`):

- `offset` — для long polling
- `chats.<chat_id>.members` — участники: `user_id`, `username`, `first_name`

После первого входа/выхода человека в чате у записи появится `user_id`, и упоминание станет кликабельным даже без username.

## Ограничения Telegram

- Сообщение не длиннее ~4096 символов; при очень большом списке бот обрежет ответ.
- Упоминание по `user_id` работает только для людей, которые есть в чате.
- Пользователи без username изначально задаются как `@name`; после любого `chat_member` апдейта подтянется `user_id`.
