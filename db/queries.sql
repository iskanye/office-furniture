-- По умолчанию R1. Для другой заявки передайте psql -v request_id=R0.
\if :{?request_id}
\else
    \set request_id R1
\endif

SELECT id, customer_id, confirmed, agreed_total,
       cancellation_reason IS NOT NULL AS cancelled,
       cancellation_reason
FROM sales_request
WHERE id = :'request_id';

SELECT product_id, quantity
FROM request_line
WHERE request_id = :'request_id'
ORDER BY product_id;

SELECT id, request_id, product_id, quantity, active
FROM reservation
WHERE request_id = :'request_id'
ORDER BY id;

SELECT p.id AS product_id,
       COALESCE(s.quantity, 0) AS physical_quantity,
       COALESCE(SUM(r.quantity), 0) AS reserved_quantity,
       COALESCE(s.quantity, 0) - COALESCE(SUM(r.quantity), 0) AS available_quantity
FROM product AS p
LEFT JOIN stock AS s ON s.product_id = p.id
LEFT JOIN reservation AS r ON r.product_id = p.id AND r.active
GROUP BY p.id, s.quantity
ORDER BY p.id;
