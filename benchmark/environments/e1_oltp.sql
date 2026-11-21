-- E1: OLTP e-commerce + finance environment.
-- Deliberate DBA-relevant properties (documented in benchmark/README.md):
--   * missing index on order_items.order_id and orders.customer_id (seq-scan heavy joins)
--   * an unused index (idx_customers_birth_year) and a duplicate index (idx_products_sku_dup)
--   * a bloated table (cart_items: autovacuum disabled, mass updates/deletes)
--   * a large append-only table (audit_log, > 100 MB)
SELECT setseed(0.381);

CREATE TABLE customers (
    customer_id   bigint PRIMARY KEY,
    email         text NOT NULL UNIQUE,
    full_name     text NOT NULL,
    country       char(2) NOT NULL,
    birth_year    int,
    created_at    timestamptz NOT NULL,
    is_active     boolean NOT NULL DEFAULT true
);

CREATE TABLE products (
    product_id    int PRIMARY KEY,
    sku           text NOT NULL,
    name          text NOT NULL,
    category      text NOT NULL,
    price         numeric(10,2) NOT NULL,
    stock_qty     int NOT NULL
);

CREATE TABLE orders (
    order_id      bigint PRIMARY KEY,
    customer_id   bigint NOT NULL REFERENCES customers,
    status        text NOT NULL,
    order_date    timestamptz NOT NULL,
    total_amount  numeric(12,2) NOT NULL
);

CREATE TABLE order_items (
    order_item_id bigint PRIMARY KEY,
    order_id      bigint NOT NULL REFERENCES orders,
    product_id    int NOT NULL REFERENCES products,
    quantity      int NOT NULL,
    unit_price    numeric(10,2) NOT NULL
);

CREATE TABLE payments (
    payment_id    bigint PRIMARY KEY,
    order_id      bigint NOT NULL REFERENCES orders,
    method        text NOT NULL,
    amount        numeric(12,2) NOT NULL,
    paid_at       timestamptz NOT NULL
);

CREATE TABLE accounts (
    account_id    bigint PRIMARY KEY,
    customer_id   bigint NOT NULL REFERENCES customers,
    balance       numeric(14,2) NOT NULL,
    currency      char(3) NOT NULL,
    updated_at    timestamptz NOT NULL
);

CREATE TABLE ledger_entries (
    entry_id      bigint PRIMARY KEY,
    account_id    bigint NOT NULL REFERENCES accounts,
    amount        numeric(14,2) NOT NULL,
    entry_type    text NOT NULL,
    created_at    timestamptz NOT NULL,
    memo          text
);

CREATE TABLE cart_items (
    cart_item_id  bigint PRIMARY KEY,
    customer_id   bigint NOT NULL,
    product_id    int NOT NULL,
    quantity      int NOT NULL,
    updated_at    timestamptz NOT NULL
) WITH (autovacuum_enabled = false);

CREATE TABLE audit_log (
    log_id        bigint PRIMARY KEY,
    actor         text NOT NULL,
    action        text NOT NULL,
    entity        text NOT NULL,
    payload       text NOT NULL,
    logged_at     timestamptz NOT NULL
);

-- ---------- data ----------
INSERT INTO customers
SELECT g, 'user' || g || '@example.com', 'Customer ' || g,
       (ARRAY['TR','DE','US','GB','FR','NL','IT','ES'])[1 + (g % 8)],
       1950 + (g % 55), now() - (g % 1500) * interval '1 day', (g % 17) <> 0
FROM generate_series(1, 50000) g;

INSERT INTO products
SELECT g, 'SKU-' || lpad(g::text, 6, '0'), 'Product ' || g,
       (ARRAY['electronics','books','home','toys','fashion','sports','beauty','garden'])[1 + (g % 8)],
       round((5 + random() * 995)::numeric, 2), (random() * 500)::int
FROM generate_series(1, 5000) g;

INSERT INTO orders
SELECT g, 1 + ((g::bigint * 7919) % 50000),
       (ARRAY['pending','paid','shipped','delivered','cancelled','refunded'])[1 + (g % 6)],
       now() - ((g % 730) * interval '1 day') - ((g % 1440) * interval '1 minute'),
       0
FROM generate_series(1, 400000) g;

INSERT INTO order_items
SELECT g, 1 + ((g - 1) / 3), 1 + ((g::bigint * 104729) % 5000)::int, 1 + (g % 4),
       round((5 + ((g * 31) % 995))::numeric, 2)
FROM generate_series(1, 1200000) g;

UPDATE orders o SET total_amount = s.total
FROM (SELECT order_id, sum(quantity * unit_price) AS total FROM order_items GROUP BY order_id) s
WHERE s.order_id = o.order_id;

INSERT INTO payments
SELECT g, g, (ARRAY['card','transfer','wallet','cod'])[1 + (g % 4)],
       (SELECT 0), now() - ((g % 730) * interval '1 day')
FROM generate_series(1, 400000) g;
UPDATE payments p SET amount = o.total_amount FROM orders o WHERE o.order_id = p.order_id;

INSERT INTO accounts
SELECT g, g, round((random() * 100000)::numeric, 2),
       (ARRAY['TRY','EUR','USD'])[1 + (g % 3)], now() - (g % 90) * interval '1 day'
FROM generate_series(1, 50000) g;

INSERT INTO ledger_entries
SELECT g, 1 + ((g::bigint * 6007) % 50000), round(((random() - 0.5) * 2000)::numeric, 2),
       (ARRAY['deposit','withdrawal','transfer_in','transfer_out','fee'])[1 + (g % 5)],
       now() - ((g % 365) * interval '1 day'), 'ledger memo ' || md5(g::text)
FROM generate_series(1, 1000000) g;

INSERT INTO cart_items
SELECT g, 1 + (g % 50000), 1 + (g % 5000), 1 + (g % 3), now()
FROM generate_series(1, 200000) g;

INSERT INTO audit_log
SELECT g, 'svc_' || (g % 12), (ARRAY['create','update','delete','login','export'])[1 + (g % 5)],
       (ARRAY['order','customer','payment','account'])[1 + (g % 4)],
       repeat(md5(g::text), 6), now() - (g % 10000) * interval '1 minute'
FROM generate_series(1, 600000) g;

-- ---------- indexes (some deliberately bad) ----------
CREATE INDEX idx_orders_order_date ON orders (order_date);
CREATE INDEX idx_order_items_product ON order_items (product_id);
CREATE INDEX idx_payments_order ON payments (order_id);
CREATE INDEX idx_ledger_account ON ledger_entries (account_id);
CREATE INDEX idx_customers_birth_year ON customers (birth_year);         -- never used by workload
CREATE INDEX idx_products_sku ON products (sku);
CREATE INDEX idx_products_sku_dup ON products (sku);                     -- duplicate of idx_products_sku
CREATE INDEX idx_audit_log_actor ON audit_log (actor);                   -- never used by workload
-- intentionally missing: order_items(order_id), orders(customer_id)

-- ---------- bloat: churn cart_items with autovacuum disabled ----------
UPDATE cart_items SET quantity = quantity + 1, updated_at = now();
UPDATE cart_items SET quantity = quantity + 1, updated_at = now() WHERE cart_item_id % 2 = 0;
DELETE FROM cart_items WHERE cart_item_id % 3 = 0;

ANALYZE;
