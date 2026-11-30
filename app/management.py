from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from .auth import allow, password_hash
from .db import database, one, rows, run, value
from .orders import allows_toppings, list_orders

router = APIRouter()
admin = allow("administrator")
menu_view = allow("administrator", "barista")


class Named(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, name):
        return name.strip() if isinstance(name, str) else name


@router.get("/menu")
def menu(user=Depends(menu_view), db=Depends(database, scope="function")):
    categories = rows(db, "SELECT id, name FROM menu_categories WHERE is_active ORDER BY name")
    products = rows(db, """
        SELECT p.id, p.name, p.category_id, c.name AS category, p.price,
               p.is_available, p.is_active, v.version_no,
               EXISTS (
                   SELECT 1 FROM recipe_components rc JOIN milk_types m ON m.ingredient_id = rc.ingredient_id
                   WHERE rc.recipe_version_id = v.id
               ) AS uses_milk
        FROM menu_items p JOIN menu_categories c ON c.id = p.category_id
        LEFT JOIN recipe_versions v ON v.id = (
            SELECT id FROM recipe_versions WHERE menu_item_id = p.id AND published_at IS NOT NULL
            ORDER BY version_no DESC LIMIT 1
        )
        WHERE :admin OR (p.is_active AND p.is_available AND c.is_active AND v.id IS NOT NULL)
        ORDER BY p.name
    """, admin=user["role"] == "administrator")
    options = rows(db, """
        SELECT i.id, i.name, i.kind FROM ingredients i
        WHERE i.is_active AND (EXISTS (SELECT 1 FROM milk_types WHERE ingredient_id = i.id)
            OR EXISTS (SELECT 1 FROM toppings WHERE ingredient_id = i.id))
        ORDER BY i.name
    """)
    for product in products:
        product["allows_toppings"] = allows_toppings(product["category"])
    return {"categories": categories, "products": products, "options": options}


@router.post("/categories")
@router.put("/categories/{category_id}")
def category(data: Named, category_id: int | None = None, user=Depends(admin), db=Depends(database, scope="function")):
    if category_id is None:
        category_id = value(db, "INSERT INTO menu_categories (name) VALUES (:name) RETURNING id", name=data.name)
    else:
        one(db, "UPDATE menu_categories SET name = :name WHERE id = :id RETURNING id",
            id=category_id, name=data.name)
    return {"id": category_id}


class Product(Named):
    category_id: int
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    is_available: bool = True
    is_active: bool = True


@router.post("/products")
@router.put("/products/{product_id}")
def product(data: Product, product_id: int | None = None, user=Depends(admin), db=Depends(database, scope="function")):
    one(db, "SELECT id FROM menu_categories WHERE id = :id AND is_active", id=data.category_id)
    params = data.model_dump()
    if product_id is None:
        product_id = value(db, """
            INSERT INTO menu_items (name, category_id, price, is_available, is_active)
            VALUES (:name, :category_id, :price, :is_available, :is_active) RETURNING id
        """, **params)
    else:
        one(db, """
            UPDATE menu_items SET name = :name, category_id = :category_id, price = :price,
                is_available = :is_available, is_active = :is_active WHERE id = :id RETURNING id
        """, id=product_id, **params)
    return {"id": product_id}


class Component(BaseModel):
    ingredient_id: int
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)


class Recipe(BaseModel):
    components: list[Component] = Field(min_length=1, max_length=100)


@router.get("/products/{product_id}/recipes")
def recipes(product_id: int, user=Depends(admin), db=Depends(database, scope="function")):
    versions = rows(db, """
        SELECT id, version_no, published_at FROM recipe_versions
        WHERE menu_item_id = :id ORDER BY version_no DESC
    """, id=product_id)
    for version in versions:
        version["components"] = rows(db, """
            SELECT c.ingredient_id, i.name, u.code AS unit, c.quantity FROM recipe_components c
            JOIN ingredients i ON i.id = c.ingredient_id
            JOIN measurement_units u ON u.id = i.unit_id WHERE c.recipe_version_id = :id ORDER BY c.id
        """, id=version["id"])
    return versions


