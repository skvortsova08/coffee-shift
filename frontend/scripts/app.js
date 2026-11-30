const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const page = document.body.dataset.page;
const pages = { administrator: 'management', barista: 'orders', storekeeper: 'stock' };
const units = { g: 'г', ml: 'мл', pcs: 'шт.' };
const kinds = { beans: 'Зёрна', milk: 'Молоко', topping: 'Топпинг', food: 'Еда', other: 'Другое' };
const state = { menu: { products: [], categories: [], options: [] }, stock: [], orderFilter: 'active', report: 'overview' };

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function notice(message, root) {
  let box = $(':scope > .api-error', root);
  if (!box) {
    box = el('p', '', 'notice api-error');
    box.setAttribute('role', 'alert');
    root.prepend(box);
  }
  box.textContent = message || '';
  box.hidden = !message;
}

async function api(path, method = 'GET', data) {
  let response;
  try {
    response = await fetch('/api' + path, {
      method,
      headers: data === undefined ? {} : { 'Content-Type': 'application/json' },
      body: data === undefined ? undefined : JSON.stringify(data)
    });
  } catch {
    throw new Error('Сервер недоступен. Проверьте, запущено ли приложение.');
  }
  const result = await response.json();
  if (response.status === 401 && page !== 'login') location.href = '/';
  if (!response.ok) throw new Error(result.detail || 'Не удалось выполнить операцию');
  return result;
}

async function act(operation, root = $('#main') || $('.login-card')) {
  notice('', root);
  try {
    await operation();
  } catch (error) {
    notice(error.message, root);
  }
}

function button(label, action) {
  const node = el('button', label);
  node.type = 'button';
  node.onclick = async () => {
    node.disabled = true;
    await act(action, node.closest('dialog') || $('#main'));
    node.disabled = false;
  };
  return node;
}

function submit(form, action) {
  form.onsubmit = async (event) => {
    event.preventDefault();
    const control = event.submitter;
    if (control) control.disabled = true;
    await act(() => action(Object.fromEntries(new FormData(form))), form.closest('dialog') || form);
    if (control) control.disabled = false;
  };
}

function selectOptions(select, items, empty) {
  const previous = select.value;
  select.replaceChildren();
  if (empty != null) select.add(new Option(empty, ''));
  for (const item of items) select.add(new Option(item.name, item.id));
  if ([...select.options].some((option) => option.value === previous)) select.value = previous;
}

function table(id, data) {
  const body = document.getElementById(id);
  body.replaceChildren();
  for (const values of data) {
    const row = body.insertRow();
    for (const value of values) {
      const cell = row.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value ?? '—';
    }
  }
  if (!data.length) {
    const cell = body.insertRow().insertCell();
    cell.colSpan = $$('th', body.closest('table').tHead).length;
    cell.textContent = 'Нет данных';
  }
}

function money(value) {
  return new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB' }).format(value);
}

function amount(value, unit) {
  return value == null ? '—' : Number(value).toLocaleString('ru-RU') + ' ' + units[unit];
}

function time(value) {
  return new Date(value).toLocaleString('ru-RU', { dateStyle: 'short', timeStyle: 'short' });
}

function localDate(date = new Date()) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function query(params) {
  return '?' + new URLSearchParams(Object.entries(params).filter(([, value]) => value));
}

function dialog(id, values = {}) {
  const node = document.getElementById(id);
  const form = $('form', node);
  form?.reset();
  notice('', node);
  for (const [name, value] of Object.entries(values)) {
    if (form.elements[name]) form.elements[name].value = value ?? '';
  }
  node.showModal();
  return form;
}

function saveForm(id, action) {
  const node = document.getElementById(id);
  submit($('form', node), async (data) => {
    await action(data);
    node.close();
    await act(refresh);
  });
}

function toggleTabs(attribute, selected) {
  for (const node of $$('[' + attribute + ']')) {
    node.setAttribute('aria-pressed', node.getAttribute(attribute) === selected);
  }
}

