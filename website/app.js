/* NOVA Launcher — landing site logic.
 *
 * Everything about releases lives in RELEASE_CONFIG below: to publish a new
 * version, update this block only — the HTML never needs to be touched.
 */

/* ===================================================================== */
/* ============================ RELEASE_CONFIG ========================= */
/* ===================================================================== */
const RELEASE_CONFIG = {
    // Current release shown on the page.
    version: "1.0.0",

    // "owner/name" of the GitHub repo used to build download links and
    // (optionally) to follow the latest published release.
    repo: "venomenalno/nova-launcher",

    // When true the page asks GitHub for the latest release and overrides
    // version + file links with it. Falls back to the static config above
    // when the API is unreachable.
    followLatest: true,

    // Per-platform downloads.
    //   url  — full direct link; when set, it is used as-is.
    //   file — release asset name; used to build
    //          https://github.com/<repo>/releases/download/v<version>/<file>.
    downloads: {
        windows: {
            label: "Windows",
            file: "NOVA-Launcher-Setup.exe",
            url: "",
            meta: "Windows 10 / 11 · x64",
        },
        linux: {
            label: "Linux",
            file: "NOVA-Launcher-linux-x64.tar.gz",
            url: "",
            meta: "x86_64 · tar.gz",
        },
        macos: {
            label: "macOS",
            file: "NOVA-Launcher-macos.zip",
            url: "",
            altFile: "NOVA-Launcher-macos.dmg", // shown as a secondary link
            meta: "Apple silicon / Intel · .app",
        },
    },
};
/* ===================================================================== */

(function () {
    "use strict";

    const GH_RELEASE_BASE = () =>
        `https://github.com/${RELEASE_CONFIG.repo}/releases/download/v${RELEASE_CONFIG.version}`;

    function linkFor(platform) {
        const cfg = RELEASE_CONFIG.downloads[platform];
        if (!cfg) return "";
        if (cfg.url) return cfg.url;
        if (RELEASE_CONFIG.repo && cfg.file) return `${GH_RELEASE_BASE()}/${cfg.file}`;
        return "#download"; // release not configured yet — stay on the page
    }

    /* ------------------------------------------------ platform detection */
    function detectPlatform() {
        const ua = navigator.userAgent || "";
        const uaPlatform =
            (navigator.userAgentData && navigator.userAgentData.platform) ||
            navigator.platform ||
            "";
        if (/Windows/i.test(ua) || /Win/i.test(uaPlatform)) return "windows";
        if (/Mac|iPhone|iPad/i.test(uaPlatform) || /Macintosh|Mac OS X/i.test(ua)) return "macos";
        if (/Linux|Android/i.test(ua) || /Linux/i.test(uaPlatform)) return "linux";
        return "windows"; // neutral default
    }

    /* ------------------------------------------------------------ render */
    const $ = (sel) => document.querySelector(sel);
    const $$ = (sel) => Array.from(document.querySelectorAll(sel));

    function setVersionBadges() {
        const ver = `v${RELEASE_CONFIG.version}`;
        $$(".plat-meta").forEach((el) => {
            const cfg = RELEASE_CONFIG.downloads[el.dataset.meta];
            if (cfg) el.textContent = `${cfg.meta} · ${ver}`;
        });
    }

    function applyPlatform(platform) {
        const cfg = RELEASE_CONFIG.downloads[platform];
        if (!cfg) return;
        const url = linkFor(platform);

        $$("#primary-download, #primary-download-2").forEach((btn, index) => {
            btn.href = url;
            btn.setAttribute("data-platform", platform);
            if (index === 0) {
                const label = $("#primary-download-label");
                if (label) label.textContent = `Скачать для ${cfg.label}`;
            } else {
                btn.textContent = `Скачать NOVA Launcher для ${cfg.label} v${RELEASE_CONFIG.version}`;
            }
        });

        $$(".download-primary-nav").forEach((btn) => {
            btn.href = url;
        });

        const note = $("#primary-download-note");
        if (note) {
            note.innerHTML =
                `Определена ваша система: <span class="detected">${cfg.label}</span> · ` +
                `версия <span class="detected">v${RELEASE_CONFIG.version}</span>`;
        }

        $$(".platform").forEach((card) => {
            card.href = linkFor(card.dataset.platform) || "#download";
            if (card.dataset.platform === platform) {
                card.classList.add("detected");
                if (!card.querySelector(".badge")) {
                    const badge = document.createElement("span");
                    badge.className = "badge";
                    badge.textContent = "Ваша система";
                    card.appendChild(badge);
                }
            }
        });

        const hint = $("#platform-hint");
        if (hint) {
            hint.innerHTML =
                `Текущая версия — <span class="ver">v${RELEASE_CONFIG.version}</span>.` +
                " Главная кнопка уже ведёт на сборку для вашей системы.";
        }

        // macOS secondary .dmg link
        const macCard = $('.platform[data-platform="macos"]');
        if (macCard && cfg.altFile && RELEASE_CONFIG.repo) {
            const alt = document.createElement("span");
            alt.className = "plat-btn";
            alt.style.fontSize = "12.5px";
            alt.textContent = `или .dmg`;
            alt.addEventListener("click", (event) => {
                event.preventDefault();
                event.stopPropagation();
                window.location.href = `${GH_RELEASE_BASE()}/${cfg.altFile}`;
            });
            macCard.appendChild(alt);
        }
    }

    /* ---------------------------------------------------- latest release */
    async function followLatest() {
        if (!RELEASE_CONFIG.followLatest || !RELEASE_CONFIG.repo) return;
        try {
            const response = await fetch(
                `https://api.github.com/repos/${RELEASE_CONFIG.repo}/releases/latest`,
                { headers: { Accept: "application/vnd.github+json" } },
            );
            if (!response.ok) return;
            const release = await response.json();
            if (!release || !release.tag_name) return;
            const version = String(release.tag_name).replace(/^v/i, "");
            if (!version) return;
            RELEASE_CONFIG.version = version;

            // Prefer real asset names from the release when available.
            const assets = Array.isArray(release.assets) ? release.assets : [];
            const suffixes = { windows: ".exe", linux: ".tar.gz", macos: ".zip" };
            Object.keys(RELEASE_CONFIG.downloads).forEach((platform) => {
                const cfg = RELEASE_CONFIG.downloads[platform];
                const suffix = suffixes[platform];
                const match = assets.find(
                    (asset) => suffix && (asset.name || "").toLowerCase().endsWith(suffix),
                );
                if (match && match.browser_download_url) cfg.url = match.browser_download_url;
            });
        } catch (error) {
            /* offline / rate limited — static config stays in effect */
        }
    }

    /* ------------------------------------------------------------ init */
    function init() {
        const year = $("#year");
        if (year) year.textContent = String(new Date().getFullYear());

        applyPlatform(detectPlatform());
        setVersionBadges();

        followLatest().then(() => {
            applyPlatform(detectPlatform());
            setVersionBadges();
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
