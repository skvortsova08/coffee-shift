from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import allow
from .db import BALANCES, balances, database, lock_stock, movement, one, rows, run, value

router = APIRouter()
keeper = allow("storekeeper")
stock_view = allow("storekeeper", "administrator")


@router.get("/stock")
def stock(user=Depends(stock_view), db=Depends(database, scope="function")):
    return balances(db)


class Ingredient(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["beans", "milk", "topping", "food", "other"]
    unit: Literal["g", "ml", "pcs"]
    min_qty: Decimal = Field(ge=0, max_digits=14, decimal_places=3)
    target_qty: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)
    is_active: bool = True


@router.post("/ingredients")
@router.put("/ingredients/{ingredient_id}")
def save_ingredient(data: Ingredient, ingredient_id: int | None = None,
                    user=Depends(keeper), db=Depends(database, scope="function")):
    params = data.model_dump()
    params["name"] = data.name.strip()
    if not params["name"]:
        raise HTTPException(422, "Укажите название ингредиента")
    if data.target_qty is not None and data.target_qty < data.min_qty:
        raise HTTPException(422, "Целевой остаток должен быть не меньше минимального")
    if data.kind in ("milk", "topping") and data.unit != "ml":
        raise HTTPException(422, "Для молока и топпингов укажите миллилитры")
    lock_stock(db)
    if ingredient_id is None:
        ingredient_id = value(db, """
            INSERT INTO ingredients (name, kind, unit_id, min_qty, target_qty, is_active)
            VALUES (:name, :kind, (SELECT id FROM measurement_units WHERE code = :unit),
                    :min_qty, :target_qty, :is_active) RETURNING id
        """, **params)
    else:
        before = one(db, """
            SELECT i.kind, u.code AS unit FROM ingredients i
            JOIN measurement_units u ON u.id = i.unit_id WHERE i.id = :id
        """, id=ingredient_id)
        if before["kind"] != data.kind or before["unit"] != data.unit:
            raise HTTPException(409, "Тип и единица измерения задаются при создании карточки")
        run(db, """
            UPDATE ingredients SET name = :name, min_qty = :min_qty,
                   target_qty = :target_qty, is_active = :is_active WHERE id = :id
        """, id=ingredient_id, **params)
    if data.kind == "milk":
        run(db, "INSERT INTO milk_types VALUES (:id) ON CONFLICT DO NOTHING", id=ingredient_id)
    if data.kind == "topping":
        run(db, "INSERT INTO toppings VALUES (:id) ON CONFLICT DO NOTHING", id=ingredient_id)
    return {"id": ingredient_id}


class StockAmount(BaseModel):
    ingredient_id: int
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=3)


class Receipt(StockAmount):
    date: date
    supplier: str = Field(default="", max_length=100)
    document: str = Field(default="", max_length=200)


class Writeoff(StockAmount):
    reason: str = Field(min_length=1, max_length=300)


@router.post("/stock/receipt")
def receipt(data: Receipt, user=Depends(keeper), db=Depends(database, scope="function")):
    lock_stock(db)
    one(db, "SELECT id FROM ingredients WHERE id = :id AND is_active", id=data.ingredient_id)
    supplier_id = None
    if data.supplier.strip():
        supplier_id = value(db, "SELECT id FROM suppliers WHERE name = :name AND is_active ORDER BY id LIMIT 1",
                            name=data.supplier.strip())
        if supplier_id is None:
            supplier_id = value(db, "INSERT INTO suppliers (name) VALUES (:name) RETURNING id",
                                name=data.supplier.strip())
    move = movement(db, data.ingredient_id, "receipt", user["id"], data.amount, date=data.date)
    run(db, """
        INSERT INTO stock_receipt_details (movement_id, supplier_id, source_doc)
        VALUES (:move, :supplier, :document)
    """, move=move, supplier=supplier_id, document=data.document.strip() or None)
    return {"id": move}


@router.post("/stock/writeoff")
def writeoff(data: Writeoff, user=Depends(keeper), db=Depends(database, scope="function")):
    if not data.reason.strip():
        raise HTTPException(422, "Укажите причину списания")
    lock_stock(db)
    ingredient = one(db, f"SELECT balance FROM ({BALANCES}) AS stock WHERE id = :id",
                     id=data.ingredient_id)
    if data.amount > ingredient["balance"]:
        raise HTTPException(409, "Недостаточный остаток ингредиента")
    return {"id": movement(db, data.ingredient_id, "manual_writeoff", user["id"],
                           -data.amount, data.reason.strip())}


def movements(db, start=None, end=None, kind=None, ingredient=None):
    return rows(db, """
        SELECT m.id, m.occurred_at, k.code AS kind, k.name AS kind_name, i.name,
               u.code AS unit, m.quantity_delta, m.reason, s.name AS supplier,
               d.source_doc, p.full_name
        FROM stock_movements m JOIN movement_kinds k ON k.id = m.kind_id
        JOIN ingredients i ON i.id = m.ingredient_id JOIN measurement_units u ON u.id = i.unit_id
        JOIN users p ON p.id = m.performed_by
        LEFT JOIN stock_receipt_details d ON d.movement_id = m.id
        LEFT JOIN suppliers s ON s.id = d.supplier_id
        WHERE (CAST(:start AS date) IS NULL OR m.occurred_at >= CAST(:start AS date))
          AND (CAST(:end AS date) IS NULL OR m.occurred_at < CAST(:end AS date) + 1)
          AND (CAST(:kind AS text) IS NULL OR k.code = :kind)
          AND (CAST(:ingredient AS bigint) IS NULL OR i.id = :ingredient)
        ORDER BY m.occurred_at DESC, m.id DESC
    """, start=start, end=end, kind=kind, ingredient=ingredient)


