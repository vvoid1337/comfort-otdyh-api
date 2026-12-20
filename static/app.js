/* клиент админки КомфортОтдых (REST API /api/v1) */

const API_BASE = "/api/v1";

const state = {
  tab: "overview",
  tourView: "cards",
  countriesCache: [],
  clientsCache: [],
  toursCache: [],
};

// утилиты

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function pluralize(count, one, few, many) {
  const n = Math.abs(Number(count) || 0) % 100;
  const n1 = n % 10;
  if (n > 10 && n < 20) return many;
  if (n1 > 1 && n1 < 5) return few;
  if (n1 === 1) return one;
  return many;
}

function formatMoney(amount) {
  const num = Number(amount || 0);
  return new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency: "RUB",
    maximumFractionDigits: 0,
  }).format(num);
}

function formatDate(iso) {
  if (!iso) return "—";
  const parts = String(iso).slice(0, 10).split("-");
  if (parts.length !== 3) return esc(iso);
  return `${parts[2]}.${parts[1]}.${parts[0]}`;
}

function initials(name) {
  const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function debounce(fn, delay = 250) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

function tourStatusBadge(status) {
  const map = {
    active:   { cls: "status-green",   label: "Активен" },
    sold_out: { cls: "status-red",     label: "Распродан" },
    archived: { cls: "status-neutral", label: "В архиве" },
  };
  const info = map[status] || { cls: "status-neutral", label: status };
  return `<span class="status-badge ${info.cls}">${esc(info.label)}</span>`;
}

function bookingStatusBadge(status) {
  const map = {
    confirmed: { cls: "status-green", label: "Подтверждено" },
    pending:   { cls: "status-amber", label: "Ожидает" },
    cancelled: { cls: "status-red",   label: "Отменено" },
  };
  const info = map[status] || { cls: "status-neutral", label: status };
  return `<span class="status-badge ${info.cls}">${esc(info.label)}</span>`;
}

function visaText(required) {
  return required
    ? `<span class="visa-text required">Нужна виза</span>`
    : `<span class="visa-text">Без визы</span>`;
}

function setSidebarOpen(open) {
  document.getElementById("sidebar").classList.toggle("open", open);
  document.getElementById("sidebar-backdrop").classList.toggle("hidden", !open);
}

// тосты и модалки

function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.innerHTML = `
    <div>${esc(message)}</div>
    <button type="button" class="toast-close" aria-label="Закрыть">&times;</button>
  `;
  const remove = () => el.remove();
  el.querySelector("button").addEventListener("click", remove);
  container.appendChild(el);
  setTimeout(remove, type === "error" ? 6000 : 3800);
}

function openModal(title, html, { wide = false, confirm = false } = {}) {
  const backdrop = document.getElementById("modal-backdrop");
  const dialog = document.getElementById("modal-dialog");
  const body = document.getElementById("modal-body");
  document.getElementById("modal-title").textContent = title;
  body.innerHTML = html;
  dialog.classList.toggle("modal-wide", wide);
  dialog.classList.toggle("modal-confirm", confirm);
  body.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", closeModal);
  });
  backdrop.classList.remove("hidden");
  const firstInput = body.querySelector("input, select, textarea, button.btn-primary, button.btn-danger");
  if (firstInput) firstInput.focus();
}

function closeModal() {
  document.getElementById("modal-backdrop").classList.add("hidden");
  document.getElementById("modal-body").innerHTML = "";
}

function confirmDialog({ title, message, confirmLabel = "Подтвердить", danger = false }) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      closeModal();
      resolve(result);
    };
    openModal(
      title,
      `
        <p class="confirm-text">${esc(message)}</p>
        <div class="modal-footer">
          <button type="button" class="btn btn-quiet" id="confirm-no">Отмена</button>
          <button type="button" class="btn ${danger ? "btn-danger" : "btn-primary"}" id="confirm-yes">${esc(confirmLabel)}</button>
        </div>
      `,
      { confirm: true }
    );
    document.getElementById("confirm-no").addEventListener("click", () => finish(false));
    document.getElementById("confirm-yes").addEventListener("click", () => finish(true));
    const backdrop = document.getElementById("modal-backdrop");
    const closeBtn = document.getElementById("modal-close");
    const onOutside = (e) => {
      if (e.target === backdrop) finish(false);
    };
    const onClose = () => finish(false);
    const onKey = (e) => {
      if (e.key === "Escape") finish(false);
    };
    backdrop.addEventListener("click", onOutside, { once: true });
    closeBtn.addEventListener("click", onClose, { once: true });
    document.addEventListener("keydown", onKey, { once: true });
  });
}

// запросы к API

function extractErrorMessage(data, fallback) {
  if (!data) return fallback;
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail
      .map((err) => {
        const msg = String(err.msg || "Ошибка валидации").replace(/^Value error,\s*/i, "");
        const loc = Array.isArray(err.loc) ? err.loc[err.loc.length - 1] : "";
        return loc ? `${loc}: ${msg}` : msg;
      })
      .join(" | ");
  }
  return fallback;
}

async function apiRequest(path, options = {}) {
  const statusEl = document.getElementById("api-status");
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });

    const contentType = res.headers.get("content-type") || "";
    const data = contentType.includes("application/json") ? await res.json() : null;

    statusEl.classList.remove("offline");
    statusEl.innerHTML = `<span class="status-dot" aria-hidden="true"></span><span>Сервер онлайн</span>`;

    if (!res.ok) {
      throw new Error(extractErrorMessage(data, `Ошибка запроса (${res.status})`));
    }
    return data;
  } catch (err) {
    if (err instanceof TypeError) {
      statusEl.classList.add("offline");
      statusEl.innerHTML = `<span class="status-dot" aria-hidden="true"></span><span>Нет связи с сервером</span>`;
      throw new Error("Не удалось подключиться к серверу API.");
    }
    throw err;
  }
}

async function refreshCaches() {
  const [countries, clients, tours] = await Promise.all([
    apiRequest("/countries?limit=100"),
    apiRequest("/clients?limit=100"),
    apiRequest("/tours?limit=100&sort_by=start_date&order=asc"),
  ]);
  state.countriesCache = countries.items;
  state.clientsCache = clients.items;
  state.toursCache = tours.items;
  syncFilterSelects();
}

