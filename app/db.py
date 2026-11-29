import os

from fastapi import HTTPException
from sqlalchemy import URL, create_engine, text

engine = create_engine(
    URL.create(
        "postgresql+psycopg", username=os.getenv("DB_USER", "coffee"),
        database=os.getenv("DB_NAME", "coffee"),
        password=os.getenv("POSTGRES_PASSWORD", "coffee_demo"),
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
    ),
    connect_args={"connect_timeout": 5},
    pool_pre_ping=True,
)


def database():
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL search_path = coffee, pg_catalog"))
        yield connection


def run(db, sql, **params):
    return db.execute(text(sql), params)


def rows(db, sql, **params):
    return [dict(row) for row in run(db, sql, **params).mappings()]


def one(db, sql, **params):
    row = run(db, sql, **params).mappings().first()
    if row is None:
        raise HTTPException(404, "Запись не найдена")
    return dict(row)


def value(db, sql, **params):
    return run(db, sql, **params).scalar()


# Складские операции выполняются по очереди, чтобы две записи
# одновременно не использовали один и тот же остаток.
def lock_stock(db):
    run(db, "LOCK TABLE stock_movements IN SHARE ROW EXCLUSIVE MODE")


BALANCES = """
    SELECT i.id, i.name, i.kind, u.code AS unit, i.min_qty, i.target_qty,
           i.is_active, COALESCE(SUM(m.quantity_delta), 0) AS balance
    FROM ingredients i JOIN measurement_units u ON u.id = i.unit_id
    LEFT JOIN stock_movements m ON m.ingredient_id = i.id
    GROUP BY i.id, u.code
"""


def balances(db):
    return rows(db, BALANCES + " ORDER BY i.name, i.id")


def movement(db, ingredient, kind, user, delta, reason=None, date=None):
    return value(db, """
        INSERT INTO stock_movements
            (ingredient_id, kind_id, performed_by, quantity_delta, reason, occurred_at)
        VALUES (:ingredient, (SELECT id FROM movement_kinds WHERE code = :kind),
                :user, :delta, :reason, COALESCE(CAST(:date AS date), CURRENT_TIMESTAMP))
        RETURNING id
    """, ingredient=ingredient, kind=kind, user=user, delta=delta, reason=reason, date=date)

