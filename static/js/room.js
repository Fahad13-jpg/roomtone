// Rooms with several views, an evening light and, on the Try a room page, two colors to compare.
const $ = (selector, root = document) => root.querySelector(selector);
const repaint = (element, slug) => { element.className = `${element.className.replace(/\bc-[\w-]+/, "").trim()} c-${slug}`; };

for (const scene of document.querySelectorAll("[data-scene]")) {
  const room = $(".room", scene);
  const image = $("img", room);
  const tall = (key) => key === "office" || key === "corner";

  scene.addEventListener("click", (event) => {
    const view = event.target.closest("[data-view]");
    if (view) {
      const { view: key, l, s, alt } = view.dataset;
      // Wait for the new photo, so that its mask never appears over the old one.
      const next = new Image();
      next.sizes = image.sizes;
      next.srcset = `${s} ${tall(key) ? 700 : 1000}w, ${l} ${tall(key) ? 1300 : 2000}w`;
      const show = () => {
        if (view.getAttribute("aria-pressed") !== "true") return;
        room.className = `room room--${key}${room.classList.contains("is-evening") ? " is-evening" : ""}`;
        room.dataset.room = key;
        image.srcset = next.srcset;
        image.src = l;
        image.alt = `Painted ${alt}`;
        scene.dispatchEvent(new CustomEvent("room", { detail: key }));
      };
      for (const b of scene.querySelectorAll("[data-view]")) b.setAttribute("aria-pressed", b === view);
      next.decode().then(show, show);
    }
    const evening = event.target.closest("[data-evening]");
    if (evening) evening.setAttribute("aria-pressed", room.classList.toggle("is-evening"));
  });
}

const studio = $("[data-studio]");
if (studio) {
  const room = $(".room", studio);
  const slots = { a: $('[data-slot="a"]', studio), b: $('[data-slot="b"]', studio) };
  const dots = [...studio.querySelectorAll("[data-slug]")];
  const bySlug = Object.fromEntries(dots.map((d) => [d.dataset.slug, d]));
  const query = new URLSearchParams(location.search);
  const picked = { a: $(".dots [aria-pressed=true]", studio).dataset.slug, b: bySlug[query.get("b")] ? query.get("b") : null };
  let active = "a";

  const draw = () => {
    const two = Boolean(picked.b);
    for (const part of room.querySelectorAll('[data-split], .tapeline, [data-paint="b"]')) part.hidden = !two;
    for (const side of ["a", "b"]) {
      const slot = slots[side];
      slot.setAttribute("aria-pressed", side === active);
      const dot = bySlug[picked[side]];
      if (dot) {
        repaint(slot, dot.dataset.slug);
        repaint($(`[data-paint="${side}"]`, room), dot.dataset.slug);
      } else slot.className = "";
      $("[data-name]", slot).textContent = dot ? dot.dataset.name : "Compare";
      $("[data-note]", slot).textContent = dot ? dot.dataset.code : "Add a second color";
    }
    const now = bySlug[picked[active] ?? picked.a];
    for (const d of dots) d.setAttribute("aria-pressed", d === now);
    $("[data-current]", studio).value = now.dataset.slug;
    const link = $("[data-current-link]", studio);
    link.href = now.dataset.url;
    link.textContent = `Buy ${now.dataset.name}`;
    $("[data-remove]", studio).hidden = !two;
    const address = new URLSearchParams({ room: room.dataset.room, a: picked.a, ...(two && { b: picked.b }) });
    history.replaceState(null, "", `?${address}`);
  };

  studio.addEventListener("click", async (event) => {
    const slot = event.target.closest("[data-slot]");
    const dot = event.target.closest(".dots [data-slug]");
    if (slot) {
      active = slot.dataset.slot;
      // A new second color starts as the natural rival of the first, so there is something to compare at once.
      if (active === "b" && !picked.b) picked.b = dots[(dots.indexOf(bySlug[picked.a]) + 11) % dots.length].dataset.slug;
    } else if (dot) picked[active] = dot.dataset.slug;
    else if (event.target.closest("[data-shuffle]")) picked[active] = dots[Math.floor(Math.random() * dots.length)].dataset.slug;
    else if (event.target.closest("[data-remove]")) { picked.b = null; active = "a"; }
    else if (event.target.closest("[data-copy]")) {
      const label = $("[data-copy] span", studio);
      try {
        await navigator.clipboard.writeText(location.href);
        label.textContent = "Copied";
      } catch { label.textContent = "Copy it from the address bar"; }
      setTimeout(() => { label.textContent = "Copy link"; }, 2500);
      return;
    } else return;
    draw();
  });
  $("[data-scene]", studio).addEventListener("room", draw);
  draw();
}
