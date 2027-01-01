# Система учёта взаимопосещений преподавателей

Руководства для локального учебного проекта: корпоративный вход Microsoft,
электронные листы наблюдения, согласование двумя ЭЦП, аналитика и отчёты.
Репозиторий содержит исходники React/FastAPI, конфигурацию Docker, тесты,
публичный шаблон формы, скрипт инициализации базы и пользовательскую документацию.

## С чего начать

- [Гид пользователя](USER_GUIDE.md) — запуск Docker, вход, заполнение листа,
  две подписи через NCALayer, администрирование, частые ошибки и показ проекта.
- [Резервное копирование](BACKUP_GUIDE.md) — создание копий MongoDB и MinIO,
  ежедневная задача Windows, хранение 30 дней и проверка восстановления.

Команды в пользовательском гиде выполняются в папке с `compose.yaml`.
В исходной локальной среде эта папка называется `teacher_observations_backend`;
после клонирования репозитория — `teacher-observations`.
Для подписания нужны NCALayer и собственные действующие ЭЦП участников.

## Как устроен проект

| Компонент | Назначение |
| --- | --- |
| React | Интерфейс пользователя на RU, KZ и EN |
| FastAPI | API и серверная проверка действий |
| MongoDB | NoSQL-база: пользователи, листы, оценки, статусы и метаданные |
| MinIO | Оригиналы PDF, CMS, версии файлов и отчёты |
| Caddy | Локальный HTTPS |
| Microsoft Entra ID | Корпоративный вход через OpenID Connect |
| NCALayer и SDK НУЦ РК | Подписание и серверная проверка ЭЦП |

Docker Compose запускает приложение, MongoDB, MinIO и HTTPS-прокси.
Служебный контейнер резервного копирования запускается по необходимости.
Локальный адрес подготовленного приложения: `https://localhost:8443/app/`.

## Состояние локальной версии

- Пройден сценарий листа с двумя подписями до статуса «Подтверждён».
- Настроена ежедневная задача резервного копирования в 02:00.
- Проверено восстановление копии в отдельную временную базу и хранилище.

