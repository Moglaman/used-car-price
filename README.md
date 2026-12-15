# Оценка цены подержанного автомобиля и поиск похожих объявлений

Сервис оценивает цену объявления в США на 2 ноября 2026 года, не цену сделки сегодня. Пробег — в милях, стоимость — в USD. Включены 161 213 очищенных объявлений и готовая модель CatBoost. Для первого запуска нужны Docker с Compose и интернет для загрузки образов, доступ к Kaggle не нужен.

## Как запустить и увидеть цену

Открой терминал в папке проекта. Первую команду достаточно выполнить один раз, обучение не нужно. Дождись, пока сервис api станет Healthy.

Команды ниже подходят для macOS/Linux. На Mac ARM скрипт при отсутствии плагина проверяет SHA-256 и запускает официальный Compose 5.8.1. При установленном плагине можно заменить `sh compose.sh` на `docker compose`. Не подключайте существующую БД: запуск заменяет снимок в выделенной базе. Другой порт: `CAR_PORT=8011 sh compose.sh up --build -d --wait`.

```sh
sh compose.sh up --build -d --wait
```

Открой [Swagger](http://127.0.0.1:8010/docs) → POST /estimate → Try it out → Execute. Справочник марок и значений полей — [/catalog](http://127.0.0.1:8010/catalog), модели и количество записей — [/catalog?manufacturer=ford](http://127.0.0.1:8010/catalog?manufacturer=ford). [Метрики](http://127.0.0.1:8010/metrics).

```sh
curl -s http://127.0.0.1:8010/estimate -H 'Content-Type: application/json' -d '{"manufacturer":"Ford","model":"F-150","year":2019,"odometer":75000,"state":"tx","condition":"good","fuel":"gas","transmission":"automatic","type":"pickup","drive":"4wd","cylinders":"6 cylinders","title_status":"clean"}'
```

Обязательны марка, модель, год и пробег. Пропущенные характеристики получают значение unknown. Для аналогов важны точная пара марки и модели, ±3 года и ±50 000 миль по всей стране. За каждый год разницы к разнице пробегов прибавляется 15 000. Сервис возвращает до пяти соседей; при числе меньше трёх — без цены. Остальные поля участвуют в прогнозе, но не фильтруют соседей.

## Проверка

```sh
sh compose.sh exec -T api python benchmark.py
sh compose.sh exec -T api python stream.py 10
sh compose.sh exec -T api python -m pytest -q --cov=. --cov-report=term-missing --cov-fail-under=61
sh compose.sh down
```

Первая команда измеряет время ответа. Вторая отправляет десять объявлений через Kafka и сохраняет их в базе. Третья запускает тесты. Последняя останавливает все четыре контейнера этого проекта.

Контрольный Ford: 24 589 USD, медиана пяти объявлений 29 650 USD. p95 — время, за которое успевают ответить на 95 запросов из 100. Измеряем внутри api: 5 прогревочных и 100 последовательных HTTP-запросов. GET /monitor считает коды ответов и отказы с запуска процесса и p95 последних 1 000 запросов /estimate. Это диагностика одного процесса, а не мониторинг реальных сделок.

## Где что хранится

Список машин лежит в PostgreSQL. Redis помогает быстро найти характеристики по номеру объявления, Kafka показывает, как можно принимать объявления по одному. Обычная оценка использует PostgreSQL и уже готовую модель. Подробнее — [на схеме](docs/architecture.png).

- PostgreSQL 16: raw.vehicle (исходные 16 полей всех строк без VIN, названия модели и региона), cleaned.vehicle (представление над cars), features.vehicle (без цены), enriched.vehicle (география). Исходный срез и очищенный CSV получаются из одного ZIP. Их импорт не заменяет полную очистку исходника.
- Заполнение истории: `SELECT features.backfill('2026-11-02');` заменяет таблицу признаков до указанной даты. Для проверки другой даты работайте внутри транзакции с ROLLBACK. После изменения полноценного снимка повторите `python store.py` в контейнере.
- Redis: GET /features/7976959764 возвращает признаки объявления по ID. Географию загружаем из [HTML-таблицы штатов](https://en.wikipedia.org/wiki/List_of_states_and_territories_of_the_United_States), для повтора есть data/states.json. Обновить справочник локально: `python store.py --refresh`, затем пересобрать. Население за 2020 год служит для анализа и не поступает в модель.
- Kafka: команда stream.py воспроизводит строки из PostgreSQL. Отправитель группирует сообщения по штату. Получатель из группы cars-writers-v1 отмечает сообщение прочитанным только после успешной записи в базу. Проверка: `sh compose.sh exec -T db psql -U cars -c 'SELECT count(*) FROM streaming.events'`. Повтор той же партии не увеличивает число строк. Запускать по одной партии, не параллельно. Это демонстрация, без постоянного внешнего источника.

Если Redis перезапустился отдельно, то он потерял копию признаков. Сервис вернёт 503 на /health и /features. Восстанови её командой `sh compose.sh exec -T api python store.py`. Код 404 означает, что снимок есть, но такого номера в нём нет.

## Как заново очистить данные и обучить модель

[Austin Reese, Craigslist v11, CC0](https://www.kaggle.com/datasets/austinreese/craigslist-carstrucks-data/versions/11). Для повторной очистки используйте отдельную копию проекта и Python 3.13 с `python -m pip install -r requirements.txt`. Скачайте ZIP версии 11 (SHA-256: `729dc4d4d87013d6ec0645b79041b04b98f42f06794a94acfbb3dabffb613151`).

```sh
python prepare.py /path/to/vehicles.zip
python eda.py
sh compose.sh up --build -d --wait
sh compose.sh exec -T api python raw_import.py < /path/to/vehicles.zip
sh compose.sh exec -T api python train.py
sh compose.sh cp api:/app/out/. ./out/
sh compose.sh up --build -d --wait
```

Вместо /path/to/vehicles.zip в обеих командах укажи один и тот же оригинальный ZIP вне папки проекта. Для полного импорта raw_import.py проверяет SHA-256 и сохраняет все 295 451 строку и 19 исходных полей в raw.vehicle_full. Проверка: `sh compose.sh exec -T db psql -U cars -c 'SELECT count(*) FROM raw.vehicle_full'`. Там есть VIN и исходный текст названия модели. Не публикуй дамп базы. Этот слой нужен для сверки и повторного разбора исходных данных. При быстром запуске его нет. Таблицу для обучения готовит prepare.py из того же архива.

Обучение внутри контейнера использует SQL-признаки после сверки с CSV. Без DATABASE_URL команда `python train.py` работает с CSV. Подбор параметров четырёх моделей идёт на двух окнах, выбор алгоритма по MAE 20–26 октября, тест 27 октября – 2 ноября, затем обучение победителя на всех строках. Метрики и параметры в out/metrics.json. Не загружайте чужие joblib. Если порт занят, измените CAR_PORT. При сбое проверьте `sh compose.sh logs --tail 60` и перезапустите `sh compose.sh up --build -d --wait`. Для защиты переобучение не требуется.

[Схема архитектуры](docs/architecture.png)