function syncFilterSelects() {
  const regionSel = document.getElementById("countries-region");
  const prevRegion = regionSel.value;
  const regions = [...new Set(state.countriesCache.map((c) => c.region))].sort();
  regionSel.innerHTML =
    `<option value="">Все регионы</option>` +
    regions.map((r) => `<option value="${esc(r)}">${esc(r)}</option>`).join("");
  regionSel.value = prevRegion;

  const tourCountrySel = document.getElementById("tours-country");
  const prevCountry = tourCountrySel.value;
  tourCountrySel.innerHTML =
    `<option value="">Все страны</option>` +
    state.countriesCache
      .map((c) => `<option value="${c.id}">${esc(c.name)} (${esc(c.iso_code)})</option>`)
      .join("");
  tourCountrySel.value = prevCountry;
}

// навигация

const TAB_META = {
  overview: {
    title: "Обзор",
    subtitle: "Выручка, загрузка туров и ближайшие вылеты",
    action: () => `<button class="btn btn-primary" type="button" id="top-new-booking">+ Новая бронь</button>`,
  },
  countries: {
    title: "Страны",
    subtitle: "Направления, визовый режим и валюты",
    action: () => `<button class="btn btn-primary" type="button" id="top-new-country">+ Добавить страну</button>`,
  },
  clients: {
    title: "Клиенты",
    subtitle: "Контакты, паспорта и история поездок",
    action: () => `<button class="btn btn-primary" type="button" id="top-new-client">+ Добавить клиента</button>`,
  },
  tours: {
    title: "Туры",
    subtitle: "Программы, даты, цены и остаток мест",
    action: () => `<button class="btn btn-primary" type="button" id="top-new-tour">+ Создать тур</button>`,
  },
  bookings: {
    title: "Бронирования",
    subtitle: "Заявки клиентов, подтверждение и отмена",
    action: () => `<button class="btn btn-primary" type="button" id="top-new-booking">+ Новая бронь</button>`,
  },
};

function switchTab(tab) {
  state.tab = tab;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tab);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tab}`);
  });
  setSidebarOpen(false);

  const meta = TAB_META[tab];
  document.getElementById("page-title").textContent = meta.title;
  document.getElementById("page-subtitle").textContent = meta.subtitle;
  document.getElementById("topbar-actions").innerHTML = meta.action();

  const bind = (id, fn) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener("click", fn);
  };
  bind("top-new-country", () => openCountryModal());
  bind("top-new-client", () => openClientModal());
  bind("top-new-tour", () => openTourModal());
  bind("top-new-booking", () => openBookingModal());

  loadCurrentTab();
}

async function loadCurrentTab() {
  try {
    await refreshStatsBadges();
    if (state.tab === "overview") await loadOverview();
    if (state.tab === "countries") await loadCountries();
    if (state.tab === "clients") await loadClients();
    if (state.tab === "tours") await loadTours();
    if (state.tab === "bookings") await loadBookings();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function refreshStatsBadges() {
  const stats = await apiRequest("/stats");
  document.getElementById("badge-countries").textContent = stats.totals.countries;
  document.getElementById("badge-clients").textContent = stats.totals.clients;
  document.getElementById("badge-tours").textContent = stats.totals.tours;
  document.getElementById("badge-bookings").textContent = stats.totals.bookings;
  return stats;
}

// обзор

async function loadOverview() {
  const stats = await refreshStatsBadges();
  const t = stats.totals;

  document.getElementById("kpi-grid").innerHTML = `
    <div class="metric-cell">
      <div class="metric-label">Подтверждённая выручка</div>
      <div class="metric-value">${esc(formatMoney(stats.revenue_confirmed))}</div>
      <div class="metric-meta">В ожидании: ${esc(formatMoney(stats.revenue_pending))}</div>
    </div>
    <div class="metric-cell">
      <div class="metric-label">Активные туры</div>
      <div class="metric-value">${t.active_tours} <span class="metric-denom">/ ${t.tours}</span></div>
      <div class="metric-meta">Свободно ${stats.total_available_seats} ${pluralize(stats.total_available_seats, "место", "места", "мест")} · распродано: ${t.sold_out_tours}</div>
    </div>
    <div class="metric-cell">
      <div class="metric-label">Средняя цена тура</div>
      <div class="metric-value">${esc(formatMoney(stats.average_tour_price))}</div>
      <div class="metric-meta">${stats.total_travelers_confirmed} ${pluralize(stats.total_travelers_confirmed, "подтверждённый турист", "подтверждённых туриста", "подтверждённых туристов")}</div>
    </div>
    <div class="metric-cell">
      <div class="metric-label">Клиентская база</div>
      <div class="metric-value">${t.clients}</div>
      <div class="metric-meta">${t.countries} ${pluralize(t.countries, "страна", "страны", "стран")} · ${t.bookings} ${pluralize(t.bookings, "бронь", "брони", "броней")}</div>
    </div>
  `;

  // Выручка по странам
  const maxVal = Math.max(
    1,
    ...stats.top_countries.map((c) => Number(c.confirmed_revenue) || 0)
  );
  const chartEl = document.getElementById("top-countries-chart");
  if (!stats.top_countries.length) {
    chartEl.innerHTML = `<div class="empty-state">Нет данных по направлениям</div>`;
  } else {
    chartEl.innerHTML = stats.top_countries
      .map((c) => {
        const rev = Number(c.confirmed_revenue) || 0;
        const pct = rev > 0 ? Math.max(4, Math.round((rev / maxVal) * 100)) : 0;
        const matchCountry = state.countriesCache.find((x) => x.iso_code === c.iso_code);
        return `
          <button type="button" class="bar-row" ${matchCountry ? `data-jump-country="${matchCountry.id}"` : "disabled"}>
            <div class="bar-row-top">
              <div class="bar-country">
                <span class="iso-tag">${esc(c.iso_code)}</span>
                <span class="bar-country-name">${esc(c.name)}</span>
                <span class="bar-meta">${c.tours_count} ${pluralize(c.tours_count, "тур", "тура", "туров")}</span>
              </div>
              <div class="bar-stats">${esc(formatMoney(rev))}</div>
            </div>
            <div class="bar-track">
              <div class="bar-fill" style="width:${pct}%"></div>
            </div>
          </button>
        `;
      })
      .join("");

    chartEl.querySelectorAll("[data-jump-country]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("tours-country").value = btn.dataset.jumpCountry;
        switchTab("tours");
      });
    });
  }

  // Статусы заявок
  const totalBookings = t.confirmed_bookings + t.pending_bookings + t.cancelled_bookings;
  const pct = (n) => (totalBookings > 0 ? Math.round((n / totalBookings) * 100) : 0);
  const pConf = pct(t.confirmed_bookings);
  const pPend = pct(t.pending_bookings);
  const pCanc = pct(t.cancelled_bookings);

  document.getElementById("bookings-breakdown").innerHTML = `
    <div class="segmented-bar" role="img" aria-label="Подтверждено ${pConf}%, ожидает ${pPend}%, отменено ${pCanc}%">
      ${t.confirmed_bookings > 0 ? `<div class="seg seg-confirmed" style="width:${pConf}%"></div>` : ""}
      ${t.pending_bookings > 0 ? `<div class="seg seg-pending" style="width:${pPend}%"></div>` : ""}
      ${t.cancelled_bookings > 0 ? `<div class="seg seg-cancelled" style="width:${pCanc}%"></div>` : ""}
    </div>
    <div class="breakdown-list">
      <div class="breakdown-row">
        <div class="breakdown-label"><span class="legend-dot confirmed" aria-hidden="true"></span>Подтверждено</div>
        <div class="breakdown-numbers">
          <span class="breakdown-val">${t.confirmed_bookings}</span>
          <span class="breakdown-pct">${pConf}%</span>
        </div>
      </div>
      <div class="breakdown-row">
        <div class="breakdown-label"><span class="legend-dot pending" aria-hidden="true"></span>Ожидает подтверждения</div>
        <div class="breakdown-numbers">
          <span class="breakdown-val">${t.pending_bookings}</span>
          <span class="breakdown-pct">${pPend}%</span>
        </div>
      </div>
      <div class="breakdown-row">
        <div class="breakdown-label"><span class="legend-dot cancelled" aria-hidden="true"></span>Отменено</div>
        <div class="breakdown-numbers">
          <span class="breakdown-val">${t.cancelled_bookings}</span>
          <span class="breakdown-pct">${pCanc}%</span>
        </div>
      </div>
    </div>
    <div class="breakdown-foot">
      <span>Всего заявок</span>
      <strong>${totalBookings}</strong>
    </div>
  `;

  // Ближайшие вылеты
  const tbody = document.getElementById("upcoming-tours-body");
  if (!stats.upcoming_tours.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state">Предстоящих туров пока нет</td></tr>`;
  } else {
    tbody.innerHTML = stats.upcoming_tours
      .map(
        (tour) => `
          <tr>
            <td>
              <div class="cell-title">${esc(tour.title)}</div>
              <div class="cell-sub">${esc(tour.city)}</div>
            </td>
            <td>
              <span class="country-inline">
                <span class="iso-tag">${esc(tour.country_iso_code)}</span>
                <span>${esc(tour.country_name)}</span>
              </span>
            </td>
            <td class="cell-nowrap num">${formatDate(tour.start_date)} — ${formatDate(tour.end_date)}</td>
            <td class="text-right cell-nowrap num"><span class="cell-strong">${tour.available_seats}</span> / ${tour.total_seats}</td>
            <td class="text-right cell-nowrap cell-strong">${esc(formatMoney(tour.price))}</td>
            <td>${tourStatusBadge(tour.status)}</td>
          </tr>
        `
      )
      .join("");
  }
}

