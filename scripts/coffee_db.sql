BEGIN;
CREATE SCHEMA coffee;
SET LOCAL search_path = coffee, pg_catalog;

CREATE TABLE roles (
    id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL
);

CREATE TABLE order_statuses (
    id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL
);

CREATE TABLE inventory_statuses (
    id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL
);

CREATE TABLE movement_kinds (
    id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL
);

CREATE TABLE measurement_units (
    id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL
);

INSERT INTO roles (code, name) VALUES
    ('administrator', 'Администратор'),
    ('barista', 'Бариста'),
    ('storekeeper', 'Кладовщик');

INSERT INTO order_statuses (code, name) VALUES
    ('new', 'Новый'),
    ('in_progress', 'В работе'),
    ('completed', 'Завершён'),
    ('cancelled', 'Отменён');

INSERT INTO inventory_statuses (code, name) VALUES
    ('draft', 'Черновик'),
    ('pending', 'На подтверждении'),
    ('confirmed', 'Подтверждена');

INSERT INTO movement_kinds (code, name) VALUES
    ('receipt', 'Поступление'),
    ('manual_writeoff', 'Ручное списание'),
    ('order_writeoff', 'Списание по заказу'),
    ('inventory_adjustment', 'Корректировка при инвентаризации');

INSERT INTO measurement_units (code, name) VALUES
    ('g', 'грамм'), ('ml', 'миллилитр'), ('pcs', 'штука');

CREATE TABLE users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    role_id smallint NOT NULL REFERENCES roles (id),
    login text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    full_name text NOT NULL,
    is_active boolean NOT NULL DEFAULT true
);

CREATE TABLE sessions (
    token_hash text PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users (id),
    expires_at timestamptz NOT NULL
);

CREATE TABLE suppliers (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL,
    is_active boolean NOT NULL DEFAULT true
);

CREATE TABLE ingredients (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    unit_id smallint NOT NULL REFERENCES measurement_units (id),
    name text NOT NULL,
    kind text NOT NULL DEFAULT 'other' CHECK (kind IN ('beans', 'milk', 'topping', 'food', 'other')),
    min_qty numeric(14,3) NOT NULL DEFAULT 0 CHECK (min_qty >= 0),
    target_qty numeric(14,3) CHECK (target_qty >= 0),
    is_active boolean NOT NULL DEFAULT true
);

CREATE TABLE milk_types (
    ingredient_id bigint PRIMARY KEY REFERENCES ingredients (id)
);

CREATE TABLE toppings (
    ingredient_id bigint PRIMARY KEY REFERENCES ingredients (id)
);

WITH new_milk_ingredients AS (
    INSERT INTO ingredients (unit_id, name, kind)
    SELECT measurement_units.id, milk.name, 'milk'
    FROM measurement_units
    CROSS JOIN (VALUES
        ('Обычное молоко'),
        ('Безлактозное молоко'),
        ('Банановое молоко'),
        ('Миндальное молоко')
    ) AS milk (name)
    WHERE measurement_units.code = 'ml'
    RETURNING id
)
INSERT INTO milk_types (ingredient_id)
SELECT id FROM new_milk_ingredients;

WITH new_topping_ingredients AS (
    INSERT INTO ingredients (unit_id, name, kind)
    SELECT measurement_units.id, topping.name, 'topping'
    FROM measurement_units
    CROSS JOIN (VALUES
        ('Ванильный сироп'),
        ('Карамельный сироп')
    ) AS topping (name)
    WHERE measurement_units.code = 'ml'
    RETURNING id
)
INSERT INTO toppings (ingredient_id)
SELECT id FROM new_topping_ingredients;

CREATE TABLE menu_categories (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE,
    is_active boolean NOT NULL DEFAULT true
);

