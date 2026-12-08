"""Run the KT4 CLI and compare its output with state in PostgreSQL."""
import json
import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
JAR = ROOT / "src/java/target/furniture.jar"
SNAPSHOT = """
    SELECT json_build_object(
        'requests', (SELECT json_object_agg(
                         id, json_build_array(cancellation_reason IS NOT NULL, cancellation_reason))
                     FROM sales_request),
        'reserves', (SELECT json_agg(json_build_array(request_id, product_id, quantity, active)
                                     ORDER BY id) FROM reservation),
        'stock', (SELECT json_object_agg(product_id, quantity) FROM stock)
    )
"""
SEED_RESERVE = ["R0", "T1", 2, True]


def run(command, env):
    return subprocess.run(command, env=env, check=False, capture_output=True,
                          text=True, encoding="utf-8", timeout=20)


def psql(env, *args):
    result = run(["psql", "-XqAt", "-v", "ON_ERROR_STOP=1", *args], env)
    if result.returncode:
        raise RuntimeError(result.stderr)
    return result.stdout.strip()


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"Ожидалось {expected!r}, получено {actual!r}")


@contextmanager
def fixture():
    # Each scenario receives a new database schema. Never reset existing data.
    schema = "kt4_test_" + uuid4().hex
    env = os.environ.copy()
    host = env.setdefault("PGHOST", "127.0.0.1")
    port = env.setdefault("PGPORT", "5432")
    database = env["PGDATABASE"]
    env["PGCLIENTENCODING"] = "UTF8"
    env["PGOPTIONS"] = f"-c search_path={schema}"
    env["FURNITURE_DB_URL"] = (
        f"jdbc:postgresql://{host}:{port}/{quote(database, safe='')}"
        f"?currentSchema={schema}&ApplicationName={schema}&connectTimeout=5&socketTimeout=10"
    )
    env["FURNITURE_DB_USER"] = env["PGUSER"]
    env["FURNITURE_DB_PASSWORD"] = env.get("PGPASSWORD", "")
    psql(env, "-c", f"CREATE SCHEMA {schema}")
    try:
        psql(env, "-f", str(ROOT / "db/schema.sql"), "-f", str(ROOT / "db/seed.sql"))
        yield env, schema
    finally:
        psql(env, "-c", f"DROP SCHEMA {schema} CASCADE")


def snapshot(env):
    return json.loads(psql(env, "-c", SNAPSHOT))


def reserve(request_id, total):
    return {"status": "reserved", "request_id": request_id, "total": total}


def reject(reason, **fields):
    return {"status": "rejected", "reason": reason, **fields}


def command(env, *args, exit_code=0):
    result = run(["java", "-jar", str(JAR), *args], env)
    check(result.returncode, exit_code)
    return json.loads(result.stdout)


def verify_command(env, args, expected, before, reserves=None, cancelled=None, exit_code=0):
    actual = command(env, *args, exit_code=exit_code)
    check(actual, expected)
    after = snapshot(env)
    expected_requests = dict(before["requests"])
    if cancelled:
        request_id, reason = cancelled
        expected_requests[request_id] = [True, reason]
    check(after, {
        "requests": expected_requests,
        "reserves": before["reserves"] if reserves is None else reserves,
        "stock": {"T1": 10, "K1": 6},
    })
    return actual


def report(case_id, result, state):
    print(f"{case_id} PASS {json.dumps(result, ensure_ascii=False, sort_keys=True)}; {state}")


def check_read_only_cases():
    scenarios = [
        ("T-02", ("reserve", "R-SHORT"),
         reject("Недостаточно товара", shortages=[{"product_id": "T1", "missing": 1}])),
        ("T-04", ("reserve", "R-WAIT"),
         {"status": "awaiting_confirmation", "total": "8500.00"}),
        ("T-05", ("reserve", "R-PRICE"), reject("Согласованная цена изменилась", total="12500.00")),
        ("T-06", ("reserve", "R-EMPTY"), reject("В заявке нет позиций")),
        ("T-07", ("reserve", "R-MISSING"), reject("Заявка не найдена: R-MISSING")),
        ("T-11", ("cancel", "R1", "Отказ"), reject("У заказа нет активного резерва")),
        ("T-12", ("cancel", "R-MISSING", "Отказ"), reject("Заявка не найдена: R-MISSING")),
    ]
    for case_id, args, expected in scenarios:
        with fixture() as (env, _):
            actual = verify_command(env, args, expected, snapshot(env))
            report(case_id, actual, "заявки, резервы и физические остатки совпали с seed.sql")