// страны

async function loadCountries() {
  const params = new URLSearchParams({ limit: "100" });
  const search = document.getElementById("countries-search").value.trim();
  const region = document.getElementById("countries-region").value;
  const visa = document.getElementById("countries-visa").value;
  if (search) params.set("search", search);
  if (region) params.set("region", region);
  if (visa !== "") params.set("visa_required", visa);

  const data = await apiRequest(`/countries?${params.toString()}`);
  const tbody = document.getElementById("countries-body");

  if (!data.items.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">По заданным фильтрам ничего не найдено</td></tr>`;
    return;
  }

  tbody.innerHTML = data.items
    .map(
      (c) => `
        <tr>
          <td>
            <div class="cell-title">${esc(c.name)}</div>
            <div class="cell-sub">${esc(c.description || "Без описания")}</div>
          </td>
          <td><span class="iso-tag">${esc(c.iso_code)}</span></td>
          <td class="cell-nowrap">${esc(c.region)}</td>
          <td>${visaText(c.visa_required)}</td>
          <td class="mono">${esc(c.currency)}</td>
          <td class="text-right">
            <button type="button" class="link-btn" data-filter-country="${c.id}">
              ${c.tours_count} ${pluralize(c.tours_count, "тур", "тура", "туров")}
            </button>
          </td>
          <td class="text-right">
            <div class="actions-group">
              <button type="button" class="btn btn-quiet btn-sm" data-edit-country="${c.id}">Изменить</button>
              <button type="button" class="btn btn-danger-text btn-sm" data-del-country="${c.id}" data-name="${esc(c.name)}">Удалить</button>
            </div>
          </td>
        </tr>
      `
    )
    .join("");

  tbody.querySelectorAll("[data-filter-country]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("tours-country").value = btn.dataset.filterCountry;
      switchTab("tours");
    });
  });
  tbody.querySelectorAll("[data-edit-country]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = data.items.find((x) => x.id === Number(btn.dataset.editCountry));
      if (item) openCountryModal(item);
    });
  });
  tbody.querySelectorAll("[data-del-country]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Удаление страны",
        message: `Удалить «${btn.dataset.name}» из справочника? Страны с привязанными турами удалить нельзя.`,
        confirmLabel: "Удалить",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await apiRequest(`/countries/${btn.dataset.delCountry}`, { method: "DELETE" });
        showToast(res.message, "success");
        await refreshCaches();
        await loadCountries();
        await refreshStatsBadges();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
}