Оставшиеся задачи и ограничения перечислены в конце [гида](USER_GUIDE.md#12-что-ещё-требует-завершения).
Полная приёмка требований проводится отдельно от проверки одного успешного сценария.

## Запуск из чистого клона: корпоративный режим Docker

Нужны Git, Docker Desktop и SDK НУЦ РК, полученный отдельно у НУЦ РК.
Для корпоративного входа нужна собственная регистрация приложения Microsoft Entra.

```powershell
git clone https://github.com/daintel/teacher-observations.git
cd teacher-observations
Copy-Item .env.example .env
```

Заполните `.env`:

| Переменная | Значение |
| --- | --- |
| `OIDC_ISSUER` | `https://login.microsoftonline.com/<TENANT_ID>/v2.0` |
| `OIDC_CLIENT_ID` | Application (client) ID вашей регистрации Microsoft |
| `OIDC_CLIENT_SECRET` | Актуальное Secret Value |
| `OIDC_EMAIL_DOMAIN` | Разрешённый корпоративный почтовый домен |
| `SESSION_SECRET` | Собственная случайная строка для сессии |
| `PROFILE_ENCRYPTION_KEY` | Стабильный ключ Fernet для шифрования ИИН |
| `MINIO_ROOT_USER` | Собственное имя доступа MinIO |
| `MINIO_ROOT_PASSWORD` | Собственный пароль доступа MinIO |
| `NCA_SDK_HOST_PATH` | Абсолютный путь к каталогу SDK с папками `Java` и `Keys and Certs` |
| `NCA_TRUST_HOST_PATH` | `./nca-trust` — публичные сертификаты, подключаемые только для чтения |

Для локального запуска `compose.local.yaml` задаёт адрес `https://localhost:8443`.
В Microsoft Entra зарегистрируйте Web redirect URI
`https://localhost:8443/auth/callback` и post-logout redirect URI
`https://localhost:8443/app/`.

Случайные значения можно получить через Python 3.12:

```powershell
py -3.12 -c "import secrets; print(secrets.token_hex(32))"
```

Ключ Fernet создаётся библиотекой `cryptography`, установленной с зависимостями
Python проекта. Сохраните его в `.env` до первого заполнения профиля:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Поднимите базу и хранилище, затем загрузите шаблон и демонстрационные записи:

```powershell
docker compose -f compose.yaml -f compose.local.yaml up -d --wait mongo minio
$mongoContainer = docker compose -f compose.yaml -f compose.local.yaml ps -q mongo
docker cp ./scripts "${mongoContainer}:/tmp/teacher-seed"
docker exec -e TEMPLATE_FILE=/tmp/teacher-seed/template-v1.json $mongoContainer mongosh --quiet /tmp/teacher-seed/initialize_database.js
docker compose -f compose.yaml -f compose.local.yaml up -d --build
```

Скрипт создаёт валидаторы MongoDB, индексы, трёхъязычный шаблон и только
искусственные демонстрационные записи. Повторный запуск не удаляет существующие
листы. Рабочие пользователи создаются при входе через Microsoft, школы — при
старте приложения. Корпоративный учебный период создаёт администратор.

Откройте [личный кабинет](https://localhost:8443/app/). Для доверенного локального
HTTPS установите корневой сертификат своего Caddy в доверенные сертификаты Windows.
Для подписания отдельно запустите NCALayer на компьютере.

### Первый администратор

Сначала выполните корпоративный вход и заполните профиль. В MongoDB назначьте
роль только нужному зарегистрированному пользователю. В команде ниже замените
`you@university.example` на его почту:

```powershell
@'
db.users.updateOne(
    {email: "you@university.example", isDemo: false},
    {$addToSet: {roles: "admin"}}
)
'@ | docker compose -f compose.yaml -f compose.local.yaml exec -T mongo mongosh --quiet teacher_observations
```

Результат должен содержать `matchedCount: 1`. Выйдите и войдите снова, откройте
«Администрирование → Учебные периоды» и создайте фактический триместр.

### Резервное копирование

```powershell
docker compose -f compose.yaml -f compose.local.yaml --profile maintenance build backup
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\run_backup.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\run_backup.ps1 -VerifyRestore
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install_backup_task.ps1
```

Папка копий определяется скриптом как `../../backups/docker` относительно
репозитория. Для выбранного расположения клона проверьте, где находится эта папка.
Остальные подробности — в [инструкции](BACKUP_GUIDE.md).

## Локальный учебный режим для разработки

Учебный IdP предназначен для localhost и демонстрационных данных. Рабочие ЭЦП
проверяются в корпоративном режиме.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..\local_idp
npm ci
node server.mjs
```

В отдельном терминале из корня репозитория задайте `MONGO_URI` для вашей доступной
локальной MongoDB, загрузите `scripts/initialize_database.js` и запустите:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Адрес: `http://127.0.0.1:8000/app/`. Учебные аккаунты:
`demo-observer`, `demo-teacher`, `demo-admin`, `demo-head-department`, `demo-head-school`.
Учебный провайдер принимает любой непустой тестовый пароль.
Переменные корпоративного OIDC не должны быть установлены в этом терминале.

## Проверки исходников

После установки зависимостей Python:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
cd frontend
npm ci
npm test
npm run build
```

Docker сам собирает интерфейс из `frontend/src`; установленный на Windows Node.js
для корпоративного запуска через Docker не требуется.

Интеграционные тесты справочника преподавателей используют настоящую MongoDB.
Для их запуска задайте `TEST_MONGO_URI` доступного тестового экземпляра. Тесты
справочника и прав на отчёты создают отдельные базы `teacher_directory_test_<ID>`
и `report_access_test_<ID>` и удаляют их после завершения. Без этой переменной
интеграционные проверки MongoDB пропускаются.

## Справочник преподавателей

`GET /api/teachers` поддерживает параметры `search`, `schoolId`, `departmentId`
и `academicPeriodId`. Возвращаются только активные преподаватели соответствующей
среды; в корпоративном режиме требуется заполненный профиль. Когда указан период,
ответ содержит `receivedVisits`: число подтверждённых посещений в этом периоде.
В корпоративном режиме учитываются только листы с двумя подписями, как в аналитике.
Письма, ИИН и содержимое листов этим методом не выдаются.

В форме создания есть поиск по ФИО и фильтры школы/кафедры. Собственный аккаунт
исключается из выбора; карточка выбранного коллеги обновляет число посещений
при смене периода. Доступна локализация RU/KZ/EN.

## Отчёты и роли руководителей

| Роль | Чтение и скачивание PDF/XLSX | Формирование отчётов |
| --- | --- | --- |
| Администратор | Все отчёты своей среды | Да |
| Руководитель школы | Своя школа и её кафедры | Нет |
| Заведующий кафедрой | Только своя кафедра | Нет |
| Преподаватель без роли руководителя | Недоступно | Нет |

Вкладка «Отчёты» доступна всем трём административным ролям. Сервер одинаково
ограничивает список, число записей, карточку и скачивание по ID. Чужой,
общеуниверситетский или относящийся к другой среде отчёт руководителю не выдаётся.
Подразделение и роли заново проверяются при каждом запросе. Для назначения
руководителю нужна соответствующая запись школы/кафедры и завершённый профиль.
Авторизация выполняется до чтения файла из хранилища; проверки SHA-256 и журнал
скачиваний сохраняются.

## Локальные данные и внешний SDK

Файлы `.env`, ЭЦП, пароли, базы, архивы, логи, `node_modules` и виртуальная среда
исключены из Git. Настройте свои секреты и SDK на каждом новом компьютере.
Папка `nca-trust` содержит только публичные сертификаты с проверяемыми SHA-256.
Набор разработчика НУЦ РК, его библиотеки и закрытые ключи отдельно в репозиторий
не включены. Личные профили и подписанные документы остаются в локальных томах Docker.