@router.post("/products/{product_id}/recipes")
def recipe(product_id: int, data: Recipe, user=Depends(admin), db=Depends(database, scope="function")):
    one(db, "SELECT id FROM menu_items WHERE id = :id FOR UPDATE", id=product_id)
    if len({c.ingredient_id for c in data.components}) != len(data.components):
        raise HTTPException(422, "Укажите каждый ингредиент один раз")
    version_id = value(db, """
        INSERT INTO recipe_versions (menu_item_id, version_no, published_at)
        SELECT :id, COALESCE(MAX(version_no), 0) + 1, CURRENT_TIMESTAMP
        FROM recipe_versions WHERE menu_item_id = :id RETURNING id
    """, id=product_id)
    for component in data.components:
        one(db, "SELECT id FROM ingredients WHERE id = :id AND is_active", id=component.ingredient_id)
        run(db, """
            INSERT INTO recipe_components (recipe_version_id, ingredient_id, quantity)
            VALUES (:version, :ingredient, :quantity)
        """, version=version_id, ingredient=component.ingredient_id, quantity=component.quantity)
    return {"id": version_id}


class Employee(Named):
    login: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    role: Literal["administrator", "storekeeper", "barista"]
    password: str | None = Field(default=None, min_length=8, max_length=128)
    is_active: bool = True


@router.get("/employees")
def employees(user=Depends(admin), db=Depends(database, scope="function")):
    return rows(db, """
        SELECT u.id, u.full_name AS name, u.login, u.is_active, r.code AS role, r.name AS role_name
        FROM users u JOIN roles r ON r.id = u.role_id ORDER BY u.full_name
    """)


@router.post("/employees")
@router.put("/employees/{employee_id}")
def employee(data: Employee, employee_id: int | None = None, user=Depends(admin), db=Depends(database, scope="function")):
    if employee_id == user["id"] and (not data.is_active or data.role != "administrator"):
        raise HTTPException(409, "Нельзя изменить собственную роль или деактивировать свой аккаунт")
    params = data.model_dump(exclude={"password"})
    params["login"] = data.login.lower()
    params["password"] = password_hash(data.password) if data.password else None
    if employee_id is None:
        if not data.password:
            raise HTTPException(422, "Укажите пароль нового сотрудника")
        employee_id = value(db, """
            INSERT INTO users (full_name, login, role_id, password_hash, is_active)
            VALUES (:name, :login, (SELECT id FROM roles WHERE code = :role), :password, :is_active)
            RETURNING id
        """, **params)
    else:
        one(db, """
            UPDATE users SET full_name = :name, login = :login, is_active = :is_active,
                role_id = (SELECT id FROM roles WHERE code = :role),
                password_hash = COALESCE(:password, password_hash) WHERE id = :id RETURNING id
        """, id=employee_id, **params)
        if data.password or not data.is_active:
            run(db, "DELETE FROM sessions WHERE user_id = :id", id=employee_id)
    return {"id": employee_id}


@router.get("/reports/sales")
def sales(start: date | None = None, end: date | None = None,
          user=Depends(admin), db=Depends(database, scope="function")):
    # Продажа относится к дате завершения, даже если заказ приняли накануне.
    orders = list_orders(db, start, end, status="completed", completed_period=True)
    popular = rows(db, """
        SELECT p.name, SUM(oi.quantity) AS quantity, SUM(oi.quantity * oi.unit_price) AS revenue
        FROM order_items oi JOIN menu_items p ON p.id = oi.menu_item_id
        WHERE oi.order_id = ANY(:ids)
        GROUP BY p.id, p.name ORDER BY quantity DESC, p.name
    """, ids=[order["id"] for order in orders])
    return {"orders": orders, "popular": popular, "count": len(orders),
            "revenue": sum((o["total"] for o in orders), Decimal("0.00"))}

