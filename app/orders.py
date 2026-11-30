from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import allow
from .db import BALANCES, database, lock_stock, movement, one, rows, run, value

router = APIRouter()
barista = allow("barista")
view_orders = allow("barista", "administrator")

ORDER_LIST = """
    SELECT o.id, o.created_at, u.full_name, s.code AS status, s.name AS status_name,
           h.changed_at, COALESCE(SUM(oi.quantity * oi.unit_price), 0) AS total
    FROM orders o JOIN users u ON u.id = o.created_by
    JOIN order_status_history h ON h.id = (
        SELECT MAX(id) FROM order_status_history WHERE order_id = o.id
    )
    JOIN order_statuses s ON s.id = h.status_id
    LEFT JOIN order_items oi ON oi.order_id = o.id
"""


def list_orders(db, start=None, end=None, status=None, search="", completed_period=False):
    date_column = "h.changed_at" if completed_period else "o.created_at"
    orders = rows(db, ORDER_LIST + f"""
        WHERE (CAST(:start AS date) IS NULL OR {date_column} >= CAST(:start AS date))
          AND (CAST(:end AS date) IS NULL OR {date_column} < CAST(:end AS date) + 1)
          AND (CAST(:status AS text) IS NULL OR s.code = :status)
          AND (:search = '' OR CAST(o.id AS text) = :search OR EXISTS (
              SELECT 1 FROM order_items x JOIN menu_items p ON p.id = x.menu_item_id
              WHERE x.order_id = o.id AND p.name ILIKE '%' || :search || '%'
          ))
        GROUP BY o.id, u.full_name, s.code, s.name, h.changed_at
        ORDER BY o.created_at DESC, o.id DESC
    """, start=start, end=end, status=status, search=search.strip())
    if not orders:
        return orders
    items = rows(db, """
        SELECT oi.*, p.name, i.name AS milk_name
        FROM order_items oi JOIN menu_items p ON p.id = oi.menu_item_id
        LEFT JOIN ingredients i ON i.id = oi.milk_ingredient_id
        WHERE oi.order_id = ANY(:ids) ORDER BY oi.id
    """, ids=[order["id"] for order in orders])
    toppings = rows(db, """
        SELECT t.order_item_id, t.topping_ingredient_id, t.quantity_per_drink, i.name
        FROM order_item_toppings t JOIN ingredients i ON i.id = t.topping_ingredient_id
        JOIN order_items oi ON oi.id = t.order_item_id
        WHERE oi.order_id = ANY(:ids) ORDER BY i.name
    """, ids=[order["id"] for order in orders])
    by_item = defaultdict(list)
    for topping in toppings:
        by_item[topping["order_item_id"]].append(topping)
    by_order = defaultdict(list)
    for item in items:
        item["toppings"] = by_item[item["id"]]
        by_order[item["order_id"]].append(item)
    prepared = set(run(db, """
        SELECT order_id FROM order_consumptions WHERE order_id = ANY(:ids)
    """, ids=[order["id"] for order in orders]).scalars())
    for order in orders:
        order["items"] = by_order[order["id"]]
        order["prepared"] = order["id"] in prepared
    return orders


@router.get("/orders")
def get_orders(start: date | None = None, end: date | None = None, status: str | None = None,
               search: str = "", user=Depends(view_orders), db=Depends(database, scope="function")):
    return list_orders(db, start, end, status, search)


class Topping(BaseModel):
    ingredient_id: int
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=3)


class Item(BaseModel):
    menu_item_id: int
    quantity: int = Field(ge=1, le=999)
    notes: str = Field(default="", max_length=300)
    milk_ingredient_id: int | None = None
    toppings: list[Topping] = Field(default_factory=list, max_length=20)


class Order(BaseModel):
    items: list[Item] = Field(min_length=1, max_length=100)


def allows_toppings(category: str) -> bool:
    return category.strip().casefold() == "кофе"


