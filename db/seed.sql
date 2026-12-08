BEGIN;

INSERT INTO customer (id, name) VALUES ('C1', 'ООО Пример');
INSERT INTO product (id, name, price) VALUES
    ('T1', 'Стол', 12500.00),
    ('K1', 'Кресло', 8500.00);
INSERT INTO stock (product_id, quantity) VALUES ('T1', 10), ('K1', 6);

INSERT INTO sales_request (id, customer_id, confirmed, agreed_total) VALUES
    ('R0', 'C1', true, 25000.00),
    ('R1', 'C1', true, 33500.00),
    ('R-EXACT', 'C1', true, 100000.00),
    ('R-SHORT', 'C1', true, 121000.00),
    ('R-WAIT', 'C1', false, NULL),
    ('R-PRICE', 'C1', true, 12499.00),
    ('R-EMPTY', 'C1', true, 0.00),
    ('R-RACE-A', 'C1', true, 100000.00),
    ('R-RACE-B', 'C1', true, 100000.00);

INSERT INTO request_line (request_id, product_id, quantity) VALUES
    ('R0', 'T1', 2),
    ('R1', 'T1', 2), ('R1', 'K1', 1),
    ('R-EXACT', 'T1', 8),
    ('R-SHORT', 'T1', 9), ('R-SHORT', 'K1', 1),
    ('R-WAIT', 'K1', 1),
    ('R-PRICE', 'T1', 1),
    ('R-RACE-A', 'T1', 8), ('R-RACE-B', 'T1', 8);

INSERT INTO reservation (request_id, product_id, quantity) VALUES ('R0', 'T1', 2);

COMMIT;