function openCountryModal(country = null) {
  const isEdit = Boolean(country);
  openModal(
    isEdit ? "Редактировать страну" : "Новая страна",
    `
      <form id="country-form">
        <div class="form-grid">
          <div class="form-group">
            <label for="c-name">Название *</label>
            <input id="c-name" name="name" type="text" required value="${esc(country?.name || "")}" placeholder="Испания" />
          </div>
          <div class="form-group">
            <label for="c-iso">Код ISO (2 буквы) *</label>
            <input id="c-iso" name="iso_code" type="text" required maxlength="2" value="${esc(country?.iso_code || "")}" placeholder="ES" style="text-transform:uppercase" />
          </div>
          <div class="form-group">
            <label for="c-region">Регион *</label>
            <input id="c-region" name="region" type="text" required value="${esc(country?.region || "")}" placeholder="Европа" />
          </div>
          <div class="form-group">
            <label for="c-currency">Валюта (3 буквы) *</label>
            <input id="c-currency" name="currency" type="text" required maxlength="3" value="${esc(country?.currency || "")}" placeholder="EUR" style="text-transform:uppercase" />
          </div>
          <div class="form-group full">
            <label class="checkbox-row">
              <input id="c-visa" name="visa_required" type="checkbox" ${country?.visa_required ? "checked" : ""} />
              <span>Требуется виза для граждан РФ</span>
            </label>
          </div>
          <div class="form-group full">
            <label for="c-desc">Описание</label>
            <textarea id="c-desc" name="description" placeholder="Сезонность, особенности направления...">${esc(country?.description || "")}</textarea>
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-quiet" data-close-modal>Отмена</button>
          <button type="submit" class="btn btn-primary">${isEdit ? "Сохранить" : "Добавить"}</button>
        </div>
      </form>
    `
  );

  document.getElementById("country-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const payload = {
      name: form.name.value.trim(),
      iso_code: form.iso_code.value.trim().toUpperCase(),
      region: form.region.value.trim(),
      currency: form.currency.value.trim().toUpperCase(),
      visa_required: form.visa_required.checked,
      description: form.description.value.trim(),
    };
    try {
      await apiRequest(isEdit ? `/countries/${country.id}` : "/countries", {
        method: isEdit ? "PUT" : "POST",
        body: JSON.stringify(payload),
      });
      closeModal();
      showToast(isEdit ? "Страна обновлена." : "Страна добавлена.", "success");
      await refreshCaches();
      await loadCountries();
      await refreshStatsBadges();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

// клиенты

async function loadClients() {
  const params = new URLSearchParams({ limit: "100" });
  const search = document.getElementById("clients-search").value.trim();
  if (search) params.set("search", search);

  const data = await apiRequest(`/clients?${params.toString()}`);
  const tbody = document.getElementById("clients-body");

  if (!data.items.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state">Клиенты не найдены</td></tr>`;
    return;
  }

  tbody.innerHTML = data.items
    .map(
      (cl) => `
        <tr>
          <td>
            <div class="client-cell">
              <div class="avatar" aria-hidden="true">${esc(initials(cl.full_name))}</div>
              <div>
                <div class="cell-title">${esc(cl.full_name)}</div>
                <div class="cell-sub num">${cl.birth_date ? formatDate(cl.birth_date) : "Дата рождения не указана"}</div>
              </div>
            </div>
          </td>
          <td class="cell-nowrap num">${esc(cl.phone)}</td>
          <td>${esc(cl.email)}</td>
          <td class="mono cell-nowrap">${esc(cl.passport_number)}</td>
          <td class="text-right">
            <button type="button" class="link-btn" data-client-bookings="${cl.id}" data-name="${esc(cl.full_name)}">
              ${cl.bookings_count} ${pluralize(cl.bookings_count, "бронь", "брони", "броней")}
            </button>
          </td>
          <td class="text-right">
            <div class="actions-group">
              <button type="button" class="btn btn-quiet btn-sm" data-edit-client="${cl.id}">Изменить</button>
              <button type="button" class="btn btn-danger-text btn-sm" data-del-client="${cl.id}" data-name="${esc(cl.full_name)}">Удалить</button>
            </div>
          </td>
        </tr>
      `
    )
    .join("");

  tbody.querySelectorAll("[data-client-bookings]").forEach((btn) => {
    btn.addEventListener("click", () =>
      openClientBookingsModal(Number(btn.dataset.clientBookings), btn.dataset.name)
    );
  });
  tbody.querySelectorAll("[data-edit-client]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = data.items.find((x) => x.id === Number(btn.dataset.editClient));
      if (item) openClientModal(item);
    });
  });
  tbody.querySelectorAll("[data-del-client]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Удаление клиента",
        message: `Удалить карточку «${btn.dataset.name}»? Клиентов с бронированиями удалить нельзя.`,
        confirmLabel: "Удалить",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await apiRequest(`/clients/${btn.dataset.delClient}`, { method: "DELETE" });
        showToast(res.message, "success");
        await refreshCaches();
        await loadClients();
        await refreshStatsBadges();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
}

async function openClientBookingsModal(clientId, clientName) {
  try {
    const items = await apiRequest(`/clients/${clientId}/bookings`);
    const body = items.length
      ? `
        <div class="table-wrap">
          <table class="data-table" style="min-width:520px">
            <thead>
              <tr>
                <th>№</th>
                <th>Тур</th>
                <th>Вылет</th>
                <th class="text-right">Туристы</th>
                <th class="text-right">Сумма</th>
                <th>Статус</th>
              </tr>
            </thead>
            <tbody>
              ${items
                .map(
                  (b) => `
                    <tr>
                      <td class="mono">#${b.id}</td>
                      <td>
                        <div class="cell-title">${esc(b.tour_title)}</div>
                        <div class="cell-sub">${esc(b.country_name)}</div>
                      </td>
                      <td class="cell-nowrap num">${formatDate(b.tour_start_date)}</td>
                      <td class="text-right num">${b.travelers_count}</td>
                      <td class="text-right cell-strong">${esc(formatMoney(b.total_price))}</td>
                      <td>${bookingStatusBadge(b.status)}</td>
                    </tr>
                  `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `
      : `<div class="empty-state">У клиента пока нет бронирований.</div>`;

    openModal(
      `Заявки: ${clientName}`,
      `${body}<div class="modal-footer"><button type="button" class="btn btn-primary" data-close-modal>Закрыть</button></div>`,
      { wide: true }
    );
  } catch (err) {
    showToast(err.message, "error");
  }
}