def status_locked(db, order_id):
    one(db, "SELECT id FROM orders WHERE id = :id FOR UPDATE", id=order_id)
    return value(db, """
        SELECT s.code FROM order_status_history h JOIN order_statuses s ON s.id = h.status_id
        WHERE h.order_id = :id ORDER BY h.id DESC LIMIT 1
    """, id=order_id)


def set_status(db, order_id, status, user_id):
    run(db, """
        INSERT INTO order_status_history (order_id, status_id, changed_by)
        SELECT :id, id, :user FROM order_statuses WHERE code = :status
    """, id=order_id, status=status, user=user_id)


def save_items(db, order_id, items):
    run(db, """
        DELETE FROM order_item_toppings
        WHERE order_item_id IN (SELECT id FROM order_items WHERE order_id = :id)
    """, id=order_id)
    run(db, """
        DELETE FROM order_item_recipe_versions
        WHERE order_item_id IN (SELECT id FROM order_items WHERE order_id = :id)
    """, id=order_id)
    run(db, "DELETE FROM order_items WHERE order_id = :id", id=order_id)

    for item in items:
        product = one(db, """
            SELECT p.price, p.name, c.name AS category, (
                SELECT id FROM recipe_versions WHERE menu_item_id = p.id
                AND published_at IS NOT NULL ORDER BY version_no DESC LIMIT 1
            ) AS recipe_id
            FROM menu_items p JOIN menu_categories c ON c.id = p.category_id
            WHERE p.id = :id AND p.is_active AND p.is_available AND c.is_active
        """, id=item.menu_item_id)
        if product["recipe_id"] is None:
            raise HTTPException(409, "Для позиции нет техкарты: " + product["name"])
        if item.toppings and not allows_toppings(product["category"]):
            raise HTTPException(422, "Топпинги доступны только для кофе")
        if item.milk_ingredient_id is not None:
            one(db, """
                SELECT m.ingredient_id FROM milk_types m JOIN ingredients i ON i.id = m.ingredient_id
                WHERE i.id = :id AND i.is_active AND EXISTS (
                    SELECT 1 FROM recipe_components rc JOIN milk_types base ON base.ingredient_id = rc.ingredient_id
                    WHERE rc.recipe_version_id = :recipe
                )
            """, id=item.milk_ingredient_id, recipe=product["recipe_id"])
        item_id = value(db, """
            INSERT INTO order_items (order_id, menu_item_id, quantity, unit_price, notes, milk_ingredient_id)
            VALUES (:order_id, :product, :quantity, :price, :notes, :milk) RETURNING id
        """, order_id=order_id, product=item.menu_item_id, quantity=item.quantity,
                      price=product["price"], notes=item.notes.strip() or None, milk=item.milk_ingredient_id)
        run(db, """
            INSERT INTO order_item_recipe_versions (order_item_id, recipe_version_id)
            VALUES (:item, :recipe)
        """, item=item_id, recipe=product["recipe_id"])
        if len({t.ingredient_id for t in item.toppings}) != len(item.toppings):
            raise HTTPException(422, "Топпинг в позиции должен быть указан один раз")
        for topping in item.toppings:
            one(db, """
                SELECT i.id FROM toppings t JOIN ingredients i ON i.id = t.ingredient_id
                WHERE i.id = :id AND i.is_active
            """, id=topping.ingredient_id)
            run(db, """
                INSERT INTO order_item_toppings (order_item_id, topping_ingredient_id, quantity_per_drink)
                VALUES (:item, :topping, :amount)
            """, item=item_id, topping=topping.ingredient_id, amount=topping.amount)


def order_total(db, order_id):
    return {"id": order_id, "total": value(db, """
        SELECT SUM(quantity * unit_price) FROM order_items WHERE order_id = :id
    """, id=order_id)}


@router.post("/orders", status_code=201)
def create(data: Order, user=Depends(barista), db=Depends(database, scope="function")):
    order_id = value(db, "INSERT INTO orders (created_by) VALUES (:user) RETURNING id", user=user["id"])
    save_items(db, order_id, data.items)
    set_status(db, order_id, "new", user["id"])
    return order_total(db, order_id)