@router.get("/stock/movements")
def journal(start: date | None = None, end: date | None = None, kind: str | None = None,
            ingredient: int | None = None, user=Depends(stock_view), db=Depends(database, scope="function")):
    return movements(db, start, end, kind, ingredient)


def inventory(db, inventory_id):
    result = one(db, """
        SELECT v.id, s.code AS status, s.name AS status_name, v.created_at
        FROM inventories v JOIN inventory_statuses s ON s.id = v.status_id WHERE v.id = :id
    """, id=inventory_id)
    result["lines"] = rows(db, """
        SELECT l.id, l.ingredient_id, i.name, u.code AS unit, l.expected_qty, l.actual_qty,
               l.actual_qty - l.expected_qty AS delta
        FROM inventory_lines l JOIN ingredients i ON i.id = l.ingredient_id
        JOIN measurement_units u ON u.id = i.unit_id
        WHERE l.inventory_id = :id ORDER BY i.name, l.id
    """, id=inventory_id)
    return result


@router.get("/inventories")
def inventory_list(user=Depends(keeper), db=Depends(database, scope="function")):
    return rows(db, """
        SELECT v.id, s.name AS status_name, v.created_at
        FROM inventories v JOIN inventory_statuses s ON s.id = v.status_id ORDER BY v.id DESC
    """)


@router.get("/inventories/{inventory_id}")
def get_inventory(inventory_id: int, user=Depends(keeper), db=Depends(database, scope="function")):
    return inventory(db, inventory_id)


@router.post("/inventories")
def create_inventory(user=Depends(keeper), db=Depends(database, scope="function")):
    lock_stock(db)
    ingredients = [row for row in balances(db) if row["is_active"]]
    if not ingredients:
        raise HTTPException(409, "Нет активных ингредиентов для пересчёта")
    inventory_id = value(db, """
        INSERT INTO inventories (status_id, created_by)
        SELECT id, :user FROM inventory_statuses WHERE code = 'draft' RETURNING id
    """, user=user["id"])
    for row in ingredients:
        run(db, """
            INSERT INTO inventory_lines (inventory_id, ingredient_id, expected_qty)
            VALUES (:id, :ingredient, :amount)
        """, id=inventory_id, ingredient=row["id"], amount=row["balance"])
    return inventory(db, inventory_id)


class CountLine(BaseModel):
    id: int
    actual_qty: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)


class Count(BaseModel):
    lines: list[CountLine]
    review: bool = True


@router.put("/inventories/{inventory_id}")
def count(inventory_id: int, data: Count, user=Depends(keeper), db=Depends(database, scope="function")):
    one(db, "SELECT id FROM inventories WHERE id = :id FOR UPDATE", id=inventory_id)
    current = inventory(db, inventory_id)
    if current["status"] == "confirmed":
        raise HTTPException(409, "Ведомость уже подтверждена")
    actual = {line.id: line.actual_qty for line in data.lines}
    if set(actual) != {line["id"] for line in current["lines"]}:
        raise HTTPException(422, "Ведомость должна содержать все строки")
    if data.review and any(amount is None for amount in actual.values()):
        raise HTTPException(422, "Введите фактический остаток по всем ингредиентам")
    lock_stock(db)
    expected = {row["id"]: row["balance"] for row in balances(db)}
    for line in current["lines"]:
        run(db, "UPDATE inventory_lines SET actual_qty = :actual, expected_qty = :expected WHERE id = :id",
            id=line["id"], actual=actual[line["id"]], expected=expected[line["ingredient_id"]])
    run(db, """
        UPDATE inventories SET status_id = (SELECT id FROM inventory_statuses WHERE code = :status)
        WHERE id = :id
    """, id=inventory_id, status="pending" if data.review else "draft")
    return inventory(db, inventory_id)


@router.post("/inventories/{inventory_id}/confirm")
def confirm_inventory(inventory_id: int, user=Depends(keeper), db=Depends(database, scope="function")):
    one(db, "SELECT id FROM inventories WHERE id = :id FOR UPDATE", id=inventory_id)
    current = inventory(db, inventory_id)
    if current["status"] != "pending":
        raise HTTPException(409, "Сначала выполните сверку остатков")
    lock_stock(db)
    expected = {row["id"]: row["balance"] for row in balances(db)}
    for line in current["lines"]:
        if expected[line["ingredient_id"]] != line["expected_qty"]:
            raise HTTPException(409, "Остатки изменились. Повторите пересчёт и сверку")
        if line["delta"]:
            move = movement(db, line["ingredient_id"], "inventory_adjustment", user["id"],
                            line["delta"], f"Ведомость №{inventory_id}")
            run(db, """
                INSERT INTO inventory_adjustments (inventory_line_id, movement_id) VALUES (:line, :move)
            """, line=line["id"], move=move)
    run(db, """
        UPDATE inventories SET status_id = (SELECT id FROM inventory_statuses WHERE code = 'confirmed')
        WHERE id = :id
    """, id=inventory_id)
    run(db, """
        INSERT INTO inventory_confirmations (inventory_id, confirmed_by) VALUES (:id, :user)
    """, id=inventory_id, user=user["id"])
    return inventory(db, inventory_id)