def check_reserve_and_cancel():
    with fixture() as (env, _):
        original = snapshot(env)
        active = [SEED_RESERVE, ["R1", "K1", 1, True], ["R1", "T1", 2, True]]
        actual = verify_command(env, ("reserve", "R1"), reserve("R1", "33500.00"),
                                original, reserves=active)
        report("T-01", actual, "R1: K1=1 и T1=2 активны; R0 и остатки прежние")

        reserved = snapshot(env)
        actual = verify_command(env, ("cancel", "R1", "   "),
                                reject("Укажите причину отмены"), reserved)
        report("T-10", actual, "оба резерва R1 остались активными; отмена не записана")

        psql(env, "-c", """
            ALTER TABLE sales_request ADD CHECK (cancellation_reason IS DISTINCT FROM 'Тест отката')
        """)
        db_error = reject("Ошибка базы данных (SQLSTATE 23514)")
        actual = verify_command(env, ("cancel", "R1", "Тест отката"), db_error,
                                reserved, exit_code=1)
        report("T-14", actual, "отмена не записана; UPDATE обоих резервов откачен")

        reason = "Покупатель отказался"
        expected = {"status": "cancelled", "request_id": "R1",
                    "reason": reason, "released_reservations": 2}
        inactive = [SEED_RESERVE, ["R1", "K1", 1, False], ["R1", "T1", 2, False]]
        actual = verify_command(env, ("cancel", "R1", f" {reason} "), expected,
                                reserved, reserves=inactive, cancelled=("R1", reason))
        report("T-09", actual, "R1 отменена; две записи неактивны; R0 и остатки прежние")

        cancelled = snapshot(env)
        actual = verify_command(env, ("cancel", "R1", "Новая причина"),
                                reject("Заказ уже отменён"), cancelled)
        report("T-15", actual, "исходная причина и две неактивные записи сохранены")

        actual = verify_command(env, ("reserve", "R1"), reject("Заказ отменён"), cancelled)
        report("T-16", actual, "резервы отменённой заявки не восстановлены")

        exact = [*inactive, ["R-EXACT", "T1", 8, True]]
        actual = verify_command(env, ("reserve", "R-EXACT"), reserve("R-EXACT", "100000.00"),
                                cancelled, reserves=exact)
        report("T-17", actual, "8 столов зарезервировано; неактивный резерв R1 не учтён")


def check_exact_and_retry():
    with fixture() as (env, _):
        active = [SEED_RESERVE, ["R-EXACT", "T1", 8, True]]
        actual = verify_command(env, ("reserve", "R-EXACT"), reserve("R-EXACT", "100000.00"),
                                snapshot(env), reserves=active)
        report("T-03", actual, "T1: физически 10, активный резерв 10, доступно 0")
        actual = verify_command(env, ("reserve", "R-EXACT"),
                                reject("Заявка уже зарезервирована"), snapshot(env))
        report("T-08", actual, "для R-EXACT осталась одна активная строка на 8 столов")


def check_reserve_rollback():
    with fixture() as (env, _):
        psql(env, "-c", """
            ALTER TABLE reservation ADD CHECK (request_id <> 'R1' OR product_id <> 'T1')
        """)
        actual = verify_command(env, ("reserve", "R1"), reject("Ошибка базы данных (SQLSTATE 23514)"),
                                snapshot(env), exit_code=1)
        identity = psql(env, "-c", "SELECT last_value FROM reservation_id_seq")
        check(identity, "3")  # The batch attempted both inserts, K1 then T1.
        report("T-13", actual, "R1: 0 записей после двух попыток вставки; остался резерв R0")


def check_competition():
    with fixture() as (env, schema):
        # Pause the winning transaction at insertion so the other JVM must wait for its lock.
        psql(env, "-c", """
            CREATE FUNCTION pause_reservation() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                PERFORM pg_sleep(2);
                RETURN NEW;
            END $$;
            CREATE TRIGGER pause_race BEFORE INSERT ON reservation
                FOR EACH ROW EXECUTE FUNCTION pause_reservation();
        """)
        before = snapshot(env)
        args = ["java", "-jar", str(JAR), "reserve"]
        with subprocess.Popen([*args, "R-RACE-A"], env=env, stdout=subprocess.PIPE,
                              encoding="utf-8") as a, subprocess.Popen(
                [*args, "R-RACE-B"], env=env, stdout=subprocess.PIPE, encoding="utf-8") as b:
            saw_lock = False
            while a.poll() is None and b.poll() is None:
                saw_lock = psql(env, "-c", f"""
                    SELECT EXISTS (SELECT 1 FROM pg_stat_activity
                        WHERE application_name = '{schema}' AND wait_event_type = 'Lock')
                """) == "t"
                if saw_lock:
                    break
                time.sleep(0.05)
            results = [json.loads(process.communicate(timeout=10)[0]) for process in (a, b)]
            check([a.returncode, b.returncode], [0, 0])
        check(saw_lock, True)
        winner, loser = sorted(results, key=lambda result: result["status"], reverse=True)
        request_id = winner.get("request_id")
        if request_id not in {"R-RACE-A", "R-RACE-B"}:
            raise AssertionError(f"Нет победителя: {results!r}")
        check(winner, reserve(request_id, "100000.00"))
        check(loser, reject("Недостаточно товара", shortages=[{"product_id": "T1", "missing": 8}]))
        check(snapshot(env), {
            **before, "reserves": [SEED_RESERVE, [request_id, "T1", 8, True]],
        })
        report("T-18", results, f"победила {request_id}; T1: зарезервировано 10; наблюдалось ожидание блокировки")


if __name__ == "__main__":
    check_reserve_and_cancel()
    check_read_only_cases()
    check_exact_and_retry()
    check_reserve_rollback()
    check_competition()