function showSection() {
  const links = $$('[data-section]');
  const active = links.find((link) => link.hash === location.hash) || links[0];
  for (const link of links) {
    document.getElementById(link.dataset.section).hidden = link !== active;
    if (link === active) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
}

function filterValues(root) {
  return Object.fromEntries($$('[data-filter]', root).map((field) => [field.name, field.value]));
}

function describe(item) {
  const extras = [item.milk_name, ...item.toppings.map((t) => t.name + ' ' + amount(t.quantity_per_drink, 'ml')), item.notes];
  return item.name + ' × ' + item.quantity + (extras.some(Boolean) ? ' (' + extras.filter(Boolean).join(', ') + ')' : '');
}

async function renderOrders() {
  const filter = state.orderFilter;
  const status = { new: 'new', work: 'in_progress', done: 'completed', cancel: 'cancelled' }[filter];
  let orders = await api('/orders' + query({ status, search: $('[name=query]').value,
    start: ['done', 'cancel'].includes(filter) ? localDate() : '' }));
  if (filter === 'active') orders = orders.filter((o) => ['new', 'in_progress'].includes(o.status));
  const list = $('#orders');
  list.replaceChildren();
  if (!orders.length) list.append(el('p', 'Заказов нет', 'pad'));
  for (const order of orders) {
    const card = el('article', null, 'panel pad');
    card.append(el('h2', 'Заказ №' + order.id + ' · ' + money(order.total)),
      el('p', order.status_name + ' · ' + time(order.created_at) + ' · ' + order.full_name));
    const items = el('ul');
    for (const item of order.items) items.append(el('li', describe(item) + ' — ' + money(item.unit_price) + ' за ед.'));
    card.append(items);
    if (order.prepared) card.append(el('p', 'Приготовление зафиксировано'));
    const actions = el('div', null, 'actions order-actions');
    function change(label, operation) {
      actions.append(button(label, async () => {
        if (['cancel', 'prepare', 'complete'].includes(operation) && !confirm(label + ' заказ №' + order.id + '?')) return;
        await api('/orders/' + order.id + '/' + operation, 'POST');
        await renderOrders();
      }));
    }
    if (order.status === 'new') {
      actions.append(button('Редактировать', () => openOrder(order)));
      change('Подтвердить', 'confirm');
    }
    if (order.status === 'in_progress') {
      if (!order.prepared) change('Отметить приготовление', 'prepare');
      change('Завершить', 'complete');
    }
    if (['new', 'in_progress'].includes(order.status)) change('Отменить', 'cancel');
    card.append(actions);
    list.append(card);
  }
}

function numberInput(value, min, step, max) {
  const input = el('input');
  input.type = 'number';
  input.min = min;
  input.step = step;
  if (max != null) input.max = max;
  input.value = value ?? '';
  return input;
}

function field(label, input) {
  const wrapper = el('label', label);
  wrapper.append(input);
  return wrapper;
}

function openOrder(order) {
  const form = dialog('order-form', { id: order?.id });
  $('#save-order').textContent = order ? 'Сохранить заказ' : 'Создать заказ';
  $$('#order-items .order-line').forEach((line) => line.remove());
  for (const item of order?.items || []) {
    const product = state.menu.products.find((p) => p.id === item.menu_item_id);
    addOrderLine({ id: item.menu_item_id, name: item.name, price: item.unit_price,
      uses_milk: Boolean(item.milk_ingredient_id) || product?.uses_milk,
      allows_toppings: product?.allows_toppings }, item);
  }
  recalculateOrder();
  form.oninput = recalculateOrder;
}

function recalculateOrder() {
  const lines = $$('#order-items .order-line');
  const cents = lines.reduce((total, line) => total + Math.round(Number(line.dataset.price) * 100) * Number($('.quantity', line).value), 0);
  $('#order-total').textContent = 'Итого ' + money(cents / 100);
  $('#save-order').disabled = !lines.length;
}

function addOrderLine(product, item = {}) {
  const line = el('div', null, 'order-line panel');
  line.dataset.product = product.id;
  line.dataset.price = product.price;
  const quantity = numberInput(item.quantity ?? 1, 1, 1, 999);
  quantity.className = 'quantity';
  quantity.required = true;
  const notes = el('input');
  notes.className = 'notes';
  notes.maxLength = 300;
  notes.value = item.notes || '';
  const heading = el('div', null, 'order-line-heading');
  heading.append(el('strong', product.name + ' · ' + money(product.price)),
    button('Убрать', () => { line.remove(); recalculateOrder(); }));
  line.append(heading, field('Количество', quantity), field('Пожелания', notes));
  if (product.uses_milk) {
    const milk = el('select', null, 'milk');
    selectOptions(milk, state.menu.options.filter((i) => i.kind === 'milk'), 'По техкарте');
    milk.value = item.milk_ingredient_id || '';
    const milkField = field('Молоко', milk);
    milkField.className = 'order-line-extra';
    line.append(milkField);
  }
  const availableToppings = product.allows_toppings ? state.menu.options.filter((i) => i.kind === 'topping') : [];
  if (availableToppings.length) {
    const extras = el('fieldset', null, 'order-line-extra drink-choices');
    const choices = el('div', null, 'choices');
    for (const topping of availableToppings) {
      const saved = item.toppings?.find((t) => t.topping_ingredient_id === topping.id);
      const input = el('input');
      input.type = 'checkbox';
      input.value = topping.id;
      input.checked = Boolean(saved);
      input.dataset.toppingAmount = saved?.quantity_per_drink ?? '15';
      const label = el('label');
      label.append(input, el('span', topping.name + ' · ' + amount(input.dataset.toppingAmount, 'ml')));
      choices.append(label);
    }
    extras.append(el('legend', 'Топпинги'), choices);
    line.append(extras);
  }
  $('#order-items').append(line);
}

function openCatalog() {
  dialog('order-catalog');
  const tabs = $('#catalog-categories');
  tabs.replaceChildren();
  function products(category) {
    const list = $('#catalog-items');
    list.replaceChildren();
    const available = state.menu.products.filter((item) => !category || item.category_id === category);
    if (!available.length) list.append(el('p', 'Нет доступных позиций'));
    for (const item of available) {
      list.append(button(item.name + ' · ' + money(item.price), () => {
        addOrderLine(item);
        recalculateOrder();
        $('#order-catalog').close();
      }));
    }
  }
  tabs.append(button('Все', () => products(null)));
  for (const category of state.menu.categories) tabs.append(button(category.name, () => products(category.id)));
  products(null);
}

function balancesTable() {
  table('balances', state.stock.map((row) => [
    page === 'stock' ? button(row.name, () => {
      const form = dialog('ingredient-form', { id: row.id, name: row.name, type: row.kind, unit: row.unit,
        min: row.min_qty, target: row.target_qty, active: row.is_active ? 'yes' : 'no' });
      form.elements.type.disabled = true;
      form.elements.unit.disabled = true;
      form.dataset.kind = row.kind;
      form.dataset.unit = row.unit;
    }) : row.name,
    kinds[row.kind], amount(row.balance, row.unit), amount(row.min_qty, row.unit),
    !row.is_active ? 'Неактивен' : Number(row.balance) <= Number(row.min_qty)
      ? el('strong', 'Низкий остаток', 'tag emphasis') : 'В норме'
  ]));
  table('purchase', state.stock.filter((row) => row.is_active && Number(row.balance) < Number(row.min_qty))
    .map((row) => [row.name, amount(row.min_qty - row.balance, row.unit),
      amount(row.target_qty == null ? null : row.target_qty - row.balance, row.unit)]));
}

function movementTable(data) {
  table('movements', data.map((m) => [time(m.occurred_at), m.kind_name, m.name,
    amount(m.quantity_delta, m.unit), [m.reason, m.supplier, m.source_doc].filter(Boolean).join(' · ') || '—', m.full_name]));
}

async function renderStock() {
  state.stock = await api('/stock');
  balancesTable();
  const active = state.stock.filter((i) => i.is_active);
  for (const select of $$('[data-options=ingredients]')) {
    selectOptions(select, select.closest('dialog')?.id === 'receipt' ? active : state.stock,
      select.hasAttribute('data-filter') ? 'Все ингредиенты' : 'Выберите ингредиент');
  }
  const filters = filterValues($('#movement'));
  const kind = { receipt: 'receipt', manual: 'manual_writeoff', recipe: 'order_writeoff', count: 'inventory_adjustment' }[filters.kind];
  movementTable(await api('/stock/movements' + query({ start: filters.from, end: filters.to, kind, ingredient: filters.ingredient })));
  const inventories = await api('/inventories');
  selectOptions($('#inventory-picker'), inventories.map((i) => ({ id: i.id, name: '№' + i.id + ' · ' + i.status_name })), 'Выберите ведомость');
  if (!state.inventory && inventories.length) state.inventory = inventories[0].id;
  if (state.inventory) {
    $('#inventory-picker').value = state.inventory;
    renderInventory(await api('/inventories/' + state.inventory));
  } else {
    renderInventory(null);
  }
}

function renderInventory(inventory) {
  const editing = inventory && inventory.status !== 'confirmed';
  $$('.count-number').forEach((node) => { node.textContent = inventory ? '№' + inventory.id : ''; });
  $('#count-status').textContent = inventory?.status_name || 'Создайте ведомость, чтобы начать пересчёт';
  $('#inventory-summary').textContent = inventory?.status_name || 'Нет ведомостей';
  $('#approve-count').disabled = inventory?.status !== 'pending';
  $$('button[type=submit]', $('#inventory-form')).forEach((node) => { node.disabled = !editing; });
  table('count-rows', (inventory?.lines || []).map((line) => {
    const input = numberInput(line.actual_qty, 0, 0.001);
    input.dataset.line = line.id;
    input.disabled = !editing;
    input.setAttribute('aria-label', 'Фактический остаток: ' + line.name);
    input.oninput = () => { $('#approve-count').disabled = true; };
    return [line.name, amount(line.expected_qty, line.unit), input, amount(line.delta, line.unit)];
  }));
}

function setupStock() {
  $('#inventory-picker').onchange = (event) => act(async () => {
    state.inventory = Number(event.target.value) || null;
    renderInventory(state.inventory ? await api('/inventories/' + state.inventory) : null);
  });
  $('#new-count').onclick = (event) => act(async () => {
    event.target.disabled = true;
    try {
      const inventory = await api('/inventories', 'POST');
      state.inventory = inventory.id;
      await renderStock();
    } finally {
      event.target.disabled = false;
    }
  });
  $('#inventory-form').onsubmit = (event) => {
    event.preventDefault();
    return act(async () => {
      const submitter = event.submitter;
      const review = submitter?.value !== 'draft';
      if (submitter) submitter.disabled = true;
      try {
        const lines = $$('[data-line]').map((input) => ({ id: Number(input.dataset.line), actual_qty: input.value || null }));
        const inventory = await api('/inventories/' + state.inventory, 'PUT', { lines, review });
        renderInventory(inventory);
        await renderStock();
      } finally {
        if (submitter) submitter.disabled = false;
      }
    });
  };
  saveForm('receipt', (d) => api('/stock/receipt', 'POST',
    { ingredient_id: Number(d.ingredient), amount: d.amount, date: d.date, supplier: d.supplier, document: d.document }));
  saveForm('manual', (d) => api('/stock/writeoff', 'POST',
    { ingredient_id: Number(d.ingredient), amount: d.amount, reason: d.reason }));
  saveForm('confirm-count', () => api('/inventories/' + state.inventory + '/confirm', 'POST'));
  saveForm('ingredient-form', (d) => {
    const form = $('#ingredient-form form');
    return api('/ingredients' + (d.id ? '/' + d.id : ''), d.id ? 'PUT' : 'POST',
      { name: d.name, kind: d.type || form.dataset.kind, unit: d.unit || form.dataset.unit,
        min_qty: d.min, target_qty: d.target || null, is_active: d.active === 'yes' });
  });
}

function reportPeriod() {
  const fields = filterValues($('#reports'));
  const custom = fields.period === 'custom';
  $$('[data-custom-period]').forEach((node) => { node.hidden = !custom; });
  const now = new Date();
  const week = new Date(now);
  week.setDate(now.getDate() - 6);
  return {
    start: custom ? fields['report-from'] : { today: localDate(now), week: localDate(week) }[fields.period],
    end: custom ? fields['report-to'] : { today: localDate(now), week: localDate(now) }[fields.period]
  };
}

async function renderReports() {
  const params = query(reportPeriod());
  const [sales, stock, movement] = await Promise.all([
    api('/reports/sales' + params), api('/stock'), api('/stock/movements' + params)
  ]);
  state.stock = stock;
  $('#metrics').replaceChildren(el('div', 'Завершено заказов: ' + sales.count, 'metric'),
    el('div', 'Выручка: ' + money(sales.revenue), 'metric'));
  table('sales', sales.orders.map((order) => ['№' + order.id, time(order.changed_at), money(order.total), order.status_name]));
  table('popular', sales.popular.map((p) => [p.name, p.quantity, money(p.revenue)]));
  balancesTable();
  movementTable(movement);
}

function reportTabs() {
  toggleTabs('data-report', state.report);
  $('#metrics').hidden = !['overview', 'sales'].includes(state.report);
  for (const panel of $$('[data-report-panel]')) {
    panel.hidden = state.report !== 'overview' && panel.dataset.reportPanel !== state.report;
  }
}

async function renderMenu() {
  [state.menu, state.stock] = await Promise.all([api('/menu'), api('/stock')]);
  selectOptions($('[data-options=categories]'), state.menu.categories, 'Выберите категорию');
  selectOptions($('[data-options=products]'), state.menu.products, 'Выберите позицию');
  table('categories', state.menu.categories.map((category) => [
    button(category.name, () => dialog('category-form', { id: category.id, name: category.name }))
  ]));
  table('products', state.menu.products.map((p) => [
    button(p.name, () => dialog('product-form', { id: p.id, name: p.name, category: p.category_id,
      price: p.price, active: p.is_active ? (p.is_available ? 'yes' : 'unavailable') : 'no' })),
    p.category, money(p.price), p.is_active ? (p.is_available ? 'Доступна' : 'Недоступна') : 'Неактивна',
    button(p.version_no ? 'Версия ' + p.version_no : 'Создать', () => openRecipe(p.id))
  ]));
}

function recipeRow(component = {}) {
  const row = el('div', null, 'fields');
  const select = el('select', null, 'recipe-ingredient');
  select.required = true;
  select.setAttribute('aria-label', 'Ингредиент');
  const ingredients = state.stock.filter((i) => i.is_active || i.id === component.ingredient_id)
    .map((i) => ({ id: i.id, name: i.name + ' (' + units[i.unit] + ')' }));
  selectOptions(select, ingredients, 'Выберите ингредиент');
  select.value = component.ingredient_id || '';
  const input = numberInput(component.quantity, 0.001, 0.001);
  input.className = 'recipe-quantity';
  input.required = true;
  row.append(field('Ингредиент', select), field('Количество на порцию', input),
    button('Убрать', () => { row.remove(); recipePreview(); }));
  $('#recipe-items').append(row);
}

function recipePreview() {
  const servings = Number($('#recipe-form [name=yield]').value);
  const components = $$('#recipe-items .fields').map((row) => {
    const id = Number($('.recipe-ingredient', row).value);
    const qty = Number($('.recipe-quantity', row).value);
    const i = state.stock.find((item) => item.id === id);
    return i && qty && servings ? i.name + ' — ' + amount(qty * servings, i.unit) : '';
  }).filter(Boolean);
  $('#recipe-preview').textContent = components.length ? 'Расход: ' + components.join(', ') : '';
}

async function loadRecipe(productId) {
  const form = $('#recipe-form form');
  const save = $('button[type=submit]', form);
  save.disabled = true;
  const versions = productId ? await api('/products/' + productId + '/recipes') : [];
  if (form.elements.product.value !== String(productId || '')) return;
  $('#recipe-items').replaceChildren();
  const history = $('#recipe-history');
  history.replaceChildren();
  if (!versions.length) recipeRow();
  for (const part of versions[0]?.components || []) recipeRow(part);
  for (const v of versions) {
    const details = el('details');
    details.append(el('summary', 'Версия ' + v.version_no + ' · ' + time(v.published_at)),
      el('p', v.components.map((p) => p.name + ' — ' + amount(p.quantity, p.unit)).join(', ')));
    history.append(details);
  }
  recipePreview();
  save.disabled = !productId;
}

async function openRecipe(productId) {
  dialog('recipe-form', { product: productId });
  await loadRecipe(productId);
}

async function renderEmployees() {
  const filter = $('[name=employee-status]').value;
  const data = (await api('/employees')).filter((employee) => !filter || employee.is_active === (filter === 'active'));
  table('employees-list', data.map((e) => [e.name, e.login, e.role_name, e.is_active ? 'Активна' : 'Деактивирована',
    button('Изменить', () => {
      const form = dialog('employee-form', { id: e.id, name: e.name, login: e.login, role: e.role,
        active: e.is_active ? 'yes' : 'no' });
      form.elements.password.required = false;
    })
  ]));
}

async function renderJournal() {
  const filters = filterValues($('#order-journal'));
  const status = { new: 'new', work: 'in_progress', done: 'completed', cancel: 'cancelled' }[filters.status];
  const data = await api('/orders' + query({ search: filters.query, status, start: filters.from, end: filters.to }));
  table('journal', data.map((o) => ['№' + o.id, time(o.created_at), o.items.map(describe).join('; '),
    money(o.total), o.status_name, o.full_name]));
}

function setupManagement() {
  saveForm('category-form', (d) => api('/categories' + (d.id ? '/' + d.id : ''), d.id ? 'PUT' : 'POST', { name: d.name }));
  saveForm('product-form', (d) => api('/products' + (d.id ? '/' + d.id : ''), d.id ? 'PUT' : 'POST',
    { name: d.name, category_id: Number(d.category), price: d.price, is_available: d.active === 'yes', is_active: d.active !== 'no' }));
  saveForm('employee-form', (d) => api('/employees' + (d.id ? '/' + d.id : ''), d.id ? 'PUT' : 'POST',
    { name: d.name, login: d.login, role: d.role, is_active: d.active === 'yes', password: d.password || null }));
  saveForm('recipe-form', (d) => api('/products/' + d.product + '/recipes', 'POST', {
    components: $$('#recipe-items .fields').map((row) => ({
      ingredient_id: Number($('.recipe-ingredient', row).value), quantity: $('.recipe-quantity', row).value
    }))
  }));
  $('#recipe-form form').oninput = recipePreview;
  $('#recipe-form [name=product]').onchange = (event) => act(() => loadRecipe(event.target.value), $('#recipe-form'));
  $('#recipe-add').onclick = () => recipeRow();
  for (const tab of $$('[data-report]')) {
    tab.onclick = () => { state.report = tab.dataset.report; reportTabs(); };
  }
  reportTabs();
}

function exportTable(bodyId) {
  const selected = document.getElementById(bodyId).closest('table');
  const csv = [...selected.rows].filter((row) => row.cells[0].colSpan === 1).map((row) =>
    [...row.cells].map((cell) => {
      let text = cell.textContent;
      if (/^[\s]*[=+@-]/.test(text)) text = "'" + text;
      return '"' + text.replaceAll('"', '""') + '"';
    }).join(';')).join('\r\n');
  const url = URL.createObjectURL(new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' }));
  const link = el('a');
  link.href = url;
  link.download = bodyId + '.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function refresh() {
  if (page === 'orders') return renderOrders();
  if (page === 'stock') return renderStock();
  const visible = $('.screen:not([hidden])');
  const render = { reports: renderReports, menu: renderMenu, employees: renderEmployees, 'order-journal': renderJournal };
  return render[visible.id]();
}

document.addEventListener('click', (event) => {
  const control = event.target.closest('button[data-open], button[data-close]');
  if (!control || control.disabled) return;
  if (control.hasAttribute('data-close')) {
    control.closest('dialog').close();
    return;
  }
  const id = control.dataset.open;
  act(async () => {
    if (id === 'order-form') openOrder();
    else if (id === 'order-catalog') openCatalog();
    else if (id === 'recipe-form') await openRecipe();
    else if (id === 'receipt') dialog(id, { date: localDate() });
    else if (id === 'manual') dialog(id, { employee: state.user.full_name });
    else {
      const form = dialog(id);
      if (id === 'ingredient-form') {
        form.elements.type.disabled = false;
        form.elements.unit.disabled = false;
      }
      if (id === 'employee-form') form.elements.password.required = true;
    }
  }, control.closest('dialog') || $('#main'));
});

async function start() {
  if (page === 'login') {
    submit($('#login-form'), async (data) => {
      const user = await api('/login', 'POST', data);
      location.href = '/pages/' + pages[user.role] + '.html';
    });
    $('#login-form button').disabled = false;
    return;
  }
  state.user = await api('/me');
  if (page !== pages[state.user.role]) {
    location.replace('/pages/' + pages[state.user.role] + '.html');
    return;
  }
  $('.exit').onclick = (event) => {
    event.preventDefault();
    return act(async () => { await api('/logout', 'POST'); location.href = '/'; });
  };
  showSection();
  window.addEventListener('hashchange', () => { showSection(); act(refresh); });
  for (const control of $$('[data-filter], button[data-report], button[data-order-filter], dialog button[type=submit]')) {
    control.disabled = false;
  }
  let searchTimer;
  for (const filter of $$('[data-filter]')) {
    filter.oninput = () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => act(refresh), filter.type === 'search' ? 200 : 0);
    };
  }
  for (const id of ['balances', 'movements', 'sales', 'popular', 'purchase']) {
    const body = document.getElementById(id);
    if (body) body.closest('.panel').querySelector('h2').after(button('Скачать CSV', () => exportTable(id)));
  }
  if (page === 'orders') {
    state.menu = await api('/menu');
    toggleTabs('data-order-filter', state.orderFilter);
    for (const tab of $$('[data-order-filter]')) tab.onclick = () => {
      state.orderFilter = tab.dataset.orderFilter;
      toggleTabs('data-order-filter', state.orderFilter);
      act(renderOrders);
    };
    saveForm('order-form', (d) => api('/orders' + (d.id ? '/' + d.id : ''), d.id ? 'PUT' : 'POST', {
      items: $$('#order-items .order-line').map((line) => ({
        menu_item_id: Number(line.dataset.product), quantity: Number($('.quantity', line).value),
        notes: $('.notes', line).value, milk_ingredient_id: Number($('.milk', line)?.value) || null,
        toppings: $$('[data-topping-amount]:checked', line)
          .map((input) => ({ ingredient_id: Number(input.value), amount: input.dataset.toppingAmount }))
      }))
    }));
  }
  if (page === 'stock') {
    $('#new-count').disabled = false;
    setupStock();
  }
  if (page === 'management') setupManagement();
  await refresh();
}

act(start);
