# Java и PostgreSQL — КТ4

Консольная программа обрабатывает оптовые заявки на офисную мебель.
Для резервирования и отмены она читает заявку, каталог, физические остатки
и активные резервы из PostgreSQL. Идентификатор заявки передаётся в аргументе
команды. Заявки и их позиции заранее загружаются SQL-скриптом.

## Среда

- JDK 21, проверено на OpenJDK 21.0.12.1.
- PostgreSQL и клиент `psql` версии 17, проверено на 17.11.
- Apache Maven 3.9, проверено на 3.9.16.
- Драйвер pgJDBC 42.7.10 Maven включает в исполняемый JAR.
- Для тестов нужен Python 3.10+ без сторонних пакетов.

## База и сборка

Выполняйте команды из корня репозитория или распакованного архива КТ4.
Запустите локальный PostgreSQL и укажите имя роли с правами на создание
учебной БД. Если БД уже создал администратор, пропустите `createdb` и
используйте пустую БД с правом создавать в ней таблицы.

```sh
export PGHOST=127.0.0.1 PGPORT=5432 PGDATABASE=furniture_kt4
export PGUSER=имя_вашей_роли
```

Если локальный сервер требует пароль, введите его в терминале.

```sh
printf 'Пароль PostgreSQL: '
IFS= read -rs PGPASSWORD
printf '\n'
export PGPASSWORD
```

```sh
createdb "$PGDATABASE"
psql -X -v ON_ERROR_STOP=1 -f db/schema.sql -f db/seed.sql

export FURNITURE_DB_URL="jdbc:postgresql://${PGHOST}:${PGPORT}/${PGDATABASE}"
export FURNITURE_DB_USER="$PGUSER"
export FURNITURE_DB_PASSWORD="${PGPASSWORD:-}"

mvn -B -f src/java/pom.xml package
```

## Резервирование и отмена

В первой JVM зарезервируйте заявку R1. По исходным данным в ней два стола
T1 по 12 500 руб. и одно кресло K1 за 8 500 руб.

```sh
java -jar src/java/target/furniture.jar reserve R1
psql -X -v ON_ERROR_STOP=1 -f db/queries.sql
```

Ожидаемый JSON.

```json
{"status":"reserved","request_id":"R1","total":"33500.00"}
```

В БД появляются активные резервы R1 на K1 × 1 и T1 × 2. С учётом
исходного резерва R0 доступны 6 столов и 5 кресел.

Затем запустите вторую JVM. Она прочитает сохранённые резервы и отменит заявку.

```sh
java -jar src/java/target/furniture.jar cancel R1 "Покупатель отказался"
psql -X -v ON_ERROR_STOP=1 -f db/queries.sql
```

Ожидаемый JSON.

```json
{"status":"cancelled","request_id":"R1","reason":"Покупатель отказался","released_reservations":2}
```

У R1 сохранены признак и причина отмены. Обе записи резерва становятся
неактивными. Резерв R0 остаётся активным. Физические остатки T1 = 10 и K1 = 6
одинаковы до и после операций, доступные количества возвращаются к 8 и 6.
Параметр `psql -v request_id=R0` выбирает другую заявку для просмотра.

Код возврата `0` означает, что команда обработана, включая бизнес-отказ
`rejected`. Код `1` означает ошибку БД, код `2` — ошибку запуска или
конфигурации. В JSON ошибки БД выводится SQLSTATE без реквизитов подключения.

## Проверки

```sh
python3 tests/run_integration.py
```

Для тестов используются те же переменные `PGHOST`, `PGPORT`, `PGDATABASE`,
`PGUSER`, `PGPASSWORD`. Роли необходимо право `CREATE` на учебную БД.
Сценарии создают схемы с уникальными именами, применяют `schema.sql` и
`seed.sql` и удаляют свои схемы после проверок. Демонстрационные данные
в схеме `public` можно менять независимо от тестового прогона.
Протокол и порядок повторения приведены в [tests/test_cases.md](../../tests/test_cases.md).

Для режима КТ3 сохранены примеры JSON и регрессия без БД. Из каталога
`src/java` выполните команды ниже. При наличии `src/main.py` скрипт
`verify.py` дополнительно сравнит результаты с процедурной версией КТ2.

```sh
mkdir -p out
javac --release 21 -encoding UTF-8 -Xlint:all -Werror -d out *.java tests/*.java
java -cp out ru.mirea.furniture.Main example.json
java -cp out ru.mirea.furniture.Main example_cancel.json
java -cp out ru.mirea.furniture.StateTest
java -cp out ru.mirea.furniture.ReviewTest
python3 verify.py
```

## Диаграмма

Исходник физической модели — `models/er_physical.dot`. Для получения PNG
из корня проекта выполните команду Graphviz.

```sh
dot -Gdpi=220 -Tpng models/er_physical.dot -o models/er_physical.png
```
