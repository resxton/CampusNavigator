# Деплой VKRB Navigator на арендованный сервер

Пошаговый план развёртывания бэкенда и веб-редактора на VPS с HTTPS под доменом.

---

## 1. Что покупать

### Сервер

| Параметр | Рекомендация                              | Почему                                         |
| -------- | ----------------------------------------- | ---------------------------------------------- |
| RAM      | **2 ГБ** (минимум 1 ГБ)                   | Postgres + MinIO + FastAPI + nginx помещаются  |
| vCPU     | 1 (можно 2 для запаса)                    | Нагрузка лёгкая, узкое место не процессор      |
| SSD      | **40 ГБ**                                 | БД ~100 МБ, MinIO растёт от планов (~1 ГБ на корпус) |
| Трафик   | 1 ТБ/мес                                  | С запасом                                      |
| OS       | **Ubuntu 24.04 LTS**                      | Стандарт, длинная поддержка, Docker «из коробки»|

**Провайдеры** (в порядке цена/качество):

- **Hetzner Cloud** — CX22 за ~5 €/мес (~500 ₽), DE/FI. Лучшее соотношение, но Германия.
- **Selectel** — РФ, от ~400 ₽/мес. Если важна юрисдикция.
- **Timeweb / Beget / VDSina** — РФ, от ~250 ₽/мес. Дёшево, для учебных задач норм.
- **DigitalOcean** — $6/мес ($4 хватит, но Hetzner лучше за ту же цену).

Для защиты диплома — **Hetzner CX22** оптимально. Если хочется РФ-юрисдикцию — **Selectel Cloud**.

### Домен