CREATE TABLE menu_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    category_id bigint NOT NULL REFERENCES menu_categories (id),
    name text NOT NULL,
    price numeric(12,2) NOT NULL CHECK (price >= 0),
    is_available boolean NOT NULL DEFAULT true,
    is_active boolean NOT NULL DEFAULT true
);

CREATE TABLE recipe_versions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    menu_item_id bigint NOT NULL REFERENCES menu_items (id),
    version_no integer NOT NULL CHECK (version_no > 0),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    published_at timestamptz
);

CREATE TABLE recipe_components (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    recipe_version_id bigint NOT NULL REFERENCES recipe_versions (id),
    ingredient_id bigint NOT NULL REFERENCES ingredients (id),
    quantity numeric(14,3) NOT NULL CHECK (quantity > 0)
);

CREATE TABLE orders (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_by bigint NOT NULL REFERENCES users (id),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE order_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id bigint NOT NULL REFERENCES orders (id),
    menu_item_id bigint NOT NULL REFERENCES menu_items (id),
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price numeric(12,2) NOT NULL CHECK (unit_price >= 0),
    notes text,
    milk_ingredient_id bigint REFERENCES milk_types (ingredient_id)
);

CREATE TABLE order_item_toppings (
    order_item_id bigint NOT NULL REFERENCES order_items (id),
    topping_ingredient_id bigint NOT NULL REFERENCES toppings (ingredient_id),
    quantity_per_drink numeric(14,3) NOT NULL CHECK (quantity_per_drink > 0),
    PRIMARY KEY (order_item_id, topping_ingredient_id)
);

CREATE TABLE order_item_recipe_versions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_item_id bigint NOT NULL UNIQUE REFERENCES order_items (id),
    recipe_version_id bigint NOT NULL REFERENCES recipe_versions (id)
);

CREATE TABLE order_status_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id bigint NOT NULL REFERENCES orders (id),
    status_id smallint NOT NULL REFERENCES order_statuses (id),
    changed_by bigint NOT NULL REFERENCES users (id),
    changed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE inventories (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    status_id smallint NOT NULL REFERENCES inventory_statuses (id),
    created_by bigint NOT NULL REFERENCES users (id),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE inventory_lines (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    inventory_id bigint NOT NULL REFERENCES inventories (id),
    ingredient_id bigint NOT NULL REFERENCES ingredients (id),
    expected_qty numeric(14,3) NOT NULL CHECK (expected_qty >= 0),
    actual_qty numeric(14,3) CHECK (actual_qty >= 0)
);

CREATE TABLE inventory_confirmations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    inventory_id bigint NOT NULL UNIQUE REFERENCES inventories (id),
    confirmed_by bigint NOT NULL REFERENCES users (id),
    confirmed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE stock_movements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ingredient_id bigint NOT NULL REFERENCES ingredients (id),
    kind_id smallint NOT NULL REFERENCES movement_kinds (id),
    performed_by bigint NOT NULL REFERENCES users (id),
    quantity_delta numeric(14,3) NOT NULL CHECK (quantity_delta <> 0),
    occurred_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reason text
);

CREATE TABLE stock_receipt_details (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    movement_id bigint NOT NULL UNIQUE REFERENCES stock_movements (id),
    supplier_id bigint REFERENCES suppliers (id),
    source_doc text
);

CREATE TABLE order_consumptions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id bigint NOT NULL UNIQUE REFERENCES orders (id),
    recorded_by bigint NOT NULL REFERENCES users (id),
    recorded_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE order_consumption_movements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    consumption_id bigint NOT NULL REFERENCES order_consumptions (id),
    movement_id bigint NOT NULL UNIQUE REFERENCES stock_movements (id)
);

CREATE TABLE inventory_adjustments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    inventory_line_id bigint NOT NULL UNIQUE REFERENCES inventory_lines (id),
    movement_id bigint NOT NULL UNIQUE REFERENCES stock_movements (id)
);

COMMIT;

-- SELECT зачет FROM курсовая работа WHERE оценка == 5 :D
