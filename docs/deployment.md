# Развёртывание через Helm

Инструкция по подготовке сервера, настройке CI и запуску PostgreSQL, API и Telegram-бота.
Команды для сервера выполняются в Bash на Ubuntu; на Windows для локальных команд подойдёт Git Bash.
Адрес сервера, SSH-порт и учётную запись замените своими.

Имена профиля Minikube, Kubernetes-контекста и namespace должны совпадать с настройками
деплоя. В текущем workflow это `astalavista`, релизы называются `database`, `database-api` и `client`.

## 1. Подготовьте сервер

Установите [Docker Engine](https://docs.docker.com/engine/install/ubuntu/),
[Minikube](https://minikube.sigs.k8s.io/docs/start/) и
[Helm 3](https://helm.sh/docs/v3/intro/install/).
Команды `docker`, `minikube` и `helm` должны быть доступны пользователю деплоя,
в том числе при подключении по SSH.

Под администратором создайте пользователя и дайте ему доступ к Docker:

```bash
sudo adduser --disabled-password --gecos '' deploy
sudo usermod -aG docker deploy
sudo -iu deploy
```

Далее под `deploy` запустите кластер и создайте namespace:

```bash
minikube start -p astalavista --driver=docker --cpus=2 --memory=3072
minikube -p astalavista kubectl -- create namespace astalavista
minikube -p astalavista kubectl -- get nodes
minikube -p astalavista kubectl -- get storageclass
```

Узел должен быть `Ready`, один из StorageClass — помечен как `default`.
Если namespace уже существует, повторно создавать его не нужно.
На сервере должно хватать памяти для кластера и ОС, а также места под образы и том БД.
По умолчанию для данных запрашивается 10 GiB.

Размер тома и StorageClass задайте до первой установки. Серверные переопределения
values можно сохранить в `~/.config/astalavista/database-values.yaml`:

```yaml
persistence:
  size: 10Gi
  storageClass: standard
```

Без этого файла используются значения чарта и StorageClass по умолчанию.
Для API и бота аналогичные файлы — `~/.config/astalavista/database-api-values.yaml`
и `~/.config/astalavista/client-values.yaml`.

## 2. Подготовьте SSH-доступ для CI

На рабочем компьютере, в отдельном каталоге вне проекта, создайте ключ:

```bash
ssh-keygen -t ed25519 -C ci-deploy -f ./ci-deploy -N ''
cat ./ci-deploy.pub
```

Содержимое `ci-deploy.pub` добавьте на сервере в `~/.ssh/authorized_keys`
пользователя `deploy`. Например, под этим пользователем выполните:

```bash
umask 077
mkdir -p ~/.ssh
cat >> ~/.ssh/authorized_keys
```

Вставьте публичный ключ одной строкой, нажмите Enter, затем Ctrl+D и задайте права:

```bash
chmod 700 ~/.ssh
chmod 600 ~/.ssh/authorized_keys
```

Файл `ci-deploy` — приватный ключ для `DEPLOY_SSH_KEY` в выбранной системе CI/CD.
В репозиторий его добавлять не нужно.

На рабочем компьютере получите ключ сервера. Вместо `<адрес-сервера>` укажите IP
или домен из панели хостинга; при необходимости замените порт `22`:

```bash
ssh-keyscan -T 10 -t ed25519 -p 22 <адрес-сервера> > ci-known-hosts
ssh-keygen -lf ci-known-hosts
```

Сверьте отпечаток с выводом следующей команды, выполненной через консоль сервера у хостера:

```bash
sudo ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

После совпадения сохраните содержимое `ci-known-hosts` в `DEPLOY_KNOWN_HOSTS`.
Нужна полная строка ключа, а не только отпечаток `SHA256:...`.
SSH-порт сервера должен быть доступен с Runner, выполняющего деплой.

## 3. Разрешите скачивание приватных образов

Для публичных образов этот шаг не нужен.
Для приватных образов GHCR создайте GitHub Personal Access Token (classic)
с правом `read:packages` у пользователя, которому доступны образы `database`, `database-api` и `client`.
[Доступ к GHCR](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).

На сервере под `deploy` создайте Secret доступа:

```bash
read -rp 'GitHub username: ' ghcr_user
read -rsp 'GHCR token: ' ghcr_token
printf '\n'
minikube -p astalavista kubectl -- -n astalavista create secret docker-registry ghcr-pull \
  --docker-server=ghcr.io \
  --docker-username="$ghcr_user" \
  --docker-password="$ghcr_token"
unset ghcr_user ghcr_token
```

В настройке CI `DEPLOY_IMAGE_PULL_SECRET` укажите имя `ghcr-pull`.
Сам токен нужен только Kubernetes для скачивания образов.

## 4. Настройте CI/CD

При зеркалировании репозитория выберите одну систему для деплоя в конкретный
кластер. GitLab и GitHub запускают деплой независимо и не разделяют блокировку.

### GitHub Actions

В настройках репозитория создайте Environment `production` и разрешите деплой
из ветки `main`. Для запуска без ручного подтверждения не включайте обязательных reviewers.

В **Environment secrets** добавьте:

| Secret | Что записать | Когда нужен |
| --- | --- | --- |
| `DEPLOY_HOST` | IP или домен сервера из панели хостинга | Всегда |
| `DEPLOY_USER` | Пользователь сервера, под которым работает Minikube, например `deploy` | Всегда |
| `DEPLOY_SSH_KEY` | Полное содержимое приватного файла `ci-deploy`, включая строки BEGIN и END | Всегда |
| `DEPLOY_KNOWN_HOSTS` | Полное содержимое файла `ci-known-hosts` из раздела 2 | Всегда |
| `DEPLOY_PORT` | SSH-порт сервера | Если отличается от `22` |
| `DEPLOY_IMAGE_PULL_SECRET` | Имя Kubernetes Secret из раздела 3, например `ghcr-pull` | Для приватных образов |

Все перечисленные настройки читаются из `secrets.*`.
`GITHUB_TOKEN` для публикации образов GitHub выдаёт автоматически; создавать его вручную не нужно.
Пароль БД, URL подключения, токен бота и адрес прокси в GitHub добавлять не нужно.

Включите защиту ветки `main`: workflow требует её перед публикацией образов.
Порядок работы с ветками определяется правилами проекта.

### GitLab CI/CD

1. Включите Container Registry проекта и защитите ветку `main`. Для сборки и
   тестов нужен изолированный Linux Runner с Docker executor и
   [Docker-in-Docker по TLS](https://docs.gitlab.com/ci/docker/docker_in_docker/).
   Для него нужны `privileged = true` и общий том `/certs/client` у задания
   и сервиса Docker. Не используйте для этого сервер production.
2. В **Settings → CI/CD → Variables** добавьте переменные из таблицы выше
   с теми же именами. Установите флаг **Protected** и область `production`.
   Для `DEPLOY_SSH_KEY` и `DEPLOY_KNOWN_HOSTS` выберите тип **File**.
   Завершите содержимое обоих файлов переводом строки LF.
3. Для приватного реестра создайте в проекте Deploy Token с правом
   `read_registry`. В команде создания Kubernetes Secret из раздела 3
   укажите адрес реестра GitLab с портом, если он используется, имя и токен
   Deploy Token. Назовите Secret, например, `gitlab-pull` и укажите это имя
   в `DEPLOY_IMAGE_PULL_SECRET`. Для публикации CI использует встроенные
   [учётные данные задания](https://docs.gitlab.com/user/packages/container_registry/authenticate_with_container_registry/).
4. Убедитесь, что [лимит артефактов](https://docs.gitlab.com/ci/jobs/job_artifacts/)
   допускает передачу архивов с образами. Задание `smoke-tests` получает
   образы из `api-tests` и `build-images`. После успешных проверок `publish`
   загружает тот же архив сервисов и публикует образы под
   `$CI_REGISTRY_IMAGE/<компонент>:sha-<SHA>`.

При push в защищённую `main` задание `deploy` получает три ссылки с digest
из отчёта `images.env`. Перед подключением к серверу оно проверяет, что
коммит всё ещё последний в `main`. Последовательность обновления —
PostgreSQL, миграции, API, Telegram-клиент. Группа ресурсов `production`
исключает одновременные деплои внутри проекта GitLab.

## 5. Выполните первый запуск

### 5.1. Учётные данные БД

**До первого деплоя создайте Secret БД на сервере под `deploy`.**
Helm использует готовый `database-credentials` в namespace `astalavista`.
Без него PostgreSQL и API не запустятся.

Для новой БД придумайте длинный пароль, например в менеджере паролей.
В приведённой команде используйте пароль из латинских букв и цифр,
чтобы его можно было включить в URL без дополнительного кодирования.
Имя пользователя `taskUser` и имя БД `TaskBase` уже указаны в команде.

Выполните блок целиком один раз и введите выбранный пароль:

```bash
read -rsp 'Новый пароль БД (латинские буквы и цифры): ' db_password
printf '\n'
minikube -p astalavista kubectl -- -n astalavista create secret generic database-credentials \
  --from-literal=POSTGRES_USER=taskUser \
  --from-literal=POSTGRES_PASSWORD="$db_password" \
  --from-literal=POSTGRES_DB=TaskBase \
  --from-literal=DATABASE_URL="postgresql+psycopg://taskUser:$db_password@database:5432/TaskBase"
unset db_password
```

Команда сохраняет пароль и соответствующий ему URL в Kubernetes Secret.
`db_password` — временная переменная текущего терминала; в GitHub её добавлять не нужно.
PostgreSQL читает `POSTGRES_USER`, `POSTGRES_PASSWORD` и `POSTGRES_DB`,
а API — `DATABASE_URL`. Адрес `database:5432` указывает на Service БД внутри кластера.

Если Secret уже существует, оставьте его для повторных деплоев.
Для БД с существующими данными нужен её действующий пароль: создание Secret
с новым паролем не меняет пароль в самой БД.

### 5.2. Токен Telegram-бота

**До первого деплоя клиента** получите токен в [@BotFather](https://t.me/BotFather).
Для нового бота используйте `/newbot`, для существующего — `/mybots` → выберите бота → **API Token**.
Остановите другие экземпляры бота с этим токеном, включая локальный клиент в Docker Compose.

**Как понять, нужен ли прокси.** На сервере под `deploy` проверьте прямой доступ
к Telegram из кластера. Команда запускает временный Pod, который отправляет
HTTPS-запрос без токена и прокси. Она работает и до установки API.

```bash
minikube -p astalavista kubectl -- -n astalavista run telegram-check \
  --image=python:3.13-slim --restart=Never --rm -i --command -- python -c '
import http.client
connection = http.client.HTTPSConnection("api.telegram.org", timeout=10)
connection.request("GET", "/")
print("Telegram HTTP", connection.getresponse().status)
'
```

При ответе `Telegram HTTP 200` или `Telegram HTTP 302` оставьте прокси пустым.
Если запрос завершается по таймауту, проверьте DNS и исходящий доступ из кластера
по HTTPS. Ошибка скачивания образа означает, что проверка ещё не запускалась.
При блокировке прямого доступа укажите URL доступного из кластера HTTP- или
SOCKS-прокси, например `socks5://proxy.example.org:1080`.

**Создайте Kubernetes Secret `client-credentials` один раз.** На том же сервере
выполните блок целиком. Введите токен по запросу и нажмите Enter на вопросе
о прокси, если подключаетесь напрямую.

```bash
{
  read -rsp 'Токен от BotFather: ' bot_token
  printf '\n'
  read -rsp 'URL прокси или Enter: ' bot_proxy
  printf '\n'
  minikube -p astalavista kubectl -- -n astalavista create secret generic client-credentials \
    --from-literal=CLIENT_BOT_TOKEN="${bot_token:?Нужен токен от BotFather}" \
    --from-literal=CLIENT_BOT_PROXY="$bot_proxy"
  unset bot_token bot_proxy
}
```

Чарт читает обязательный ключ `CLIENT_BOT_TOKEN` и необязательный `CLIENT_BOT_PROXY`
из этого Secret. Пустое значение прокси означает прямое подключение.
Адрес API `CLIENT_API_URL=http://database-api:8000` уже задан в values клиента.
После замены токена или прокси в Secret перезапустите клиент, чтобы он прочитал новые значения.

```bash
minikube -p astalavista kubectl -- -n astalavista rollout restart deployment/client
```

### 5.3. Деплой и проверка

Закончите настройку сервера и Secrets до первого слияния в `main`.
После слияния workflow автоматически выполнит проверки, опубликует образы,
установит PostgreSQL, дождётся его готовности, отдельным шагом применит миграции
и обновит API. Когда API станет доступен, workflow установит клиент.
При ошибке миграций или обновления API деплой клиента не запускается.

На сервере под `deploy` посмотрите состояние релизов:

```bash
helm list --kube-context astalavista -n astalavista
minikube -p astalavista kubectl -- -n astalavista get pods,svc,pvc
```

Ожидаются три релиза со статусом `deployed`, готовые Pod БД, API и клиента
и PVC в состоянии `Bound`. Бот сам запрашивает обновления у Telegram, отдельный
Service и входящий порт ему не нужны. Для проверки отправьте боту `/start`.
Логи клиента доступны на сервере.

```bash
minikube -p astalavista kubectl -- -n astalavista logs deployment/client --tail=50
```

Для проверки API запустите:

```bash
minikube -p astalavista kubectl -- -n astalavista port-forward svc/database-api 8000:8000
```

В другом терминале сервера:

```bash
curl -fsS http://127.0.0.1:8000/health
```

Ожидаемый ответ — `{"status":"ok","storage":"postgresql"}`.
Если CI запускался до завершения настройки и завершился ошибкой, исправьте настройки
и повторите задания для текущего коммита `main`.

## 6. Ручной деплой и обновление

Для ручного запуска выполните команды из корня проекта на сервере.
Адреса образов возьмите из успешного шага публикации CI, включая тег или `@sha256:...`.

```bash
read -rp 'Образ PostgreSQL: ' DATABASE_IMAGE
read -rp 'Образ API: ' API_IMAGE

helm upgrade --install database deploy/helm/service \
  --kube-context astalavista --namespace astalavista \
  -f deploy/helm/values/database.yaml \
  --set-string "image.reference=$DATABASE_IMAGE" \
  --set-string image.pullSecret=ghcr-pull \
  --wait --timeout 6m
```

После успешной установки БД примените миграции из установленного образа:

```bash
minikube -p astalavista kubectl -- -n astalavista exec database-0 -c postgres -- \
  bash /usr/local/bin/migrate-database
```

Только после успешного завершения миграций установите или обновите API:

```bash
helm upgrade --install database-api deploy/helm/service \
  --kube-context astalavista --namespace astalavista \
  -f deploy/helm/values/database-api.yaml \
  --set-string "image.reference=$API_IMAGE" \
  --set-string image.pullSecret=ghcr-pull \
  --atomic --timeout 4m
```

Когда API готов и Secret из шага 5.2 создан, разверните клиента.
Этот блок можно выполнить отдельно для обновления только бота.

```bash
read -rp 'Образ клиента: ' CLIENT_IMAGE
helm upgrade --install client deploy/helm/service \
  --kube-context astalavista --namespace astalavista \
  -f deploy/helm/values/client.yaml \
  --set-string "image.reference=$CLIENT_IMAGE" \
  --set-string image.pullSecret=ghcr-pull \
  --atomic --timeout 4m
```

Для одного токена оставьте одну реплику и стратегию `Recreate`.
При старте бот загружает `/openapi.json` из API и проходит авторизацию в Telegram.
Helm ждёт успешного старта и при сбое откатывает обновление клиента.

Для публичных образов уберите параметр `image.pullSecret`.
Если создали серверные values-файлы из раздела 1, подключите соответствующий
файл дополнительным `-f` после основного файла values. Автоматический деплой подключает их сам.

Для обновления используйте те же релизы и namespace с новыми образами.
Перед изменением схемы сделайте резервную копию БД. Команда миграций одна и та же
для новой и существующей БД; уже выполненные файлы пропускаются.
Откат Helm не восстанавливает данные БД. Для повторного запуска не удаляйте PVC
или Secret с действующими учётными данными.

## 7. Добавление миграций

Добавьте SQL-файл в `database/init/`, например `04_add_task_index.sql`.
Существующие файлы остаются `01.sql`, `02_task_numbers.sql`, `03_api_storage.sql`.
Имя начинается с номера; после него можно добавить `_` и описание из строчных
латинских букв, цифр и `_`. Номер должен быть уникальным и больше всех предыдущих.
Файлы выполняются по числовому порядку номеров.
Новый файл автоматически попадёт в образ БД и выполнится при следующем деплое.
Дополнительные Secrets или изменения workflow не нужны.

CI проверяет формат имён SQL-файлов и уникальность номеров сразу после checkout,
до тестов и сборки образов. Та же проверка доступна локально без подключения к БД:

```bash
bash database/migrate.sh --check-names database/init
```

Пишите обычный SQL без внешних `BEGIN`, `COMMIT`, `ROLLBACK` и команд `psql`:
транзакцией управляет `migrate-database`. Команды, которые нельзя выполнять внутри
транзакции (например, `CREATE INDEX CONCURRENTLY`), этим способом не поддерживаются.

Таблица `public.schema_migrations` хранит номер, имя, контрольную сумму и время
применения каждого файла. Не редактируйте и не переименовывайте выполненные
миграции: исправления добавляйте новым файлом. Изменение выполненного файла
останавливает деплой. Одновременные запуски миграций выполняются по очереди.

При ошибке откатывается текущая миграция, ранее завершённые остаются применёнными.
Исправьте неуспешный файл и повторите деплой: выполненные версии будут пропущены.
Во время обновления старый API может продолжать работать, поэтому изменения схемы
должны быть совместимы с ним до завершения деплоя нового API.
