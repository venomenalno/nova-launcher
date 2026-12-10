/* NOVA Launcher — front-end extension, injected by launcher/web_app.py after page load
   and also loaded from index.html as a belt-and-braces copy (guarded by __novaExt).
   1) Modrinth watchdog: a mods search can never hang on "Ищу..." forever.
   2) Legal disclaimer ONLY at the bottom of the Settings page scroll content
      and in the window status line — never inside the sidebar navigation
      (sidebar nav buttons carry the same data-page attributes as sections,
      so attribute selectors must not be used as hosts). */
(() => {
    'use strict';
    if (window.__novaExt) return;
    window.__novaExt = true;

    const DISCLAIMER =
        'NOVA Launcher — независимый лаунчер, не связанный с Mojang Studios или Microsoft. ' +
        'Minecraft является товарным знаком Mojang Synergies AB.';
    const MODRINTH_TIMEOUT_MS = 20000;

    // ------------------------------------------------ 1. Modrinth watchdog
    // Strict pass-through: only the "search_mods" call is wrapped, arguments
    // are never touched — the wrapper only adds a timeout so the UI cannot
    // hang forever on a dead bridge call.
    function wrapApi() {
        const api = window.pywebview && window.pywebview.api;
        if (!api) return false;
        const fn = api.search_mods;
        if (typeof fn === 'function' && !fn.__novaWrapped) {
            const wrapped = (...args) => new Promise((resolve, reject) => {
                const timer = setTimeout(() => reject(new Error(
                    'Modrinth не ответил за 20 секунд. Проверьте интернет и повторите поиск.')), MODRINTH_TIMEOUT_MS);
                Promise.resolve(fn.apply(api, args)).then(
                    (value) => { clearTimeout(timer); resolve(value); },
                    (error) => { clearTimeout(timer); reject(error); });
            });
            wrapped.__novaWrapped = true;
            api.search_mods = wrapped;
        }
        return true;
    }
    let tries = 0;
    (function waitApi() {
        if (!wrapApi() && tries++ < 60) setTimeout(waitApi, 250);
    })();

    // ------------------------------------------------ 2. legal disclaimer
    function addDisclaimer(host) {
        if (!host || host.querySelector(':scope > .nova-disclaimer')) return;
        const note = document.createElement('p');
        note.className = 'nova-disclaimer';
        note.textContent = DISCLAIMER;
        note.style.cssText = 'margin:24px 0 4px;padding-top:14px;border-top:1px solid rgba(255,255,255,.08);' +
            'font-size:12px;line-height:1.5;opacity:.65;text-align:center;';
        host.appendChild(note);
    }

    function addStatusDisclaimer() {
        const footer = document.querySelector('.sidebar-footer');
        if (!footer || footer.querySelector('.nova-disclaimer-status')) return;
        const note = document.createElement('div');
        note.className = 'nova-disclaimer nova-disclaimer-status';
        note.textContent = DISCLAIMER;
        note.style.cssText = 'margin:6px 0 0;font-size:8px;line-height:1.45;opacity:.55;text-align:left;';
        footer.appendChild(note);
    }

    let scheduled = false;
    function ensureDisclaimers() {
        scheduled = false;
        addDisclaimer(document.querySelector('#page-settings .page-container'));
        addStatusDisclaimer();
    }
    function schedule() {
        if (scheduled) return;
        scheduled = true;
        setTimeout(ensureDisclaimers, 300);
    }
    ensureDisclaimers();
    new MutationObserver(schedule).observe(document.documentElement, { childList: true, subtree: true });
})();
