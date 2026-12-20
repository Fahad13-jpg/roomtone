// Cart, menu and small helpers. Every form also works without this file.
const $ = (selector, root = document) => root.querySelector(selector);
const drawer = $("#drawer");

export const post = (form, extra = {}) => {
  const data = new FormData(form);
  for (const [key, value] of Object.entries(extra)) data.set(key, value);
  return fetch(form.action || location.href, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" } });
};

function setCount(n) {
  for (const badge of document.querySelectorAll("[data-count]")) {
    badge.textContent = n;
    badge.hidden = !Number(n);
  }
}

// After a form comes back with mistakes, start at the first one.
$('main [aria-invalid="true"]')?.focus();

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (form.matches("[data-add]")) {
    event.preventDefault();
    const button = event.submitter ?? $("button:not([type])", form);
    if (button.disabled) return;
    button.disabled = true;
    try {
      const response = await post(form);
      if (!response.ok && response.status !== 409) throw new Error(response.status);
      drawer.innerHTML = await response.text(); // Our own template, which escapes everything it prints.
      setCount(response.headers.get("X-Cart-Count") ?? 0);
      if (!drawer.open) drawer.showModal();
    } catch {
      form.submit(); // Let the normal page load deal with it.
    } finally {
      button.disabled = false;
    }
  } else if (form.matches("[data-save]")) {
    event.preventDefault();
    const button = $("button", form);
    try {
      const response = await post(form);
      if (!response.ok) throw new Error(response.status);
      button.setAttribute("aria-pressed", (await response.json()).saved);
    } catch {
      form.submit();
    }
  } else if (form.matches("[data-once]")) {
    // Stops a second click from sending the form twice. The server would ignore it anyway.
    setTimeout(() => { for (const b of form.querySelectorAll("button")) b.disabled = true; });
  }
});

document.addEventListener("click", (event) => {
  const open = event.target.closest("[data-open]");
  if (open) document.getElementById(open.dataset.open).showModal();
  const dialog = event.target.closest("dialog");
  if (dialog && (event.target === dialog || event.target.closest("[data-close]"))) dialog.close();

  const step = event.target.closest("[data-step]");
  if (step) {
    const input = $("input", step.closest("[data-qty]"));
    const next = Math.min(Number(input.max), Math.max(Number(input.min), Number(input.value || 0) + Number(step.dataset.step)));
    if (next !== Number(input.value)) {
      input.value = next;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }
});

// On the cart page a changed quantity is sent right away.
document.addEventListener("change", (event) => {
  const form = event.target.closest("[data-auto]");
  if (form) form.requestSubmit();
});

// Coming back with the Back button should not show an open menu, a stale cart or disabled buttons.
addEventListener("pagehide", () => { for (const d of document.querySelectorAll("dialog[open]")) d.close(); });
addEventListener("pageshow", (event) => {
  if (event.persisted) for (const b of document.querySelectorAll("[data-once] button")) b.disabled = false;
});

// The landing page: seven colors, one bedroom.
const hero = $("[data-hero]");
if (hero) {
  hero.addEventListener("click", (event) => {
    const button = event.target.closest(".strip button");
    if (!button) return;
    const swap = (element) => { element.className = `${element.className.replace(/\bc-[\w-]+/, "").trim()} c-${button.dataset.slug}`; };
    swap(hero);
    swap($("[data-paint]", hero));
    $("[data-hero-name]", hero).textContent = button.dataset.name;
    $("[data-hero-link]", hero).href = button.dataset.url;
    for (const b of hero.querySelectorAll(".strip button")) b.setAttribute("aria-pressed", b === button);
  });
}

// The tape between two colors. Also used by room.js, which changes the same elements.
for (const split of document.querySelectorAll("[data-split]")) {
  const room = split.closest(".room");
  const move = () => room.style.setProperty("--cut", `${split.value}%`);
  split.addEventListener("input", move);
  move();
}

// Filters on the color page
const filters = $("[data-filters]");
if (filters) {
  const results = $("[data-results]");
  let request, wait;
  const load = async (url, remember = true) => {
    request?.abort();
    request = new AbortController();
    results.classList.add("is-busy");
    try {
      const response = await fetch(url, { headers: { "X-Requested-With": "fetch" }, signal: request.signal });
      if (!response.ok) throw new Error(response.status);
      results.innerHTML = await response.text();
      if (remember) history.replaceState(null, "", url);
    } catch (error) {
      if (error.name === "AbortError") return;
      location.href = url;
    }
    results.classList.remove("is-busy");
  };
  const address = () => {
    const query = new URLSearchParams([...new FormData(filters)].filter(([, value]) => value));
    return `${location.pathname}${query.size ? `?${query}` : ""}`;
  };
  filters.addEventListener("input", () => { clearTimeout(wait); wait = setTimeout(() => load(address()), 180); });
  filters.addEventListener("submit", (event) => { event.preventDefault(); load(address()); });
  results.addEventListener("click", (event) => {
    if (!event.target.closest("[data-clear]")) return;
    event.preventDefault();
    for (const field of filters.elements) if (field.name) field.value = "";
    load(address());
  });
}

// Calculator: the server does the sums, this only asks again when a number changes.
const calc = $("[data-calc]");
if (calc) {
  const answer = $("[data-answer]");
  const width = $("[data-width]", calc);
  let request, wait;
  const refresh = async () => {
    const data = new FormData(calc);
    width.hidden = data.get("shape") === "wall";
    data.delete("csrfmiddlewaretoken");
    request?.abort();
    request = new AbortController();
    try {
      const response = await fetch(`${location.pathname}?${new URLSearchParams(data)}`, { headers: { "X-Requested-With": "fetch" }, signal: request.signal });
      if (!response.ok) throw new Error(response.status);
      answer.innerHTML = await response.text();
    } catch (error) {
      if (error.name !== "AbortError") $("[data-calc-go]", calc).hidden = false;
    }
  };
  $("[data-calc-go]", calc).hidden = true;
  width.hidden = new FormData(calc).get("shape") === "wall";
  calc.addEventListener("input", () => { clearTimeout(wait); wait = setTimeout(refresh, 220); });
  calc.addEventListener("change", () => { clearTimeout(wait); wait = setTimeout(refresh, 20); });
}

// Checkout: sales tax depends on the state.
const checkout = $("[data-checkout]");
if (checkout) {
  checkout.elements.state.addEventListener("change", async () => {
    try {
      const response = await post(checkout);
      if (response.ok) $("[data-summary-box]").innerHTML = await response.text();
    } catch { /* The total is worked out again when the form is sent. */ }
  });
}

// Color and product pages: price and stock follow the chosen finish and size.
const buy = $("[data-buy]");
if (buy) {
  const refresh = () => {
    const finish = $("input[name=product]:checked", buy);
    const size = $("input[name=size]:checked", buy);
    for (const price of buy.querySelectorAll("[data-price]")) price.textContent = finish.dataset[price.dataset.price] ?? "";
    const left = Number(finish.dataset[`${size.value.toLowerCase()}Left`]);
    const note = $("[data-stock]", buy);
    note.hidden = left > 10;
    note.textContent = left ? `Only ${left} left in this size.` : "Out of stock in this size. The other size may still be available.";
    $("[data-submit]", buy).disabled = !left;
  };
  buy.addEventListener("change", refresh);
  refresh();
}
const tint = $("[data-tint]");
if (tint) tint.addEventListener("change", () => {
  const art = $("[data-tint-art]");
  art.className = `${art.className.replace(/\bc-[\w-]+/, "").trim()} c-${tint.value}`;
});
