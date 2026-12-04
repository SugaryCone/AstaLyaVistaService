# Развёртывание через Helm

Инструкция по подготовке сервера, настройке CI и первому запуску приложения с PostgreSQL.
Команды для сервера выполняются в Bash на Ubuntu; на Windows для локальных команд подойдёт Git Bash.
Адрес сервера, SSH-порт и учётную запись замените своими.

Имена профиля Minikube, Kubernetes-контекста и namespace должны совпадать с настройками
деплоя. В текущем workflow это `astalavista`; релизы называются `database` и `database-api`.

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
Для API аналогичный файл — `~/.config/astalavista/database-api-values.yaml`.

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

Файл `ci-deploy` — приватный ключ для GitHub Secret `DEPLOY_SSH_KEY`.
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
SSH-порт сервера должен быть доступен для подключений GitHub Actions.

## 3. Разрешите скачивание приватных образов

Для публичных образов этот шаг не нужен.
Для приватных образов GHCR создайте GitHub Personal Access Token (classic)
с правом `read:packages` у пользователя, которому доступны оба образа.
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

## 4. Добавьте Secrets в GitHub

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
Пароль БД и URL подключения в GitHub добавлять не нужно.

Включите защиту ветки `main`: workflow требует её перед публикацией образов.
Порядок работы с ветками определяется правилами проекта.

## 5. Выполните первый запуск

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

Закончите настройку сервера и Secrets до первого слияния в `main`.
После слияния workflow автоматически выполнит проверки, опубликует образы,
установит PostgreSQL, дождётся его готовности, отдельным шагом применит миграции
и затем установит API. При ошибке миграции шаг API не запускается.
Результат смотрите в GitHub Actions.

На сервере под `deploy` посмотрите состояние релизов:

```bash
helm list --kube-context astalavista -n astalavista
minikube -p astalavista kubectl -- -n astalavista get pods,svc,pvc
```

Ожидаются релизы `deployed`, готовые Pod БД и API и PVC в состоянии `Bound`.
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
и выберите **Re-run all jobs** для текущего коммита `main`.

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