function openClientModal(client = null) {
  const isEdit = Boolean(client);
  openModal(
    isEdit ? "Редактировать клиента" : "Новый клиент",
    `
      <form id="client-form">
        <div class="form-grid">
          <div class="form-group full">
            <label for="cl-name">ФИО полностью *</label>
            <input id="cl-name" name="full_name" type="text" required value="${esc(client?.full_name || "")}" placeholder="Иванова Светлана Петровна" />
          </div>
          <div class="form-group">
            <label for="cl-phone">Телефон *</label>
            <input id="cl-phone" name="phone" type="tel" required value="${esc(client?.phone || "")}" placeholder="+7 (916) 555-12-34" />
          </div>
          <div class="form-group">
            <label for="cl-email">Email *</label>
            <input id="cl-email" name="email" type="email" required value="${esc(client?.email || "")}" placeholder="client@example.ru" />
          </div>
          <div class="form-group">
            <label for="cl-passport">Серия и номер паспорта *</label>
            <input id="cl-passport" name="passport_number" type="text" required value="${esc(client?.passport_number || "")}" placeholder="4525 654321" />
          </div>
          <div class="form-group">
            <label for="cl-birth">Дата рождения</label>
            <input id="cl-birth" name="birth_date" type="date" value="${esc(client?.birth_date || "")}" />
          </div>
          <div class="form-group full">
            <label for="cl-notes">Примечания</label>
            <textarea id="cl-notes" name="notes" placeholder="Пожелания по перелёту, питанию, размещению...">${esc(client?.notes || "")}</textarea>
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-quiet" data-close-modal>Отмена</button>
          <button type="submit" class="btn btn-primary">${isEdit ? "Сохранить" : "Добавить"}</button>
        </div>
      </form>
    `
  );

  document.getElementById("client-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const payload = {
      full_name: form.full_name.value.trim(),
      phone: form.phone.value.trim(),
      email: form.email.value.trim(),
      passport_number: form.passport_number.value.trim(),
      birth_date: form.birth_date.value || null,
      notes: form.notes.value.trim(),
    };
    try {
      await apiRequest(isEdit ? `/clients/${client.id}` : "/clients", {
        method: isEdit ? "PUT" : "POST",
        body: JSON.stringify(payload),
      });
      closeModal();
      showToast(isEdit ? "Данные клиента обновлены." : "Клиент добавлен.", "success");
      await refreshCaches();
      await loadClients();
      await refreshStatsBadges();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

// туры

async function loadTours() {
  const params = new URLSearchParams({ limit: "100" });
  const search = document.getElementById("tours-search").value.trim();
  const countryId = document.getElementById("tours-country").value;
  const statusVal = document.getElementById("tours-status").value;
  const minPrice = document.getElementById("tours-min-price").value;
  const maxPrice = document.getElementById("tours-max-price").value;
  const [sortBy, order] = document.getElementById("tours-sort").value.split(":");

  if (search) params.set("search", search);
  if (countryId) params.set("country_id", countryId);
  if (statusVal) params.set("status", statusVal);
  if (minPrice) params.set("min_price", minPrice);
  if (maxPrice) params.set("max_price", maxPrice);
  params.set("sort_by", sortBy);
  params.set("order", order);

  const data = await apiRequest(`/tours?${params.toString()}`);

  const countEl = document.getElementById("tours-count");
  countEl.textContent = `${data.total} ${pluralize(data.total, "тур", "тура", "туров")}`;

  const cardsWrap = document.getElementById("tours-cards-view");
  const tableWrap = document.getElementById("tours-table-view");
  cardsWrap.classList.toggle("hidden", state.tourView !== "cards");
  tableWrap.classList.toggle("hidden", state.tourView !== "table");

  if (!data.items.length) {
    cardsWrap.innerHTML = `<div class="panel empty-state" style="grid-column:1/-1">Туры по заданным фильтрам не найдены</div>`;
    document.getElementById("tours-table-body").innerHTML = `<tr><td colspan="7" class="empty-state">Туры по заданным фильтрам не найдены</td></tr>`;
    return;
  }

  cardsWrap.innerHTML = data.items
    .map((t) => {
      const reserved = t.total_seats - t.available_seats;
      const fillPct = t.total_seats > 0 ? Math.round((reserved / t.total_seats) * 100) : 0;
      const barCls = t.available_seats === 0 ? "full" : t.available_seats <= 3 ? "low" : "";
      const archivedCls = t.status === "archived" ? " is-archived" : "";
      return `
        <article class="tour-card${archivedCls}">
          <div class="tour-card-body">
            <div class="tour-card-meta">
              <div class="tour-location">
                <span class="iso-tag">${esc(t.country_iso_code)}</span>
                <span>${esc(t.country_name)} · ${esc(t.city)}</span>
              </div>
              ${tourStatusBadge(t.status)}
            </div>
            <div>
              <h3 class="tour-card-title">${esc(t.title)}</h3>
              <div class="tour-dates">${formatDate(t.start_date)} — ${formatDate(t.end_date)} · ${t.duration_days} ${pluralize(t.duration_days, "день", "дня", "дней")}</div>
            </div>
            <p class="tour-desc">${esc(t.description || "Программа уточняется у менеджера.")}</p>
            <div class="seat-bar-wrap">
              <div class="seat-bar-label">
                <span>Свободно <strong>${t.available_seats}</strong> из ${t.total_seats}</span>
                <span>${fillPct}% занято</span>
              </div>
              <div class="seat-bar-track">
                <div class="seat-bar-fill ${barCls}" style="width:${fillPct}%"></div>
              </div>
            </div>
          </div>
          <div class="tour-card-footer">
            <div class="tour-price">${esc(formatMoney(t.price))} <small>/ чел.</small></div>
            <div class="actions-group">
              ${t.status === "active" && t.available_seats > 0
                ? `<button type="button" class="btn btn-outline btn-sm" data-book-tour="${t.id}">Забронировать</button>`
                : ""}
              <button type="button" class="icon-btn icon-btn-sm" data-edit-tour="${t.id}" title="Редактировать" aria-label="Редактировать тур">
                <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"></path><path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z"></path></svg>
              </button>
              <button type="button" class="icon-btn icon-btn-sm danger" data-del-tour="${t.id}" data-title="${esc(t.title)}" title="Удалить" aria-label="Удалить тур">
                <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"></path><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"></path><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"></path></svg>
              </button>
            </div>
          </div>
        </article>
      `;
    })
    .join("");

  document.getElementById("tours-table-body").innerHTML = data.items
    .map(
      (t) => `
        <tr>
          <td>
            <div class="cell-title">${esc(t.title)}</div>
            <div class="cell-sub">${t.duration_days} ${pluralize(t.duration_days, "день", "дня", "дней")}</div>
          </td>
          <td>
            <span class="country-inline">
              <span class="iso-tag">${esc(t.country_iso_code)}</span>
              <span>${esc(t.country_name)} · ${esc(t.city)}</span>
            </span>
          </td>
          <td class="cell-nowrap num">${formatDate(t.start_date)} — ${formatDate(t.end_date)}</td>
          <td class="text-right cell-nowrap num"><span class="cell-strong">${t.available_seats}</span> / ${t.total_seats}</td>
          <td class="text-right cell-nowrap cell-strong">${esc(formatMoney(t.price))}</td>
          <td>${tourStatusBadge(t.status)}</td>
          <td class="text-right">
            <div class="actions-group">
              ${t.status === "active" && t.available_seats > 0
                ? `<button type="button" class="btn btn-outline btn-sm" data-book-tour="${t.id}">Забронировать</button>`
                : ""}
              <button type="button" class="btn btn-quiet btn-sm" data-edit-tour="${t.id}">Изменить</button>
              <button type="button" class="btn btn-danger-text btn-sm" data-del-tour="${t.id}" data-title="${esc(t.title)}">Удалить</button>
            </div>
          </td>
        </tr>
      `
    )
    .join("");

  const bindTourEvents = (root) => {
    root.querySelectorAll("[data-book-tour]").forEach((btn) => {
      btn.addEventListener("click", () => openBookingModal(Number(btn.dataset.bookTour)));
    });
    root.querySelectorAll("[data-edit-tour]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = data.items.find((x) => x.id === Number(btn.dataset.editTour));
        if (item) openTourModal(item);
      });
    });
    root.querySelectorAll("[data-del-tour]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const ok = await confirmDialog({
          title: "Удаление тура",
          message: `Удалить тур «${btn.dataset.title}»? Туры со связанными бронированиями удалить нельзя.`,
          confirmLabel: "Удалить",
          danger: true,
        });
        if (!ok) return;
        try {
          const res = await apiRequest(`/tours/${btn.dataset.delTour}`, { method: "DELETE" });
          showToast(res.message, "success");
          await refreshCaches();
          await loadTours();
          await refreshStatsBadges();
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
  };
  bindTourEvents(cardsWrap);
  bindTourEvents(tableWrap);
}