@router.put("/orders/{order_id}")
def edit(order_id: int, data: Order, user=Depends(barista), db=Depends(database, scope="function")):
    if status_locked(db, order_id) != "new":
        raise HTTPException(409, "Состав можно изменить только у нового заказа")
    save_items(db, order_id, data.items)
    return order_total(db, order_id)


def check_stock(db, order_id):
    needed = rows(db, """
        SELECT ingredient_id, SUM(amount) AS amount FROM (
            SELECT CASE WHEN m.ingredient_id IS NOT NULL AND oi.milk_ingredient_id IS NOT NULL
                        THEN oi.milk_ingredient_id ELSE rc.ingredient_id END AS ingredient_id,
                   oi.quantity * rc.quantity AS amount
            FROM order_items oi JOIN order_item_recipe_versions v ON v.order_item_id = oi.id
            JOIN recipe_components rc ON rc.recipe_version_id = v.recipe_version_id
            LEFT JOIN milk_types m ON m.ingredient_id = rc.ingredient_id
            WHERE oi.order_id = :id
            UNION ALL
            SELECT t.topping_ingredient_id, oi.quantity * t.quantity_per_drink
            FROM order_items oi JOIN order_item_toppings t ON t.order_item_id = oi.id
            WHERE oi.order_id = :id
        ) AS amounts GROUP BY ingredient_id
    """, id=order_id)
    available = {row["id"]: row for row in rows(db, BALANCES)}
    shortage = []
    for row in needed:
        ingredient = available[row["ingredient_id"]]
        if row["amount"] > ingredient["balance"]:
            shortage.append(ingredient["name"])
    if shortage:
        raise HTTPException(409, "Недостаточно ингредиентов: " + ", ".join(shortage))
    return needed


@router.post("/orders/{order_id}/{action}")
def change_status(order_id: int, action: Literal["confirm", "prepare", "complete", "cancel"],
                  user=Depends(barista), db=Depends(database, scope="function")):
    status = status_locked(db, order_id)
    allowed = {"new": ["confirm", "cancel"], "in_progress": ["prepare", "complete", "cancel"]}
    if action not in allowed.get(status, []):
        raise HTTPException(409, "Действие недоступно для текущего статуса заказа")

    if action == "confirm":
        unavailable = value(db, """
            SELECT p.name FROM order_items oi JOIN menu_items p ON p.id = oi.menu_item_id
            JOIN menu_categories c ON c.id = p.category_id
            WHERE oi.order_id = :id AND NOT (p.is_active AND p.is_available AND c.is_active)
            LIMIT 1
        """, id=order_id)
        if unavailable:
            raise HTTPException(409, "Позиция больше недоступна: " + unavailable)
        lock_stock(db)
        check_stock(db, order_id)
        run(db, """
            UPDATE order_items oi SET unit_price = p.price FROM menu_items p
            WHERE p.id = oi.menu_item_id AND oi.order_id = :id
        """, id=order_id)
        set_status(db, order_id, "in_progress", user["id"])
    elif action == "cancel":
        set_status(db, order_id, "cancelled", user["id"])
    else:
        consumption = value(db, "SELECT id FROM order_consumptions WHERE order_id = :id", id=order_id)
        if consumption is None:
            lock_stock(db)
            needed = check_stock(db, order_id)
            consumption = value(db, """
                INSERT INTO order_consumptions (order_id, recorded_by)
                VALUES (:id, :user) RETURNING id
            """, id=order_id, user=user["id"])
            for row in needed:
                movement_id = movement(db, row["ingredient_id"], "order_writeoff", user["id"],
                                       -row["amount"], f"Заказ №{order_id}")
                run(db, """
                    INSERT INTO order_consumption_movements (consumption_id, movement_id)
                    VALUES (:consumption, :movement)
                """, consumption=consumption, movement=movement_id)
        if action == "complete":
            set_status(db, order_id, "completed", user["id"])
    return order_total(db, order_id)

