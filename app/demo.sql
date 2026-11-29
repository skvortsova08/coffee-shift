BEGIN;
SET LOCAL search_path = coffee, pg_catalog;

-- Учебные аккаунты, общий пароль coffee123.
INSERT INTO users (role_id, login, full_name, password_hash)
SELECT r.id, d.login, d.full_name, d.password_hash FROM roles r
JOIN (VALUES
    ('administrator', 'admin', 'Анна Иванова', '6ba17baba33bb29aabaedefc0bfde465$d5a00f5987087e18812ff7dbb033c8355dfead23947589070a7731701cf41233'),
    ('barista', 'barista', 'Мария Петрова', '8f20e64595f5ca6229db714bdb68c510$10ca9b1f064e8eef1f20a6cf984c37f5f467001b7aabfe3dcd3840274f4c2f39'),
    ('storekeeper', 'stock', 'Ольга Смирнова', 'b12bd7fb0bb28e2201747ec53ce279ba$eca7637bcb19e159311c49f26c835acf2fdd5fcbc50391c0f2bfc87588dd4604')
) AS d(role, login, full_name, password_hash) ON d.role = r.code;

INSERT INTO suppliers (name) VALUES ('Учебный поставщик');
INSERT INTO ingredients (unit_id, name, kind, min_qty, target_qty)
SELECT u.id, d.name, d.kind, d.min_qty, d.target_qty
FROM measurement_units u JOIN (VALUES
    ('g', 'Кофейные зёрна', 'beans', 300, 2500),
    ('ml', 'Вода', 'other', 1000, 10000),
    ('pcs', 'Круассан заготовка', 'food', 5, 30)
) AS d(unit, name, kind, min_qty, target_qty) ON d.unit = u.code;

UPDATE ingredients SET min_qty = 500, target_qty = 3000 WHERE kind = 'milk';
UPDATE ingredients SET min_qty = 100, target_qty = 500 WHERE kind = 'topping';

INSERT INTO stock_movements (ingredient_id, kind_id, performed_by, quantity_delta, reason)
SELECT i.id, k.id, u.id,
       CASE WHEN i.name = 'Миндальное молоко' THEN 300
            WHEN i.kind = 'topping' THEN 400
            WHEN i.kind = 'food' THEN 20 ELSE 5000 END,
       'Начальный остаток'
FROM ingredients i CROSS JOIN movement_kinds k CROSS JOIN users u
WHERE k.code = 'receipt' AND u.login = 'stock';

INSERT INTO stock_receipt_details (movement_id, supplier_id, source_doc)
SELECT m.id, s.id, 'Накладная №1' FROM stock_movements m CROSS JOIN suppliers s
WHERE s.name = 'Учебный поставщик';

INSERT INTO menu_categories (name) VALUES ('Кофе'), ('Выпечка');
INSERT INTO menu_items (category_id, name, price)
SELECT c.id, d.name, d.price FROM menu_categories c
JOIN (VALUES ('Кофе', 'Эспрессо', 130), ('Кофе', 'Американо', 150),
             ('Кофе', 'Капучино', 210), ('Кофе', 'Латте', 230),
             ('Выпечка', 'Круассан', 170)) AS d(category, name, price)
ON d.category = c.name;

INSERT INTO recipe_versions (menu_item_id, version_no, published_at)
SELECT id, 1, CURRENT_TIMESTAMP FROM menu_items;

INSERT INTO recipe_components (recipe_version_id, ingredient_id, quantity)
SELECT v.id, i.id, d.quantity
FROM (VALUES
    ('Эспрессо', 'Кофейные зёрна', 18), ('Эспрессо', 'Вода', 40),
    ('Американо', 'Кофейные зёрна', 18), ('Американо', 'Вода', 180),
    ('Капучино', 'Кофейные зёрна', 18), ('Капучино', 'Вода', 40), ('Капучино', 'Обычное молоко', 150),
    ('Латте', 'Кофейные зёрна', 18), ('Латте', 'Вода', 40), ('Латте', 'Обычное молоко', 220),
    ('Круассан', 'Круассан заготовка', 1)
) AS d(product, ingredient, quantity)
JOIN menu_items p ON p.name = d.product
JOIN recipe_versions v ON v.menu_item_id = p.id
JOIN ingredients i ON i.name = d.ingredient;

DO $$
DECLARE
    sample_order bigint;
    sample_item bigint;
    consumption bigint;
    operator_id bigint;
    component record;
    movement_id bigint;
    product_id bigint;
BEGIN
    SELECT id INTO operator_id FROM users WHERE login = 'barista';
    SELECT id INTO product_id FROM menu_items WHERE name = 'Капучино';
    INSERT INTO orders (created_by) VALUES (operator_id) RETURNING id INTO sample_order;
    INSERT INTO order_items (order_id, menu_item_id, quantity, unit_price)
    SELECT sample_order, id, 2, price FROM menu_items WHERE id = product_id
    RETURNING id INTO sample_item;
    INSERT INTO order_item_recipe_versions (order_item_id, recipe_version_id)
    SELECT sample_item, id FROM recipe_versions WHERE menu_item_id = product_id;
    INSERT INTO order_status_history (order_id, status_id, changed_by)
    SELECT sample_order, id, operator_id FROM order_statuses
    WHERE code IN ('new', 'in_progress', 'completed') ORDER BY id;
    INSERT INTO order_consumptions (order_id, recorded_by)
    VALUES (sample_order, operator_id) RETURNING id INTO consumption;
    FOR component IN
        SELECT rc.ingredient_id, rc.quantity FROM recipe_components rc
        JOIN recipe_versions v ON v.id = rc.recipe_version_id WHERE v.menu_item_id = product_id
    LOOP
        INSERT INTO stock_movements (ingredient_id, kind_id, performed_by, quantity_delta, reason)
        SELECT component.ingredient_id, id, operator_id, -2 * component.quantity, 'Заказ №' || sample_order
        FROM movement_kinds WHERE code = 'order_writeoff' RETURNING id INTO movement_id;
        INSERT INTO order_consumption_movements (consumption_id, movement_id) VALUES (consumption, movement_id);
    END LOOP;
    INSERT INTO orders (created_by) VALUES (operator_id) RETURNING id INTO sample_order;
    INSERT INTO order_items (order_id, menu_item_id, quantity, unit_price)
    SELECT sample_order, id, 1, price FROM menu_items WHERE name = 'Американо'
    RETURNING id INTO sample_item;
    INSERT INTO order_item_recipe_versions (order_item_id, recipe_version_id)
    SELECT sample_item, v.id FROM recipe_versions v JOIN menu_items p ON p.id = v.menu_item_id
    WHERE p.name = 'Американо';
    INSERT INTO order_status_history (order_id, status_id, changed_by)
    SELECT sample_order, id, operator_id FROM order_statuses WHERE code = 'new';
END $$;

COMMIT;

