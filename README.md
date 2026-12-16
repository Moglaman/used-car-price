# Оценка цены подержанного автомобиля и поиск похожих объявлений

Сервис оценивает цену предложения на рынке США по объявлениям Craigslist на 2 ноября 2026 года. В комплекте модель CatBoost и 161 213 объявлений. Цены в долларах США, пробег в милях.

## Запуск

Docker и Docker Compose, macOS или Linux. Для первой загрузки образов нужен интернет. На Mac с Apple Silicon при отсутствии Compose скрипт скачивает версию 5.8.1 и проверяет SHA-256. При старте данные в таблицах проекта заменяются, поэтому нужна отдельная база.

```sh
sh compose.sh up --build -d --wait
```

[Swagger](http://127.0.0.1:8010/docs) · [Каталог](http://127.0.0.1:8010/catalog) · [Модели Ford](http://127.0.0.1:8010/catalog?manufacturer=ford) · [Метрики модели](http://127.0.0.1:8010/metrics) · [Мониторинг API](http://127.0.0.1:8010/monitor)

Другой порт: `CAR_PORT=8011 sh compose.sh up --build -d --wait`. Журнал: `sh compose.sh logs --tail 60`.

## Пример запроса

```sh
curl -s http://127.0.0.1:8010/estimate -H 'Content-Type: application/json' -d '{"manufacturer":"Ford","model":"F-150","year":2019,"odometer":75000,"state":"tx","condition":"good","fuel":"gas","transmission":"automatic","type":"pickup","drive":"4wd","cylinders":"6 cylinders","title_status":"clean"}'
```

Обязательные поля: `manufacturer`, `model`, `year`, `odometer`. Для этого запроса прогноз составляет 24 589 USD. Сервис возвращает до пяти машин той же марки и модели с разницей до трёх лет и 50 000 миль. Если аналогов меньше трёх, цена не выводится.

## Проверка и остановка

```sh
sh compose.sh exec -T api python benchmark.py
sh compose.sh exec -T api python stream.py 10
sh compose.sh exec -T api python -m pytest -q --cov=. --cov-report=term-missing --cov-fail-under=61
sh compose.sh down
```

`benchmark.py` измеряет p95 на 100 последовательных запросах после пяти прогревочных. `stream.py` передаёт объявления из PostgreSQL через Kafka. Партии запускаются последовательно. Повторная отправка не создаёт дубликатов. Проверка до остановки: `sh compose.sh exec -T db psql -U cars -c 'SELECT count(*) FROM streaming.events'`.

## Данные и обучение

Источник: [Craigslist v11, Austin Reese, CC0](https://www.kaggle.com/datasets/austinreese/craigslist-carstrucks-data/versions/11). Для повторного обучения: отдельная копия проекта, Python 3.13, `python -m pip install -r requirements.txt` и исходный ZIP вне папки проекта. SHA-256: `729dc4d4d87013d6ec0645b79041b04b98f42f06794a94acfbb3dabffb613151`.

```sh
python prepare.py /path/to/vehicles.zip
python eda.py
sh compose.sh up --build -d --wait
sh compose.sh exec -T api python raw_import.py < /path/to/vehicles.zip
sh compose.sh exec -T api python train.py
sh compose.sh cp api:/app/out/. ./out/
sh compose.sh up --build -d --wait
```

Обычный запуск загружает 16 исходных полей в `raw.vehicle`. Полный импорт сохраняет 19 полей всех 295 451 объявлений в `raw.vehicle_full`. Эта таблица содержит VIN и исходный текст объявлений в поле модели. Дамп базы нельзя публиковать.

PostgreSQL: `cleaned.vehicle` — очищенные объявления, `features.vehicle` — признаки без цены, `enriched.vehicle` — данные по штатам. В контейнере обучение использует SQL после сверки с CSV, без `DATABASE_URL` — CSV. Результаты: `out/metrics.json`.

`SELECT features.backfill('2026-11-02');` заменяет снимок признаков. Для пробных пересчётов используйте транзакцию с `ROLLBACK`. Обновление Redis после пересчёта или перезапуска Redis: `sh compose.sh exec -T api python store.py`. Проверка: [признаки по ID](http://127.0.0.1:8010/features/7976959764).

[Справочник штатов](https://en.wikipedia.org/wiki/List_of_states_and_territories_of_the_United_States) сохранён в `data/states.json`. Обновление: `python store.py --refresh`, затем пересборка контейнера.

[Схема архитектуры](docs/architecture.png)
