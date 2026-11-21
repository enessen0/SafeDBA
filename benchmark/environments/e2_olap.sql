-- E2: OLAP star-schema analytics environment (retail data warehouse).
-- Deliberate properties: very wide fact table without FK indexes, a materialized view,
-- a partitioned fact table (by year), stale statistics on dim_promotion (never analyzed after load).
SELECT setseed(0.2026);

CREATE TABLE dim_date (
    date_key      int PRIMARY KEY,
    full_date     date NOT NULL,
    year          int NOT NULL,
    quarter       int NOT NULL,
    month         int NOT NULL,
    day_of_week   int NOT NULL,
    is_holiday    boolean NOT NULL
);

CREATE TABLE dim_store (
    store_key     int PRIMARY KEY,
    store_name    text NOT NULL,
    city          text NOT NULL,
    region        text NOT NULL,
    opened_on     date NOT NULL
);

CREATE TABLE dim_product (
    product_key   int PRIMARY KEY,
    product_name  text NOT NULL,
    brand         text NOT NULL,
    category      text NOT NULL,
    subcategory   text NOT NULL,
    list_price    numeric(10,2) NOT NULL
);

CREATE TABLE dim_customer (
    customer_key  int PRIMARY KEY,
    segment       text NOT NULL,
    city          text NOT NULL,
    loyalty_tier  text NOT NULL
);

CREATE TABLE dim_promotion (
    promotion_key int PRIMARY KEY,
    promo_name    text NOT NULL,
    discount_pct  numeric(5,2) NOT NULL
);

CREATE TABLE fact_sales (
    sale_id       bigint NOT NULL,
    date_key      int NOT NULL,
    store_key     int NOT NULL,
    product_key   int NOT NULL,
    customer_key  int NOT NULL,
    promotion_key int,
    quantity      int NOT NULL,
    net_amount    numeric(12,2) NOT NULL,
    cost_amount   numeric(12,2) NOT NULL,
    sale_year     int NOT NULL
) PARTITION BY RANGE (sale_year);

CREATE TABLE fact_sales_2024 PARTITION OF fact_sales FOR VALUES FROM (2024) TO (2025);
CREATE TABLE fact_sales_2025 PARTITION OF fact_sales FOR VALUES FROM (2025) TO (2026);
CREATE TABLE fact_sales_2026 PARTITION OF fact_sales FOR VALUES FROM (2026) TO (2027);

CREATE TABLE fact_returns (
    return_id     bigint PRIMARY KEY,
    sale_id       bigint NOT NULL,
    date_key      int NOT NULL,
    reason        text NOT NULL,
    refund_amount numeric(12,2) NOT NULL
);

CREATE TABLE fact_inventory_snapshot (
    snapshot_date_key int NOT NULL,
    store_key     int NOT NULL,
    product_key   int NOT NULL,
    on_hand_qty   int NOT NULL,
    PRIMARY KEY (snapshot_date_key, store_key, product_key)
);

INSERT INTO dim_date
SELECT to_char(d, 'YYYYMMDD')::int, d::date, extract(year FROM d)::int, extract(quarter FROM d)::int,
       extract(month FROM d)::int, extract(isodow FROM d)::int, (extract(doy FROM d)::int % 45 = 0)
FROM generate_series(date '2024-01-01', date '2026-12-31', interval '1 day') d;

INSERT INTO dim_store
SELECT g, 'Store ' || g,
       (ARRAY['Istanbul','Ankara','Izmir','Bursa','Antalya','Berlin','London','Paris'])[1 + (g % 8)],
       (ARRAY['Marmara','Central','Aegean','Marmara','Mediterranean','EU','EU','EU'])[1 + (g % 8)],
       date '2015-01-01' + (g * 37)
FROM generate_series(1, 120) g;

INSERT INTO dim_product
SELECT g, 'Item ' || g, 'Brand ' || (g % 60),
       (ARRAY['grocery','electronics','apparel','home','toys'])[1 + (g % 5)],
       'sub' || (g % 40), round((1 + random() * 300)::numeric, 2)
FROM generate_series(1, 8000) g;

INSERT INTO dim_customer
SELECT g, (ARRAY['consumer','corporate','small_business'])[1 + (g % 3)],
       (ARRAY['Istanbul','Ankara','Izmir','Berlin','London'])[1 + (g % 5)],
       (ARRAY['none','silver','gold','platinum'])[1 + (g % 4)]
FROM generate_series(1, 40000) g;

INSERT INTO fact_sales
SELECT g,
       to_char(date '2024-01-01' + (g % 1096), 'YYYYMMDD')::int,
       1 + (g % 120), 1 + ((g * 7) % 8000), 1 + ((g * 13) % 40000),
       CASE WHEN g % 10 = 0 THEN 1 + (g % 50) END,
       1 + (g % 5), round((1 + (g % 500))::numeric * 1.17, 2), round((1 + (g % 500))::numeric * 0.71, 2),
       extract(year FROM date '2024-01-01' + (g % 1096))::int
FROM generate_series(1, 2000000) g;

INSERT INTO fact_returns
SELECT g, g * 37, to_char(date '2024-01-01' + (g % 1096), 'YYYYMMDD')::int,
       (ARRAY['damaged','wrong_item','not_needed','late_delivery'])[1 + (g % 4)], round((g % 300)::numeric, 2)
FROM generate_series(1, 50000) g;

INSERT INTO fact_inventory_snapshot
SELECT d.date_key, s, p, ((s * p + d.date_key) % 200)
FROM (SELECT date_key FROM dim_date WHERE day_of_week = 1 AND year = 2026 LIMIT 20) d,
     generate_series(1, 30) s, generate_series(1, 800) p;

CREATE INDEX idx_fact_sales_date ON fact_sales (date_key);
-- intentionally no index on fact_sales(product_key), fact_sales(store_key)

CREATE MATERIALIZED VIEW mv_monthly_sales AS
SELECT d.year, d.month, s.region, sum(f.net_amount) AS revenue, sum(f.quantity) AS units
FROM fact_sales f JOIN dim_date d USING (date_key) JOIN dim_store s USING (store_key)
GROUP BY 1, 2, 3;

ANALYZE dim_date, dim_store, dim_product, dim_customer, fact_sales, fact_returns, fact_inventory_snapshot;

-- dim_promotion loaded AFTER analyze -> stale/missing statistics (intentional)
INSERT INTO dim_promotion
SELECT g, 'Promo ' || g, (g % 40)::numeric FROM generate_series(1, 50) g;
