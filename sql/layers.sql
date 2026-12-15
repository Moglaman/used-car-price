CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS cleaned;
CREATE SCHEMA IF NOT EXISTS features;
CREATE TABLE IF NOT EXISTS raw.vehicle (
 id text, price text, year text, manufacturer text, condition text, cylinders text,
 fuel text, odometer text, title_status text, transmission text, drive text,
 type text, state text, posting_date text, odometer_broken text, odometer_rolled_over text
);
CREATE OR REPLACE VIEW cleaned.vehicle AS SELECT * FROM public.cars;
CREATE TABLE IF NOT EXISTS features.vehicle (
 id bigint PRIMARY KEY, date date NOT NULL, year int, odometer int, manufacturer text,
 model text, state text, condition text, fuel text, transmission text, type text, drive text,
 cylinders text, title_status text, age int NOT NULL, annual_miles double precision NOT NULL
);
CREATE OR REPLACE FUNCTION features.backfill(cutoff date) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    TRUNCATE features.vehicle;
    INSERT INTO features.vehicle
    SELECT id, date, year, odometer, manufacturer, model, state, condition, fuel, transmission,
           type, drive, cylinders, title_status, greatest(0,extract(year from date)::int-year),
           odometer::float8/greatest(1,extract(year from date)::int-year)
    FROM cleaned.vehicle WHERE date <= cutoff;
END;
$$;
