# Деплой Code Review Bot на AWS

Нижче — рекомендована схема для цього бота: **RDS PostgreSQL + ECS Fargate + ALB**
(режим вебхука). Альтернатива для швидкого старту — EC2 + Docker.

## 1. База даних: Amazon RDS for PostgreSQL

1. Створіть інстанс `db.t4g.micro` (PostgreSQL 16), у приватних підмережах.
2. Security group: вхід на 5432 лише з security group сервісу бота.
3. Запишіть рядок підключення:
   ```
   DATABASE_URL=postgresql://bot_user:ПАРОЛЬ@db-xxxx.eu-central-1.rds.amazonaws.com:5432/code_review
   ```
4. Увімкніть автоматичні бекапи (7 днів) і шифрування сховища.

Бот сам створює таблиці під час старту (`db.init_schema`), окремі міграції не потрібні.

## 2. Образ контейнера

```bash
docker build -t code-review-bot .
```

Dockerfile ставить лише `psycopg` (драйвер PostgreSQL), решта — стандартна бібліотека.

## 3. ECR + ECS Fargate

1. Створіть репозиторій ECR і завантажте образ:
   ```bash
   aws ecr create-repository --repository-name code-review-bot
   aws ecr get-login-password | docker login --username AWS --password-stdin <account>.dkr.ecr.<region>.amazonaws.com
   docker tag code-review-bot:latest <account>.dkr.ecr.<region>.amazonaws.com/code-review-bot:latest
   docker push <account>.dkr.ecr.<region>.amazonaws.com/code-review-bot:latest
   ```
2. Створіть Cluster і Task Definition (0.25 vCPU, 0.5 GB — достатньо).
3. Змінні середовища Task Definition:
   ```
   BOT_TOKEN=...
   DATABASE_URL=postgresql://...
   ADMIN_TELEGRAM_IDS=...
   ADMIN_PASSWORD=...
   REVIEWER_INVITE_CODE=...
   WEBHOOK_BASE=https://bot.example.com
   WEBHOOK_SECRET=<довгий випадковий рядок>
   PORT=8080
   ```
   Секрети краще зберігати в **AWS Secrets Manager** і підключати через `secrets`.
4. Service: 1 задача, health-check `/health`, автоперезапуск.

## 4. Домен і HTTPS

1. ACM-сертифікат для `bot.example.com`.
2. ALB: listener 443 → target group (порт 8080), перевірка `/health`.
3. Route 53 A-запис на ALB.
4. Після старту бот сам викликає `setWebhook` на
   `https://bot.example.com/webhook/<WEBHOOK_SECRET>`.

Telegram надсилає заголовок `X-Telegram-Bot-Api-Secret-Token`; сервер відхиляє
запити з невірним секретом (403).

## 5. Файли

Локально файли лежать у `UPLOAD_DIR`. У Fargate диск ефемерний, тому для
постійного зберігання:
- EFS, змонтований у `/app/data` (простіше), або
- S3: замініть `storage.save_upload` на завантаження в бакет.

## 6. Перевірка після деплою

```bash
curl https://bot.example.com/health     # -> ok
```
У Telegram: `/start` → вхід → подання роботи → рішення рев'юера.

## 7. Оновлення

```bash
docker build -t code-review-bot . && docker push ...
aws ecs update-service --cluster code-review --service bot --force-new-deployment
```

## 8. Що варто додати перед продакшеном

- AWS WAF на ALB (обмеження частоти запитів);
- CloudWatch Logs + алерти на 5xx;
- ротація `WEBHOOK_SECRET` і паролів;
- резервне копіювання БД і тестове відновлення.
