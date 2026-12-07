/* Y-Motors — scripts d'interface (sans dépendance, compatibles avec la CSP stricte : aucun script en ligne).
   Sécurité : aucun innerHTML ni eval ; le DOM est construit avec createElement/textContent ; les données
   lues depuis la page sont validées avant usage ; la position n'est lue que sur action explicite. */
(function () {
  "use strict";
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  // Messages flash : fermeture manuelle + automatique
  $$(".alert[data-autoclose]").forEach((el) => setTimeout(() => el.remove(), 6000));
  document.addEventListener("click", (e) => {
    const close = e.target.closest(".alert .close");
    if (close) close.closest(".alert").remove();
  });

  // Menus mobiles
  // Menu unique (mobile) : bouton à droite de la barre, ouvre toutes les options.
  const navToggle = $("#nav-toggle");
  const mobileMenu = $("#mobile-menu");
  const setMenu = (open) => {
    $(".topbar").classList.toggle("open", open);
    document.body.classList.toggle("menu-open", open);
    if (mobileMenu) mobileMenu.hidden = !open;
    navToggle.setAttribute("aria-expanded", String(open));
    navToggle.setAttribute("aria-label", open ? "Fermer le menu" : "Ouvrir le menu");
    const icon = navToggle.querySelector("i");
    if (icon) icon.className = open ? "fa-solid fa-xmark" : "fa-solid fa-bars";
  };
  if (navToggle) {
    navToggle.addEventListener("click", () => setMenu(!$(".topbar").classList.contains("open")));
    if (mobileMenu) mobileMenu.addEventListener("click", (e) => { if (e.target.closest("a")) setMenu(false); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") setMenu(false); });
    window.addEventListener("resize", () => { if (window.innerWidth > 960) setMenu(false); });
  }

  // Confirmation des actions sensibles + anti double-clic
  document.addEventListener("submit", (e) => {
    const msg = e.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
    const btn = e.submitter;
    if (btn && !btn.hasAttribute("data-keep")) setTimeout(() => { btn.disabled = true; }, 0);
  });

  // Clés d'idempotence : un formulaire soumis deux fois ne crée qu'une opération
  const uid = () => {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    const a = new Uint32Array(4);
    crypto.getRandomValues(a);
    return Array.from(a, (x) => x.toString(16)).join("");
  };
  $$("input[data-idempotency]").forEach((input) => { input.value = uid(); });

  // Galerie d'annonce : seules des URL internes (/media/…) sont acceptées
  $$("[data-gallery]").forEach((b) => b.addEventListener("click", () => {
    const main = $("#gallery-main"), src = b.dataset.gallery || "";
    if (main && src.startsWith("/media/")) main.src = src;
    $$("[data-gallery]").forEach((x) => x.classList.toggle("on", x === b));
  }));

  // Géolocalisation : uniquement sur clic, remplit les champs data-geo du même formulaire
  $$("[data-geolocate]").forEach((btn) => btn.addEventListener("click", () => {
    if (!navigator.geolocation) { window.alert("Géolocalisation indisponible sur cet appareil."); return; }
    const form = btn.closest("form") || document;
    btn.disabled = true;
    navigator.geolocation.getCurrentPosition((pos) => {
      const lat = $("[data-geo=lat]", form), lng = $("[data-geo=lng]", form);
      if (lat) lat.value = pos.coords.latitude.toFixed(6);
      if (lng) lng.value = pos.coords.longitude.toFixed(6);
      btn.disabled = false;
      btn.classList.add("on");
      btn.title = "Position utilisée";
    }, () => { btn.disabled = false; window.alert("Position non obtenue."); },
    { enableHighAccuracy: true, timeout: 10000 });
  }));

  // Marque → modèles proposés (liste de suggestions, la saisie reste libre)
  $$("[data-brand-select]").forEach((sel) => {
    const list = $("#model-list");
    if (!list) return;
    let models = {};
    try {
      const parsed = JSON.parse(list.dataset.models || "{}");
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) models = parsed;
    } catch (err) { models = {}; }
    const fill = () => {
      const opt = sel.options[sel.selectedIndex];
      const code = opt ? opt.dataset.code : "";
      const names = Object.prototype.hasOwnProperty.call(models, code) && Array.isArray(models[code]) ? models[code] : [];
      list.replaceChildren(...names.filter((m) => typeof m === "string").map((m) => {
        const o = document.createElement("option");
        o.value = m;
        return o;
      }));
    };
    sel.addEventListener("change", fill);
    fill();
  });

  // Compatibilités de pièce : ajout de lignes (50 au plus, comme côté serveur)
  const addCompat = $("[data-add-compat]");
  if (addCompat) addCompat.addEventListener("click", () => {
    const body = $("[data-compat] tbody"), counter = $("[data-compat-rows]");
    if (!body || !counter || !body.lastElementChild) return;
    const n = parseInt(counter.value, 10) || 0;
    if (n >= 50) return;
    const row = body.lastElementChild.cloneNode(true);
    $$("input, select", row).forEach((el) => {
      el.name = el.name.replace(/^compat_\d+_/, `compat_${n}_`);
      if (el.tagName === "SELECT") el.selectedIndex = 0; else el.value = "";
    });
    body.appendChild(row);
    counter.value = String(n + 1);
  });

  // Photos : ordre par glisser-déposer
  $$("[data-sortable]").forEach((box) => {
    const form = box.closest("form"), order = form && $("[data-order]", form);
    let dragged = null;
    const save = () => { if (order) order.value = $$(".thumb", box).map((x) => x.dataset.key).join(","); };
    $$(".thumb", box).forEach((t) => {
      t.draggable = true;
      t.addEventListener("dragstart", () => { dragged = t; t.classList.add("dragging"); });
      t.addEventListener("dragend", () => { t.classList.remove("dragging"); dragged = null; save(); });
      t.addEventListener("dragover", (e) => {
        e.preventDefault();
        if (!dragged || dragged === t) return;
        const r = t.getBoundingClientRect();
        box.insertBefore(dragged, e.clientX < r.left + r.width / 2 ? t : t.nextSibling);
      });
    });
  });

  // Demande : champs propres au type choisi
  $$("[data-request-type]").forEach((sel) => {
    const apply = () => $$("[data-for]").forEach((el) => {
      el.classList.toggle("hidden", !el.dataset.for.split(" ").includes(sel.value));
    });
    sel.addEventListener("change", apply);
    apply();
  });

  // Comptabilité : catégories selon la nature de l'opération
  $$("[data-kind-select]").forEach((sel) => {
    const form = sel.closest("form"), cat = form && $("[name=category]", form);
    if (!cat) return;
    const apply = () => {
      $$("optgroup", cat).forEach((g) => { const off = g.dataset.kind !== sel.value; g.hidden = off; g.disabled = off; });
      const cur = cat.selectedOptions[0];
      if (cur && cur.parentElement && cur.parentElement.disabled) cat.value = "";
    };
    sel.addEventListener("change", apply);
    apply();
  });

  // Conversations : affichage du dernier message
  const chat = $("#chat");
  if (chat) chat.scrollTop = chat.scrollHeight;
})();
