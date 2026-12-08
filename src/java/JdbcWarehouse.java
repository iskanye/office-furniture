package ru.mirea.furniture;

import java.math.BigDecimal;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Function;

final class JdbcWarehouse {
    private final String url;
    private final String user;
    private final String password;

    JdbcWarehouse(String url, String user, String password) {
        if (url == null || url.isBlank() || user == null || user.isBlank()) {
            throw new IllegalArgumentException("Задайте FURNITURE_DB_URL и FURNITURE_DB_USER");
        }
        this.url = url;
        this.user = user;
        this.password = password;
    }

    OperationResult execute(String requestId, Function<Warehouse, Operation> operation)
            throws SQLException {
        try (Connection db = DriverManager.getConnection(url, user, password)) {
            db.setTransactionIsolation(Connection.TRANSACTION_READ_COMMITTED);
            db.setAutoCommit(false);
            try {
                Warehouse warehouse = load(db, requestId);
                OperationResult result = warehouse == null
                        ? new OperationResult.Rejected("Заявка не найдена: " + requestId)
                        : operation.apply(warehouse).apply();
                if (result instanceof OperationResult.Reserved reserved) {
                    saveReservations(db, reserved.requestId(), warehouse.reservations());
                } else if (result instanceof OperationResult.Cancelled cancelled) {
                    saveCancellation(db, cancelled);
                }
                db.commit();
                return result;
            } catch (SQLException | RuntimeException error) {
                try {
                    db.rollback();
                } catch (SQLException rollbackError) {
                    error.addSuppressed(rollbackError);
                }
                throw error;
            }
        }
    }

    private static Warehouse load(Connection db, String requestId) throws SQLException {
        String requestSql = """
                SELECT r.id, r.customer_id, c.name, r.confirmed, r.agreed_total,
                       r.cancellation_reason
                FROM sales_request AS r
                JOIN customer AS c ON c.id = r.customer_id
                WHERE r.id = ?
                FOR NO KEY UPDATE OF r
                """;
        try (PreparedStatement query = db.prepareStatement(requestSql)) {
            query.setString(1, requestId);
            try (ResultSet row = query.executeQuery()) {
                if (!row.next()) {
                    return null;
                }
                Customer customer = new Customer(row.getString("customer_id"), row.getString("name"));
                Map<String, Product> products = new HashMap<>();
                Map<String, Stock> stocks = new HashMap<>();
                lockProducts(db, requestId);
                List<RequestLine> lines = loadLines(db, requestId, products, stocks);
                BigDecimal agreedTotal = row.getBigDecimal("agreed_total");
                String cancellationReason = row.getString("cancellation_reason");
                Request request = new Request(
                        row.getString("id"),
                        customer.id(),
                        row.getBoolean("confirmed"),
                        agreedTotal == null ? null : agreedTotal.toPlainString(),
                        lines,
                        cancellationReason != null,
                        cancellationReason);
                return new Warehouse(Map.of(customer.id(), customer), products, stocks,
                        loadActiveReservations(db, requestId), request);
            }
        }
    }

    private static void lockProducts(Connection db, String requestId) throws SQLException {
        String sql = """
                SELECT p.id
                FROM product AS p
                JOIN request_line AS l ON l.product_id = p.id
                WHERE l.request_id = ?
                ORDER BY p.id
                FOR NO KEY UPDATE OF p
                """;
        try (PreparedStatement query = db.prepareStatement(sql)) {
            query.setString(1, requestId);
            query.execute();
        }
    }

    private static List<RequestLine> loadLines(
            Connection db, String requestId, Map<String, Product> products, Map<String, Stock> stocks)
            throws SQLException {
        String sql = """
                SELECT p.id, p.name, p.price, l.quantity, s.quantity AS stock_quantity
                FROM request_line AS l
                JOIN product AS p ON p.id = l.product_id
                LEFT JOIN stock AS s ON s.product_id = p.id
                WHERE l.request_id = ?
                ORDER BY p.id
                """;
        List<RequestLine> lines = new ArrayList<>();
        try (PreparedStatement query = db.prepareStatement(sql)) {
            query.setString(1, requestId);
            try (ResultSet rows = query.executeQuery()) {
                while (rows.next()) {
                    String productId = rows.getString("id");
                    products.put(productId,
                            new Product(productId, rows.getString("name"), rows.getBigDecimal("price")));
                    BigDecimal stock = rows.getBigDecimal("stock_quantity");
                    if (stock != null) {
                        stocks.put(productId, new Stock(productId, stock));
                    }
                    lines.add(new RequestLine(productId, rows.getBigDecimal("quantity")));
                }
            }
        }
        return lines;
    }

    private static List<Reservation> loadActiveReservations(Connection db, String requestId)
            throws SQLException {
        String sql = """
                SELECT r.id, r.request_id, r.product_id, r.quantity
                FROM request_line AS l
                JOIN reservation AS r ON r.product_id = l.product_id
                WHERE l.request_id = ? AND r.active
                """;
        List<Reservation> reservations = new ArrayList<>();
        try (PreparedStatement query = db.prepareStatement(sql)) {
            query.setString(1, requestId);
            try (ResultSet rows = query.executeQuery()) {
                while (rows.next()) {
                    reservations.add(new Reservation(
                            rows.getString("id"), rows.getString("request_id"),
                            rows.getString("product_id"), rows.getBigDecimal("quantity"), true));
                }
            }
        }
        return reservations;
    }

    private static void saveReservations(
            Connection db, String requestId, List<Reservation> reservations) throws SQLException {
        String sql = """
                INSERT INTO reservation (request_id, product_id, quantity) VALUES (?, ?, ?)
                """;
        try (PreparedStatement insert = db.prepareStatement(sql)) {
            for (Reservation reservation : reservations) {
                if (reservation.active() && requestId.equals(reservation.requestId())) {
                    insert.setString(1, requestId);
                    insert.setString(2, reservation.productId());
                    insert.setBigDecimal(3, reservation.quantity());
                    insert.addBatch();
                }
            }
            insert.executeBatch();
        }
    }

    private static void saveCancellation(Connection db, OperationResult.Cancelled result)
            throws SQLException {
        try (PreparedStatement release = db.prepareStatement("""
                UPDATE reservation SET active = false WHERE request_id = ? AND active
                """)) {
            release.setString(1, result.requestId());
            if (release.executeUpdate() != result.releasedReservations()) {
                throw new SQLException("Изменилось число активных резервов");
            }
        }
        try (PreparedStatement cancel = db.prepareStatement("""
                UPDATE sales_request SET cancellation_reason = ? WHERE id = ?
                """)) {
            cancel.setString(1, result.reason());
            cancel.setString(2, result.requestId());
            if (cancel.executeUpdate() != 1) {
                throw new SQLException("Заявку не удалось обновить");
            }
        }
    }
}