function openTourModal(tour = null) {
  const isEdit = Boolean(tour);
  const countryOptions = state.countriesCache
    .map(
      (c) =>
        `<option value="${c.id}" ${tour?.country_id === c.id ? "selected" : ""}>${esc(c.name)} (${esc(c.iso_code)})</option>`
    )
    .join("");

  openModal(
    isEdit ? "Редактировать тур" : "Новый тур",
    `
      <form id="tour-form">
        <div class="form-grid">
          <div class="form-group full">
            <label for="t-title">Название тура *</label>
            <input id="t-title" name="title" type="text" required value="${esc(tour?.title || "")}" placeholder="Барселона и побережье Коста-Брава" />
          </div>
          <div class="form-group">
            <label for="t-country">Страна *</label>
            <select id="t-country" name="country_id" required>${countryOptions}</select>
          </div>
          <div class="form-group">
            <label for="t-city">Город / курорт *</label>
            <input id="t-city" name="city" type="text" required value="${esc(tour?.city || "")}" placeholder="Барселона" />
          </div>
          <div class="form-group">
            <label for="t-start">Дата начала *</label>
            <input id="t-start" name="start_date" type="date" required value="${esc(tour?.start_date || "2027-06-10")}" />
          </div>
          <div class="form-group">
            <label for="t-end">Дата окончания *</label>
            <input id="t-end" name="end_date" type="date" required value="${esc(tour?.end_date || "2027-06-17")}" />
          </div>
          <div class="form-group">
            <label for="t-price">Цена за 1 туриста, ₽ *</label>
            <input id="t-price" name="price" type="number" min="1" step="0.01" required value="${tour ? tour.price : ""}" placeholder="125000" />
          </div>
          <div class="form-group">
            <label for="t-seats">Всего мест *</label>
            <input id="t-seats" name="total_seats" type="number" min="1" max="500" required value="${tour ? tour.total_seats : 16}" />
          </div>
          <div class="form-group">
            <label for="t-status">Статус</label>
            <select id="t-status" name="status">
              <option value="active" ${!tour || tour.status === "active" ? "selected" : ""}>Активен</option>
              <option value="sold_out" ${tour?.status === "sold_out" ? "selected" : ""}>Распродан</option>
              <option value="archived" ${tour?.status === "archived" ? "selected" : ""}>В архиве</option>
            </select>
          </div>
          <div class="form-group">
            <label for="t-duration">Длительность (дней)</label>
            <input id="t-duration" name="duration_days" type="number" min="1" value="${tour ? tour.duration_days : ""}" placeholder="По датам" />
          </div>
          <div class="form-group full">
            <label for="t-desc">Описание программы</label>
            <textarea id="t-desc" name="description" placeholder="Что включено, отель, экскурсии...">${esc(tour?.description || "")}</textarea>
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-quiet" data-close-modal>Отмена</button>
          <button type="submit" class="btn btn-primary">${isEdit ? "Сохранить" : "Создать тур"}</button>
        </div>
      </form>
    `,
    { wide: true }
  );

  const startInput = document.getElementById("t-start");
  const endInput = document.getElementById("t-end");
  const durInput = document.getElementById("t-duration");
  const recalcDays = () => {
    if (startInput.value && endInput.value) {
      const diff = Math.round((new Date(endInput.value) - new Date(startInput.value)) / 86400000);
      if (diff >= 0) durInput.value = Math.max(1, diff);
    }
  };
  startInput.addEventListener("change", recalcDays);
  endInput.addEventListener("change", recalcDays);

  document.getElementById("tour-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const payload = {
      title: form.title.value.trim(),
      country_id: Number(form.country_id.value),
      city: form.city.value.trim(),
      start_date: form.start_date.value,
      end_date: form.end_date.value,
      price: Number(form.price.value),
      total_seats: Number(form.total_seats.value),
      status: form.status.value,
      description: form.description.value.trim(),
    };
    if (form.duration_days.value) {
      payload.duration_days = Number(form.duration_days.value);
    }
    try {
      await apiRequest(isEdit ? `/tours/${tour.id}` : "/tours", {
        method: isEdit ? "PUT" : "POST",
        body: JSON.stringify(payload),
      });
      closeModal();
      showToast(isEdit ? "Тур обновлён." : "Тур создан.", "success");
      await refreshCaches();
      await loadTours();
      await refreshStatsBadges();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

// бронирования

async function loadBookings() {
  const params = new URLSearchParams({ limit: "100" });
  const search = document.getElementById("bookings-search").value.trim();
  const statusVal = document.getElementById("bookings-status").value;
  if (search) params.set("search", search);
  if (statusVal) params.set("status", statusVal);

  const data = await apiRequest(`/bookings?${params.toString()}`);
  const tbody = document.getElementById("bookings-body");

  if (!data.items.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">Бронирования не найдены</td></tr>`;
    return;
  }

  tbody.innerHTML = data.items
    .map(
      (b) => `
        <tr>
          <td class="mono cell-nowrap">#${b.id}</td>
          <td>
            <div class="cell-title">${esc(b.client_name)}</div>
            <div class="cell-sub">${esc(b.client_email)}</div>
          </td>
          <td>
            <div class="cell-title">${esc(b.tour_title)}</div>
            <div class="cell-sub">${esc(b.country_name)} · вылет ${formatDate(b.tour_start_date)}</div>
          </td>
          <td class="text-right cell-nowrap num">${b.travelers_count}</td>
          <td class="text-right cell-nowrap cell-strong">${esc(formatMoney(b.total_price))}</td>
          <td>${bookingStatusBadge(b.status)}</td>
          <td class="text-right">
            <div class="actions-group">
              ${b.status === "pending"
                ? `<button type="button" class="btn btn-action-confirm btn-sm" data-confirm-booking="${b.id}">Подтвердить</button>`
                : ""}
              ${b.status !== "cancelled"
                ? `<button type="button" class="btn btn-action-cancel btn-sm" data-cancel-booking="${b.id}">Отменить</button>`
                : ""}
              <button type="button" class="btn btn-danger-text btn-sm" data-del-booking="${b.id}">Удалить</button>
            </div>
          </td>
        </tr>
      `
    )
    .join("");

  tbody.querySelectorAll("[data-confirm-booking]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await apiRequest(`/bookings/${btn.dataset.confirmBooking}/confirm`, { method: "POST" });
        showToast("Бронирование подтверждено.", "success");
        await refreshCaches();
        await loadBookings();
        await refreshStatsBadges();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  tbody.querySelectorAll("[data-cancel-booking]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Отмена бронирования",
        message: `Отменить заявку #${btn.dataset.cancelBooking} и вернуть места обратно в продажу?`,
        confirmLabel: "Отменить бронь",
      });
      if (!ok) return;
      try {
        await apiRequest(`/bookings/${btn.dataset.cancelBooking}/cancel`, { method: "POST" });
        showToast("Бронирование отменено, места возвращены.", "warning");
        await refreshCaches();
        await loadBookings();
        await refreshStatsBadges();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  tbody.querySelectorAll("[data-del-booking]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Удаление записи",
        message: `Удалить бронирование #${btn.dataset.delBooking}? Если оно не отменено, места вернутся в тур.`,
        confirmLabel: "Удалить",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await apiRequest(`/bookings/${btn.dataset.delBooking}`, { method: "DELETE" });
        showToast(res.message, "success");
        await refreshCaches();
        await loadBookings();
        await refreshStatsBadges();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
}

async function openBookingModal(preselectedTourId = null) {
  try {
    await refreshCaches();
  } catch (err) {
    showToast(err.message, "error");
    return;
  }

  const activeTours = state.toursCache.filter((t) => t.status !== "archived");
  if (!state.clientsCache.length || !activeTours.length) {
    showToast("Нужен хотя бы один клиент и один неархивный тур.", "warning");
    return;
  }

  const clientOptions = state.clientsCache
    .map((c) => `<option value="${c.id}">${esc(c.full_name)} (${esc(c.email)})</option>`)
    .join("");

  const tourOptions = activeTours
    .map((t) => {
      const seatText = t.available_seats > 0 ? `свободно ${t.available_seats}` : "мест нет";
      const selected = preselectedTourId === t.id ? "selected" : "";
      return `<option value="${t.id}" ${selected}>${esc(t.title)} — ${esc(formatMoney(t.price))} (${seatText})</option>`;
    })
    .join("");

  openModal(
    "Новое бронирование",
    `
      <form id="booking-form">
        <div class="form-grid">
          <div class="form-group full">
            <label for="b-client">Клиент *</label>
            <select id="b-client" name="client_id" required>${clientOptions}</select>
          </div>
          <div class="form-group full">
            <label for="b-tour">Тур *</label>
            <select id="b-tour" name="tour_id" required>${tourOptions}</select>
          </div>
          <div class="form-group">
            <label for="b-count">Число туристов *</label>
            <input id="b-count" name="travelers_count" type="number" min="1" max="50" value="2" required />
          </div>
          <div class="form-group">
            <label for="b-status">Статус заявки</label>
            <select id="b-status" name="status">
              <option value="pending">Ожидает подтверждения</option>
              <option value="confirmed">Подтверждено</option>
            </select>
          </div>
          <div class="form-group full">
            <div class="calc-box" id="booking-calc">
              <div>
                <div class="calc-seats" id="calc-seats-info">Остаток мест: —</div>
                <div class="calc-formula" id="calc-formula">—</div>
              </div>
              <div class="calc-total" id="calc-total">0 ₽</div>
            </div>
          </div>
          <div class="form-group full">
            <label for="b-notes">Комментарий</label>
            <textarea id="b-notes" name="notes" placeholder="Пожелания по размещению, страховке или оплате..."></textarea>
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-quiet" data-close-modal>Отмена</button>
          <button type="submit" class="btn btn-primary" id="booking-submit-btn">Оформить бронь</button>
        </div>
      </form>
    `
  );

  const tourSel = document.getElementById("b-tour");
  const countInput = document.getElementById("b-count");
  const calcBox = document.getElementById("booking-calc");
  const seatsInfo = document.getElementById("calc-seats-info");
  const formulaEl = document.getElementById("calc-formula");
  const totalEl = document.getElementById("calc-total");
  const submitBtn = document.getElementById("booking-submit-btn");

  const updateCalc = () => {
    const tour = activeTours.find((t) => t.id === Number(tourSel.value));
    const count = Math.max(1, Number(countInput.value) || 1);
    if (!tour) return;

    const total = tour.price * count;
    const enough = tour.available_seats >= count && tour.status !== "sold_out";
    calcBox.classList.toggle("warning", !enough);
    seatsInfo.textContent = enough
      ? `Свободно ${tour.available_seats} из ${tour.total_seats} · останется ${tour.available_seats - count}`
      : `Недостаточно мест: доступно ${tour.available_seats}, нужно ${count}`;
    formulaEl.textContent = `${formatMoney(tour.price)} × ${count} чел.`;
    totalEl.textContent = formatMoney(total);
    submitBtn.disabled = !enough;
  };

  tourSel.addEventListener("change", updateCalc);
  countInput.addEventListener("input", updateCalc);
  updateCalc();

  document.getElementById("booking-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const payload = {
      client_id: Number(form.client_id.value),
      tour_id: Number(form.tour_id.value),
      travelers_count: Number(form.travelers_count.value),
      status: form.status.value,
      notes: form.notes.value.trim(),
    };
    try {
      const created = await apiRequest("/bookings", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeModal();
      showToast(`Бронь #${created.id} создана — ${formatMoney(created.total_price)}.`, "success");
      await refreshCaches();
      await loadCurrentTab();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

// инициализация

function bindEvents() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.querySelectorAll("[data-go-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.goTab));
  });

  document.getElementById("mobile-menu-btn").addEventListener("click", () => {
    const isOpen = document.getElementById("sidebar").classList.contains("open");
    setSidebarOpen(!isOpen);
  });
  document.getElementById("sidebar-backdrop").addEventListener("click", () => {
    setSidebarOpen(false);
  });

  document.getElementById("modal-close").addEventListener("click", closeModal);
  document.getElementById("modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeModal();
      setSidebarOpen(false);
    }
  });

  // Страны
  document.getElementById("countries-search").addEventListener("input", debounce(loadCountries));
  document.getElementById("countries-region").addEventListener("change", loadCountries);
  document.getElementById("countries-visa").addEventListener("change", loadCountries);
  document.getElementById("countries-reset").addEventListener("click", () => {
    document.getElementById("countries-search").value = "";
    document.getElementById("countries-region").value = "";
    document.getElementById("countries-visa").value = "";
    loadCountries();
  });

  // Клиенты
  document.getElementById("clients-search").addEventListener("input", debounce(loadClients));
  document.getElementById("clients-reset").addEventListener("click", () => {
    document.getElementById("clients-search").value = "";
    loadClients();
  });

  // Туры
  document.getElementById("tours-search").addEventListener("input", debounce(loadTours));
  document.getElementById("tours-country").addEventListener("change", loadTours);
  document.getElementById("tours-status").addEventListener("change", loadTours);
  document.getElementById("tours-min-price").addEventListener("input", debounce(loadTours));
  document.getElementById("tours-max-price").addEventListener("input", debounce(loadTours));
  document.getElementById("tours-sort").addEventListener("change", loadTours);
  document.getElementById("tours-reset").addEventListener("click", () => {
    document.getElementById("tours-search").value = "";
    document.getElementById("tours-country").value = "";
    document.getElementById("tours-status").value = "";
    document.getElementById("tours-min-price").value = "";
    document.getElementById("tours-max-price").value = "";
    document.getElementById("tours-sort").value = "start_date:asc";
    loadTours();
  });

  const setTourView = (mode) => {
    state.tourView = mode;
    const isCards = mode === "cards";
    const cardsBtn = document.getElementById("view-cards-btn");
    const tableBtn = document.getElementById("view-table-btn");
    cardsBtn.classList.toggle("active", isCards);
    cardsBtn.setAttribute("aria-pressed", String(isCards));
    tableBtn.classList.toggle("active", !isCards);
    tableBtn.setAttribute("aria-pressed", String(!isCards));
    loadTours();
  };
  document.getElementById("view-cards-btn").addEventListener("click", () => setTourView("cards"));
  document.getElementById("view-table-btn").addEventListener("click", () => setTourView("table"));

  // Бронирования
  document.getElementById("bookings-search").addEventListener("input", debounce(loadBookings));
  document.getElementById("bookings-status").addEventListener("change", loadBookings);
  document.getElementById("bookings-reset").addEventListener("click", () => {
    document.getElementById("bookings-search").value = "";
    document.getElementById("bookings-status").value = "";
    loadBookings();
  });
}

(async function init() {
  bindEvents();
  try {
    await refreshCaches();
  } catch (err) {
    showToast(err.message, "error");
  }
  switchTab("overview");
})();
