-- 001 · Imagen opcional en el registro (logo o foto).
-- Idempotente: se puede aplicar las veces que sea (no hace nada si la columna ya existe).
-- Solo agrega una columna opcional, así que la versión anterior del backend sigue funcionando.
ALTER TABLE distribuidores ADD COLUMN IF NOT EXISTS imagen_url TEXT CHECK (TRIM(imagen_url) <> '');
ALTER TABLE clientes       ADD COLUMN IF NOT EXISTS imagen_url TEXT CHECK (TRIM(imagen_url) <> '');
