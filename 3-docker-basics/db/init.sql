CREATE TABLE IF NOT EXISTS notes (
    id SERIAL PRIMARY KEY,
    title VARCHAR(150) NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO notes (title, content)
SELECT
    'Инициализация базы данных',
    'Начальная запись, созданная при первом запуске контейнера PostgreSQL.'
WHERE NOT EXISTS (SELECT 1 FROM notes);

INSERT INTO notes (title, content)
SELECT
    'Проверка сетевого взаимодействия',
    'Запись доступна через контейнер точки входа по внутренней сети Docker.'
WHERE (SELECT COUNT(*) FROM notes) < 2;