**Нужен.** Без него:
- Бесплатные HTTPS-сертификаты (Let's Encrypt) на голый IP не выдают.
- В iOS-приложении придётся жить с ATS-исключениями (не пройдёт ревью App Store).
- Защита диплома: проект «по адресу `https://navigator.example.com`» звучит сильнее, чем `http://195.19.46.160`.

**Где взять:**
- **reg.ru** — `.ru` ~200 ₽/год, `.tech`/`.app` ~600 ₽/год.
- **Бесплатно**: `duckdns.org`, `freedns.afraid.org` — поддомены, для учебного проекта прокатит.

---

## 2. Подготовка кода перед деплоем

### 2.1. Защита `/admin/*` — сделано

~~Сейчас админ-эндпоинты открыты~~ — было так, пока не завели роль администратора:

- В `User` добавлено поле `is_admin` (колонка есть в baseline-миграции Alembic, для БД до Alembic её добавляет `run_migrations()` в [migrate.py](backend/app/db/migrate.py); применяется сама при старте контейнера).
- Новая зависимость `get_current_admin` в [deps.py](backend/app/api/deps.py) — Bearer-токен **и** `is_admin=true`.
- Она навешена на все 6 admin-роутеров (`locations.py`, `objects.py`, `object_types.py`, `plans.py`, `media.py`, `graph.py`) через `dependencies=[Depends(get_current_admin)]`.

Важно: **простого `get_current_user` было бы недостаточно** — `/auth/register` публичный (нужен мобильному приложению), и без проверки `is_admin` любой самостоятельно зарегистрированный пользователь получил бы полный доступ на запись в `/admin/*`.

Веб-редактор ([frontend/src](frontend/src)) теперь тоже требует логина — добавлен `LoginGate`, токен хранится в `localStorage`, шлётся как `Authorization: Bearer` на каждый запрос ([api.ts](frontend/src/api.ts)). При 401/403 токен сбрасывается и снова показывается форма входа. Это чинит именно тот случай, который раньше был обходом в этом шаге ("если фронт ещё не отправляет токен").

Кого назначить админом — см. шаг 3.7.

### 2.2. Сильные секреты в `.env`

В корне создать `.env.production` (НЕ коммитить):

```dotenv
PUBLIC_HOST=navigator.example.com
PUBLIC_BASE_URL=https://navigator.example.com
PUBLIC_SECURE=true

POSTGRES_PASSWORD=$(openssl rand -base64 32)
MINIO_ROOT_USER=$(openssl rand -hex 16)
MINIO_ROOT_PASSWORD=$(openssl rand -base64 32)
JWT_SECRET_KEY=$(openssl rand -hex 32)

# Необязательно: ключ OpenRouteService для расчёта уличных переходов (backend/README.md, «Уличные переходы»).
# Считает только наружные пары (внутренние — вручную). Без него POST /admin/outdoor-links/recompute отвечает 503; уже посчитанные переходы работают и без ключа.
ORS_API_KEY=<ключ из кабинета openrouteservice.org>
```

Сгенерировать значения и подставить руками. **Сохрани их в менеджере паролей.**

### 2.3. Закрыть служебные порты от внешнего мира

В [docker-compose.yml](docker-compose.yml) убрать публикацию портов БД и MinIO-консоли:

```yaml
db:
  # ports:                        ← УДАЛИТЬ
  #   - "5432:5432"

minio:
  # ports:                        ← УДАЛИТЬ (или оставить, но закрыть firewall'ом)
  #   - "9001:9001"
```

Postgres и MinIO останутся доступны только внутри docker-сети для `api`-контейнера.

### 2.4. nginx → Caddy (опционально, но рекомендую)

Caddy умеет автоматически выпускать и обновлять Let's Encrypt-сертификаты — это +1 строчка вместо certbot + cron.

Заменить сервис `nginx` в `docker-compose.yml` на:

```yaml
caddy:
  image: caddy:2-alpine
  ports:
    - "80:80"
    - "443:443"
  volumes:
    - ./Caddyfile:/etc/caddy/Caddyfile:ro
    - ./frontend/dist:/usr/share/caddy:ro
    - caddy_data:/data
    - caddy_config:/config
  depends_on:
    - api
    - minio
```

Создать `Caddyfile` в корне:

```caddy
{$PUBLIC_HOST} {
    encode gzip

    handle_path /plans/* {
        reverse_proxy minio:9000
    }

    @api {
        path /admin/* /mobile/* /auth/* /health /docs /redoc /openapi.json
    }
    reverse_proxy @api api:8000

    root * /usr/share/caddy
    try_files {path} /index.html
    file_server
}
```

И добавить volume:
```yaml
volumes:
  caddy_data:
  caddy_config:
```

При первом запуске Caddy сам получит сертификат от Let's Encrypt — никаких ручных certbot-операций.

### 2.5. iOS-клиент

В [APIClient.swift](../NavigatorPrototype/NavigatorPrototype/Data/Network/APIClient.swift):

```swift
let base = URL(string: "https://navigator.example.com")!
```

Удалить ATS-исключения для локальных IP в [Info.plist](../NavigatorPrototype/NavigatorPrototype/Info.plist) — с HTTPS-доменом они больше не нужны.

---

## 3. Развёртывание (пошагово)

Предполагаем: сервер арендован, у тебя есть IP и root-пароль (или ключ).

### 3.1. Первый вход и базовая защита

```bash
ssh root@<server-ip>
```

Сменить пароль:
```bash
passwd
```

Создать обычного юзера (не работать под root):
```bash
adduser deploy
usermod -aG sudo deploy
```

Скопировать SSH-ключ на сервер (с **локальной** машины):
```bash
ssh-copy-id deploy@<server-ip>
```

Запретить вход по паролю и под root. В `/etc/ssh/sshd_config`:
```
PermitRootLogin no
PasswordAuthentication no
```
Перезапустить SSH:
```bash
sudo systemctl reload ssh
```

**Проверить**, что вход по ключу под `deploy` работает (новый терминал!), прежде чем закрывать root-сессию.

### 3.2. Firewall (UFW)

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status verbose
```

### 3.3. Защита от перебора SSH

```bash
sudo apt update && sudo apt install -y fail2ban
sudo systemctl enable --now fail2ban
```

Дефолтная конфигурация бьёт по SSH — этого достаточно.

### 3.4. Docker

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
exit       # перелогиниться чтобы группа docker применилась
ssh deploy@<server-ip>
docker compose version
```

### 3.5. DNS

В личном кабинете провайдера домена создать A-запись:

| Тип | Имя       | Значение         | TTL |
| --- | --------- | ---------------- | --- |
| A   | navigator | `<server-ip>`    | 300 |

(или просто `@` для apex-домена)

Проверить распространение (может занять до часа):
```bash
dig navigator.example.com +short
```

### 3.6. Клонирование и запуск

```bash
sudo apt install -y git
git clone <repo-url> ~/vkrb
cd ~/vkrb
```

Создать `.env`:
```bash
nano .env       # вставить .env.production из шага 2.2
```

Собрать фронт (npm нужен временно, можно потом удалить):
```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo bash -
sudo apt install -y nodejs
cd frontend && npm ci && npm run build && cd ..
```

Запустить:
```bash
docker compose up -d --build
docker compose logs -f api    # ловим ошибки старта
```

Через 1-2 минуты Caddy получит сертификат. Проверка:
```bash
curl -sI https://navigator.example.com/docs | head -3
```

Должен быть `HTTP/2 200`.

### 3.7. Создать админ-пользователя

```bash
curl -X POST https://navigator.example.com/auth/register \
  -H "Content-Type: application/json" \
  -d '{"first_name":"Admin","last_name":"Admin","email":"admin@example.com","password":"<сильный-пароль>"}'
```

Запиши пароль. `/auth/register` даёт обычного пользователя без прав на `/admin/*` — намеренно, чтобы регистрация нельзя было использовать для самоназначения админом. Выдать права:

```bash
docker compose exec db psql -U postgres -d vkrb \
  -c "UPDATE \"user\" SET is_admin = true WHERE email = 'admin@example.com';"
```

Логиниться можно в редакторе (там теперь форма логина) или через `/auth/login`.

---

## 4. После деплоя

### 4.1. Автобэкап БД

Скопировать `scripts/backup_db.sh` уже есть в репе. Поставить cron:

```bash
crontab -e
```

Добавить:
```cron
0 4 * * * /home/deploy/vkrb/scripts/backup_db.sh >> /home/deploy/backups/vkrb/backup.log 2>&1
```

Подробности — в [backend/BACKUP.md](backend/BACKUP.md).

**Дополнительно**: настроить копирование дампов на удалённое хранилище (rsync на Yandex Cloud Storage / в свой Dropbox / Google Drive через rclone). Локальный бэкап на той же машине не спасёт от падения диска.

### 4.2. Логи

```bash
docker compose logs -f api          # бэк
docker compose logs -f caddy        # запросы и сертификаты
docker compose logs --tail=200 db   # ошибки БД
```

Для долгосрочного хранения — добавить ротацию docker-логов в `/etc/docker/daemon.json`:

```json
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3"
  }
}
```

Затем `sudo systemctl restart docker`.

### 4.3. Обновления

```bash
cd ~/vkrb
git pull
cd frontend && npm run build && cd ..
docker compose up -d --build
```

Безопасно: сначала бэкап (`./scripts/backup_db.sh`), потом обновление.

### 4.4. Мониторинг (опционально)

- **UptimeRobot** — бесплатно, проверяет URL каждые 5 минут, шлёт алерт на почту/Telegram.
- **Healthchecks.io** — бесплатно, ставится в crontab бэкапа: «не было пинга 25 часов → алерт».

---

## 5. Чек-лист безопасности (финальная сверка)

- [ ] SSH под root запрещён, парольная авторизация отключена
- [ ] UFW: открыты только 22, 80, 443
- [ ] fail2ban запущен
- [ ] Postgres и MinIO не торчат наружу (нет `ports:` в compose)
- [ ] `.env` с сильными секретами, не в git
- [ ] `JWT_SECRET_KEY` = 64 hex-символа, уникальный
- [ ] `/admin/*` требует JWT
- [ ] HTTPS работает, сертификат валидный
- [ ] Создан реальный admin-пользователь, тестовых учёток нет
- [ ] Cron на бэкап БД настроен
- [ ] iOS-клиент стучится в https://, ATS-исключения убраны
- [ ] UptimeRobot или аналог мониторит uptime

---

## 6. Деплой iOS-приложения в TestFlight

TestFlight нужен чтобы давать тестерам (комиссия, научник, друзья) ставить приложение без подключения к Xcode и кабелю. До 100 внутренних тестеров без модерации Apple, до 10 000 внешних — через публичную ссылку, но первая сборка каждой версии проходит ~24-часовое ревью.

### 6.1. Apple Developer Account

**Платный, обязательно: $99/год** (~9 000 ₽ единоразово).

- Регистрация: [developer.apple.com/programs](https://developer.apple.com/programs/)
- Нужен Apple ID, паспортные данные, банковская карта
- Оплата проходит не всегда с российских карт — приготовь зарубежную (Wise, Тинькофф Black за рубежом) или попроси у друга
- Активация занимает 24-48 часов (Apple проверяет данные)

Без платного аккаунта TestFlight **недоступен** — есть только локальная подпись на 7 дней (надо переподписывать каждую неделю), и это не подходит даже для защиты диплома.

### 6.2. Bundle ID и App ID

Bundle ID — уникальный идентификатор приложения в формате обратного домена.

1. Зайди в [developer.apple.com](https://developer.apple.com) → Certificates, IDs & Profiles → Identifiers
2. `+` → App IDs → App → Continue
3. Description: `VKRB Navigator`
4. Bundle ID: `com.yourname.vkrb.navigator` (или любой свой, но домен должен «принадлежать» тебе семантически)
5. Capabilities: для нашего приложения **ничего включать не надо** — нет push, нет sign-in-with-apple, нет HealthKit
6. Register

В Xcode-проекте (`NavigatorPrototype/project.yml` или Target settings) указать тот же Bundle ID. Если используете XcodeGen — отредактируй `project.yml`, потом `make generate`.

### 6.3. Запись приложения в App Store Connect

[appstoreconnect.apple.com](https://appstoreconnect.apple.com) → My Apps → `+` → New App.

Заполнить:

- Platforms: **iOS**
- Name: `VKRB Navigator` (можно потом менять)
- Primary Language: Russian
- Bundle ID: выбрать тот, что зарегистрировал
- SKU: любой уникальный идентификатор внутри твоего аккаунта (например `vkrb-navigator-001`)
- User Access: Full Access

После создания — приложение появится в списке. Сборки сюда ещё не загружены.

### 6.4. Метаданные для TestFlight

В разделе **TestFlight** новой записи приложения:

1. **Test Information** — обязательно для внешнего тестирования:
   - **Beta App Description**: «Навигационное приложение для университетского кампуса МГТУ им. Н.Э. Баумана. Поиск аудиторий, построение маршрутов между корпусами с учётом доступности.»
   - **Email** — контакт для обратной связи
   - **Privacy Policy URL** — обязательно даже для TestFlight, если планируется внешнее тестирование. Размести страничку на своём домене: `https://navigator.example.com/privacy.html`. Достаточно простого текста: какие данные собираете (email, имя, ничего больше), что не передаёте третьим лицам.
   - **License Agreement** — можно стандартный от Apple, не трогать.

2. **Test Information → What to Test** — что показать тестерам в этой версии (заполняется при каждой загрузке): «Первая бета-версия. Проверить поиск аудиторий, построение маршрута, отображение этажей.»

### 6.5. Подпись и сертификаты

В Xcode → Target → Signing & Capabilities:

1. Team — выбрать свой Developer Team
2. **Automatically manage signing** — оставить включённым. Xcode сам создаст сертификаты и provisioning profiles.

Если ругается «No matching provisioning profile»:

- Убедись, что Bundle ID совпадает с тем, что в App ID
- Refresh: Xcode → Settings → Accounts → Manage Certificates → `+` → Apple Distribution

### 6.6. Иконка и Launch Screen

Apple **не примет сборку** без полного набора иконок.

- Иконка 1024×1024 px (PNG, без альфы, без скруглений) — в `Assets.xcassets → AppIcon`
- Launch Screen — `LaunchScreen.storyboard` или Asset `LaunchImage`. У нас уже есть `UILaunchScreen` в Info.plist — этого достаточно.

Сгенерировать все размеры из 1024×1024: [appicon.co](https://appicon.co) — закидываешь PNG, скачиваешь AppIcon.appiconset.

### 6.7. Версия и Build Number

В Target → General:

- **Version**: `1.0.0` (semver)
- **Build**: `1` (целое число)

Каждая загрузка в App Store Connect требует уникальной пары (Version, Build). Для следующей сборки:

- Если фикс — поднять Build: `1` → `2`
- Если новая фича — поднять Version: `1.0.0` → `1.1.0`, Build вернуть в `1`

### 6.8. Archive и загрузка

В Xcode:

1. Выбрать **Any iOS Device (arm64)** в качестве destination (не симулятор!)
2. Product → **Archive** (Cmd+Shift+B сначала clean, потом Archive)
3. Сборка идёт 1-3 минуты
4. Открывается **Organizer** → выбрать новый архив → **Distribute App**
5. App Store Connect → Upload
6. Прожать через все диалоги (signing manage automatically, upload symbols — да, manage version — нет)
7. Подождать 5-15 минут — Apple обработает сборку
8. В App Store Connect → TestFlight → новая сборка появится со статусом **Processing → Ready to Submit**

### 6.9. Compliance и Export

При первой сборке Apple спрашивает про шифрование (Export Compliance):

- Используется ли стандартное шифрование iOS (HTTPS) — **да**
- Используется ли проприетарное шифрование — **нет**

Ответить «Uses standard encryption» → automatically eligible for export.

Чтобы не отвечать каждый раз, добавь в `Info.plist`:

```xml
<key>ITSAppUsesNonExemptEncryption</key>
<false/>
```

### 6.10. Добавление тестеров

**Внутренние** (быстрый путь, без ревью Apple):

App Store Connect → Users and Access → `+` → пригласить тестера по email (он должен иметь Apple ID). Дать роль **Developer** или **App Manager**. Затем в TestFlight → Internal Group → добавить.

Максимум 100 внутренних. Доступ моментальный — тестер устанавливает приложение **TestFlight** из App Store, логинится тем же Apple ID, видит твоё приложение.

**Внешние** (для широкого круга, проходят ревью 24ч):

TestFlight → External Testing → создать группу «Beta» → добавить email или включить **Public Link**.

Первая сборка каждой версии проходит ~24-часовое ревью Apple. После одобрения — раздаёшь публичную ссылку, по ней до 10 000 человек могут поставить.

### 6.11. Жизненный цикл сборки

- Сборка живёт в TestFlight **90 дней**. После — экспирация, тестеры видят «Expired».
- Перед защитой диплома загрузи свежую сборку **не позже чем за неделю** — даст комиссии запас.

### 6.12. Чек-лист TestFlight

- [ ] Apple Developer Account активирован (proof: видишь Team в Xcode)
- [ ] Bundle ID зарегистрирован, в Xcode-проекте такой же
- [ ] App запись создана в App Store Connect
- [ ] Иконка 1024×1024 на месте, все размеры сгенерированы
- [ ] Version + Build установлены, не нулевые
- [ ] `ITSAppUsesNonExemptEncryption` = false в Info.plist
- [ ] APIClient.base указывает на HTTPS production-домен
- [ ] Архив собирается без ошибок и предупреждений
- [ ] Upload в App Store Connect успешен, сборка в статусе Ready to Submit
- [ ] Privacy Policy опубликован по доступному URL
- [ ] Внутренние тестеры приглашены и получили доступ

---

## 7. Что НЕ нужно делать

- **Не публиковать MinIO-консоль** наружу — даже под паролем. Для просмотра — туннель `ssh -L 9001:localhost:9001 deploy@server`.
- **Не использовать `latest`-теги** в docker-compose в проде (`postgres:16`, `minio:RELEASE.2025-...` — уже OK).
- **Не пушить `.env`** в git ни под каким видом.
- **Не отключать HTTPS-редирект** на http: Caddy делает его автоматически, не трогать.

---

## Бюджет «под ключ»

| Статья                      | Цена/мес    |
| --------------------------- | ----------- |
| VPS (Hetzner CX22)          | ~500 ₽      |
| Домен `.ru` (амортизация)   | ~17 ₽       |
| UptimeRobot                 | 0 ₽         |
| **Итого**                   | **~520 ₽**  |

Первоначальное вложение: домен на год (~200 ₽) + первая оплата VPS.
