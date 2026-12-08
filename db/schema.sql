BEGIN;

CREATE TABLE customer (
    id text PRIMARY KEY CHECK (id ~ '[^[:space:]]'),
    name text NOT NULL CHECK (name ~ '[^[:space:]]')
);

CREATE TABLE product (
    id text PRIMARY KEY CHECK (id ~ '[^[:space:]]'),
    name text NOT NULL CHECK (name ~ '[^[:space:]]'),
    price numeric(14, 2) NOT NULL CHECK (price BETWEEN 0 AND 999999999999.99)
);

CREATE TABLE sales_request (
    id text PRIMARY KEY CHECK (id ~ '[^[:space:]]'),
    customer_id text NOT NULL REFERENCES customer (id) ON DELETE RESTRICT,
    confirmed boolean NOT NULL DEFAULT false,
    agreed_total numeric(14, 2) CHECK (agreed_total BETWEEN 0 AND 999999999999.99),
    cancellation_reason text CHECK (cancellation_reason ~ '[^[:space:]]'),
    CHECK (NOT confirmed OR agreed_total IS NOT NULL)
);

CREATE TABLE stock (
    product_id text PRIMARY KEY REFERENCES product (id) ON DELETE RESTRICT,
    quantity bigint NOT NULL CHECK (quantity >= 0)
);

CREATE TABLE request_line (
    request_id text REFERENCES sales_request (id) ON DELETE RESTRICT,
    product_id text REFERENCES product (id) ON DELETE RESTRICT,
    quantity bigint NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (request_id, product_id)
);

CREATE TABLE reservation (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id text NOT NULL,
    product_id text NOT NULL,
    quantity bigint NOT NULL CHECK (quantity > 0),
    active boolean NOT NULL DEFAULT true,
    FOREIGN KEY (request_id, product_id)
        REFERENCES request_line (request_id, product_id) ON DELETE RESTRICT
);

CREATE INDEX sales_request_customer_idx ON sales_request (customer_id);
CREATE INDEX request_line_product_idx ON request_line (product_id);
CREATE INDEX reservation_line_idx ON reservation (request_id, product_id);
CREATE UNIQUE INDEX reservation_one_active_per_line_idx
    ON reservation (request_id, product_id) WHERE active;
CREATE INDEX reservation_active_product_idx ON reservation (product_id) WHERE active;

COMMIT;
