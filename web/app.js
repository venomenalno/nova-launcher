/* ==========================================================================
   NOVA Launcher — WebView front-end (pywebview / Edge WebView2)
   Aurora Midnight theme.  All data comes from window.pywebview.api.
   ========================================================================== */
(() => {
    'use strict';

    const PAGE_SIZE_VERSIONS = 40;
    const PAGE_SIZE_SKINS = 24;
    const CORE_LABELS = {
        vanilla: 'Vanilla', fabric: 'Fabric', forge: 'Forge', paper: 'Paper',
        purpur: 'Purpur', spigot: 'Spigot', neoforge: 'NeoForge', quilt: 'Quilt',
    };
    const SKIN_PLUGIN_CORES = ['paper', 'purpur', 'spigot'];
    const UNIFIED_LOADERS = ['vanilla', 'fabric', 'forge', 'neoforge', 'quilt', 'optifine', 'forgeoptifine', 'fabricoptifine'];
    const UNIFIED_NAMES = { vanilla: 'Vanilla', fabric: 'Fabric', forge: 'Forge', neoforge: 'NeoForge', quilt: 'Quilt', optifine: 'OptiFine', forgeoptifine: 'Forge + OptiFine', fabricoptifine: 'Fabric + OptiFine' };
    const COMBINED_BASE = { forgeoptifine: 'forge', fabricoptifine: 'fabric' };
    let combinedSupport = null;
    let combinedSupportRequested = false;
    const baseLoader = (loader) => COMBINED_BASE[String(loader || '').toLowerCase()] || String(loader || '').toLowerCase();

    const $ = (selector, root = document) => root.querySelector(selector);
    const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

    const state = {
        ready: false,
        page: 'home',
        collapsed: false,
        sidebarPreference: false,
        sidebarManualOverride: false,
        busy: false,
        gameRunning: false,
        task: '',
        cancellable: false,
        cancelHoldUntil: 0,
        lastEventId: 0,
        account: { nickname: 'Player', history: [], bound: [], avatar: '' },
        profile: null,
        profiles: [],
        builds: [],
        versions: [],
        favorites: [],
        filter: 'Релизы',
        showSnapshots: true,
        versionQuery: '',
        versionOffset: 0,
        versionLoader: 'all',
        versionEra: 'all',
        buildQuery: '',
        activeBuildId: '',
        wallpaperBuildId: '',
        wallpaperSource: '',
        buildsRequestId: 0,
        syncRequestId: 0,
        profileRequestId: 0,
        system: null,
        settings: {},
        friends: {
            configured: false,
            friends: [],
            requests: [],
            search: [],
            error: '',
            search_error: '',
            code: '',
            nickname: '',
            refreshing: false,
        },
        server: null,
        serverVersions: [],
        serverSignature: '',
        friendsSignature: '',
        skinCategories: [],
        skinCategory: 'Все',
        skinQuery: '',
        skinOffset: 0,
        skinTotal: 0,
        skinCatalogTotal: 0,
        skinItems: [],
        skinCache: new Map(),
        skinFavItems: [],
        currentSkin: null,
        appliedSkin: null,
        skinsLoaded: false,
        loaderBusy: false,
        mods: { mode: 'search', query: '', loader: 'fabric', gv: '', items: [], total: 0, offset: 0, installed: [], directory: '', loaded: false, busy: false, error: '', icons: {}, installedFiles: [], contentType: 'mod', category: 'all', engine: 'all', contextKey: '', requestId: 0, installedRequestId: 0, summary: null, packTarget: '', compat: null, compatKey: '', compatBusy: false, installing: null },
        downloads: [],
        activeDownload: null,
        downloadsSignature: '',
        theme: null,
        language: 'ru',
        friendHeads: {},
        chat: { selected: '', dialogs: [], unread: {}, unreadTotal: 0, lastMsg: {}, messages: {}, loaded: false, busy: false },
        seenRequestIds: null,
        seenMessageIds: null,
    };

    // ------------------------------------------------------------------ utils

    const escapeHtml = (value) =>
        String(value ?? '').replace(/[&<>"']/g, (ch) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        }[ch]));

    const ramText = (mb) => {
        const value = Number(mb) || 0;
        const gb = value / 1024;
        return `${Number.isInteger(gb) ? gb : gb.toFixed(1)} ГБ (${value} МБ)`;
    };

    const loaderLabel = (loader) => ({
        vanilla: 'VANILLA',
        fabric: 'FABRIC',
        forge: 'FORGE',
        quilt: 'QUILT',
        neoforge: 'NEOFORGE',
    }[String(loader || '').toLowerCase()] || String(loader || '').toUpperCase() || 'CUSTOM');

    const loaderBadge = (loader) => ({
        vanilla: 'badge-vanilla',
        fabric: 'badge-fabric',
        forge: 'badge-forge',
    }[baseLoader(loader)] || 'badge-vanilla');

    const iconClass = (loader) => ({
        vanilla: 'icon-vanilla',
        fabric: 'icon-fabric',
        forge: 'icon-forge',
        neoforge: 'icon-neoforge',
        quilt: 'icon-quilt',
        optifine: 'icon-optifine',
    }[baseLoader(loader)] || 'icon-vanilla');

    const LOADER_SVG = {
        vanilla: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.6 20.6 7.2 12 11.8 3.4 7.2z"/><path d="M12.9 12.6 21.3 8.1v8.3l-8.4 4.5z" fill-opacity=".62"/><path d="M11.1 12.6 2.7 8.1v8.3l8.4 4.5z" fill-opacity=".82"/></svg>',
        fabric: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="4.4" y="2.8" width="15.2" height="4.4" rx="2.2"/><rect x="5.8" y="6.2" width="12.4" height="11.6"/><rect x="4.4" y="16.8" width="15.2" height="4.4" rx="2.2"/><rect x="8.2" y="9.2" width="7.6" height="1.4" rx=".7" fill="#1c1c21"/><rect x="8.2" y="12.2" width="5.4" height="1.4" rx=".7" fill="#1c1c21"/></svg>',
        forge: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M2.2 8.4h15.2c1.7 0 3.2-.45 4.4-1.3v2.6c0 2.2-1.7 3.6-4.2 3.6h-3.4v2.2h4.4v4.6H5.4v-4.6h4.4v-2.2H7.4c-2.6 0-4.5-1.3-5.2-3.5z"/></svg>',
        neoforge: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="12" cy="12" r="6.6"/><g><rect x="10.5" y="1.4" width="3" height="4.6" rx="1"/><rect x="10.5" y="1.4" width="3" height="4.6" rx="1" transform="rotate(45 12 12)"/><rect x="10.5" y="1.4" width="3" height="4.6" rx="1" transform="rotate(90 12 12)"/><rect x="10.5" y="1.4" width="3" height="4.6" rx="1" transform="rotate(135 12 12)"/><rect x="10.5" y="1.4" width="3" height="4.6" rx="1" transform="rotate(180 12 12)"/><rect x="10.5" y="1.4" width="3" height="4.6" rx="1" transform="rotate(225 12 12)"/><rect x="10.5" y="1.4" width="3" height="4.6" rx="1" transform="rotate(270 12 12)"/><rect x="10.5" y="1.4" width="3" height="4.6" rx="1" transform="rotate(315 12 12)"/></g><circle cx="12" cy="12" r="2.9" fill="#1c1c21"/></svg>',
        quilt: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M20.4 3.6c-4.2-.9-9.1.3-12.2 3.4-2.6 2.6-3.6 6-3.1 9.3L3 18.4a.9.9 0 0 0 1.3 1.3l2.1-2.1c3.3.5 6.7-.5 9.3-3.1 3.1-3.1 4.3-8 3.4-12.2z"/><path d="M7.4 16.6 16.6 7.4M10.6 13.4l3.2.2M13 11h3" fill="none" stroke="#1c1c21" stroke-width="1.4" stroke-linecap="round"/></svg>',
        optifine: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="10.4" cy="10.4" r="7.6"/><circle cx="10.4" cy="10.4" r="3.9" fill="#1c1c21"/><rect x="15.3" y="16.4" width="3.4" height="8.4" rx="1.7" transform="rotate(-45 17 20.6)"/></svg>',
    };
    const loaderIconSvg = (loader) => LOADER_SVG[baseLoader(loader)] || LOADER_SVG.vanilla;

    const splitKey = (key) => {
        const index = String(key).indexOf(':');
        return index < 0 ? [String(key), ''] : [String(key).slice(0, index), String(key).slice(index + 1)];
    };

    function api() {
        const bridge = window.pywebview;
        if (!bridge || !bridge.api) throw new Error('Python API ещё не готов');
        return bridge.api;
    }

    // pywebview first injects `window.pywebview.api` as an EMPTY object and only
    // later fills it with Python methods (_createApi + pywebviewready). Calling
    // a method inside that window crashed the whole boot with
    // "api(...)[method] is not a function", so every call waits for its method.
    const API_WAIT_MS = 15000;

    function hasMethod(method) {
        const bridge = window.pywebview;
        return !!(bridge && bridge.api && typeof bridge.api[method] === 'function');
    }

    async function call(method, ...args) {
        const started = Date.now();
        while (!hasMethod(method)) {
            if (Date.now() - started >= API_WAIT_MS) {
                throw new Error(`Python API не предоставляет метод «${method}»`);
            }
            await new Promise((resolve) => setTimeout(resolve, 50));
        }
        return api()[method](...args);
    }

    async function requestProfileChange(method, ...args) {
        const requestId = ++state.profileRequestId;
        const result = await call(method, ...args);
        if (requestId !== state.profileRequestId) return null;
        return result;
    }

    // A bridge call must never hang forever: search results or an explicit
    // error always arrive, so the UI cannot stay on "Ищу…".
    function withTimeout(promise, ms, message) {
        return new Promise((resolve, reject) => {
            const timer = setTimeout(() => reject(new Error(message)), ms);
            Promise.resolve(promise).then(
                (value) => { clearTimeout(timer); resolve(value); },
                (error) => { clearTimeout(timer); reject(error); });
        });
    }

    // ------------------------------------------------- skin 3D (skinview3d)

    let skinViewer = null;
    let skinViewerResizeBound = false;
    let skinViewerResizeObserver = null;

    function ensureSkinViewer() {
        if (skinViewer) return skinViewer;
        const container = $('#skin-viewer');
        if (!container || !window.skinview3d) return null;
        const width = Math.round(container.clientWidth);
        const height = Math.round(container.clientHeight);
        // The skins page starts hidden: a 0×0 WebGL canvas cannot be sized
        // correctly, so wait until the tab is actually visible.
        if (width < 2 || height < 2) return null;
        let canvas = container.querySelector('canvas');
        if (!canvas) {
            canvas = document.createElement('canvas');
            container.appendChild(canvas);
        }
        try {
            // skinview3d v3 uses `canvas`, not `domElement`.
            skinViewer = new window.skinview3d.SkinViewer({
                canvas,
                width,
                height,
                zoom: 0.9,
                renderPaused: false,
            });
        } catch (error) {
            console.error('skinview3d init failed:', error);
            skinViewer = null;
            return null;
        }
        skinViewer.controls.enableRotate = true;
        skinViewer.controls.enableZoom = false;
        skinViewer.controls.enablePan = false;
        skinViewer.autoRotate = false;
        skinViewer.renderPaused = false;
        // No colored/panorama backdrop and no tint: the canvas must stay
        // fully transparent so the skin texture renders as-is.
        try {
            skinViewer.background = null;
            skinViewer.renderer.setClearColor(0x000000, 0);
        } catch (error) { /* older skinview3d builds */ }
        if (!skinViewerResizeBound) {
            window.addEventListener('resize', syncSkinViewerSize, { passive: true });
            skinViewerResizeBound = true;
        }
        if (typeof window.ResizeObserver === 'function') {
            if (skinViewerResizeObserver) skinViewerResizeObserver.disconnect();
            skinViewerResizeObserver = new window.ResizeObserver(() => syncSkinViewerSize());
            skinViewerResizeObserver.observe(container);
        }
        return skinViewer;
    }

    function syncSkinViewerSize() {
        const wrap = $('#skin-viewer');
        if (!skinViewer || !wrap) return;
        const width = Math.round(wrap.clientWidth);
        const height = Math.round(wrap.clientHeight);
        if (width < 2 || height < 2) return;
        if (skinViewer.width === width && skinViewer.height === height) return;
        try {
            skinViewer.setSize(width, height);
        } catch (error) {
            console.error('skinview3d resize failed:', error);
        }
    }

    function destroySkinViewer() {
        if (skinViewerResizeObserver) {
            skinViewerResizeObserver.disconnect();
            skinViewerResizeObserver = null;
        }
        if (skinViewer) {
            try {
                skinViewer.dispose();
            } catch (error) { /* ignore */ }
            skinViewer = null;
        }
    }

    function rotateSkinViewer(delta) {
        const viewer = ensureSkinViewer();
        if (!viewer) return;
        viewer.autoRotate = false;
        $('#btn-skin-autorotate').classList.remove('active');
        viewer.playerObject.rotation.y += delta;
    }

    function toggleSkinAutoRotate() {
        const viewer = ensureSkinViewer();
        if (!viewer) return;
        viewer.autoRotate = !viewer.autoRotate;
        $('#btn-skin-autorotate').classList.toggle('active', viewer.autoRotate);
    }


    // ------------------------------------------------------------------- boot

    function boot() {
        if (state.ready) return;
        if (!window.pywebview || !window.pywebview.api) {
            // pywebview injects the API after the document is created; retry
            // until it is available (pywebviewready may fire before our script).
            window.setTimeout(boot, 120);
            return;
        }
        // Bind first: the bootstrap may take seconds (avatar/network) and the
        // user must be able to click around immediately without dead buttons.
        bindEvents();
        call('bootstrap')
            .then((data) => {
                applyBootstrap(data);
                state.ready = true;
                startPolling();
                startFriendsPolling();
                if (state.page === 'skins') onSkinsShow();
            })
            .catch((error) => {
                console.error(error);
                showFatal(error);
            });
    }

    function showFatal(error) {
        const overlay = $('#loader-overlay');
        if (!overlay) return;
        overlay.style.display = 'flex';
        $('#loader-title').textContent = 'Не удалось запустить интерфейс';
        $('#loader-message').textContent = String(error && error.message ? error.message : error);
        $('#loader-progress').style.display = 'none';
        $('#loader-percent').textContent = '';
    }

    function applyBootstrap(data) {
        state.account = data.account || state.account;
        state.profile = data.profile;
        state.activeBuildId = data.active_build_id || '';
        state.profiles = data.profiles || [];
        state.versions = data.versions || [];
        state.favorites = data.version_favorites || [];
        state.filter = data.version_filter || 'Релизы';
        state.showSnapshots = Boolean((data.settings || {}).show_snapshots);
        state.system = data.system || {};
        state.settings = data.settings || {};
        state.friends = Object.assign(state.friends, data.friends || {});
        state.server = data.server || {};
        state.serverVersions = data.server_versions || [];
        state.skinCategories = data.skin_categories || [];
        state.skinCatalogTotal = data.skin_catalog_count || 0;
        state.skinFavItems = [];
        state.appliedSkin = data.applied_skin || null;
        state.theme = data.theme || null;
        applyTheme(state.theme);
        state.language = (state.settings.language || 'ru').toLowerCase();
        if (window.I18N) window.I18N.set(state.language);
        fillLanguageControls();

        const saved = window.localStorage.getItem('nova.sidebar');
        state.sidebarPreference = saved === '1';
        syncResponsiveSidebar();

        renderAccount();
        renderSidebar();
        renderHome();
        renderVersions();
        renderSettings();
        renderFriends();
        renderServerOptions();
        renderServer(state.server);
        renderSkinCategories();
        renderSidebarFriends();
        loadFriendHeads();
        if (state.appliedSkin) {
            state.currentSkin = state.appliedSkin;
            state.skinCache.set(state.appliedSkin.id, state.appliedSkin);
            renderSkinPreview();
        }
        applyStatus(data.status || {});
        navigate('home', true);
        requestAnimationFrame(updateNavIndicator);
        window.setTimeout(updateNavIndicator, 80);
        window.setTimeout(updateNavIndicator, 480);
        window.setTimeout(updateNavIndicator, 900);
    }

    // ---------------------------------------------------------------- events

    function bindEvents() {
        try {
        $$('.nav-btn').forEach((button) => {
            button.addEventListener('click', () => navigate(button.dataset.page));
        });

        const nav = $('.bubble-nav');
        if (nav) {
            nav.addEventListener('mouseover', (event) => {
                const button = event.target.closest('.nav-btn');
                if (button) showNavBubble(button);
            });
            nav.addEventListener('mouseleave', hideNavBubble);
        }

        const profileBubble = $('#profile-bubble');
        const profilePopover = $('#profile-popover');
        if (profileBubble && profilePopover) {
            profileBubble.addEventListener('click', () => toggleProfileMenu());
            profileBubble.addEventListener('keydown', (event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    toggleProfileMenu();
                }
            });
            profilePopover.addEventListener('click', onProfileMenuClick);
            document.addEventListener('click', (event) => {
                if (!event.target.closest('#sidebar-profile-wrap') && !event.target.closest('#profile-popover')) closeProfileMenu();
            });
            window.addEventListener('resize', placeProfilePopover);
            document.addEventListener('keydown', (event) => {
                if (event.key === 'Escape') closeProfileMenu();
            });
        }

        const profileChip = $('#profile-chip');
        const profileMenu = $('#profile-menu');
        if (profileChip && profileMenu) {
            profileChip.addEventListener('click', () => toggleProfileMenu());
            profileChip.addEventListener('keydown', (event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    toggleProfileMenu();
                }
            });
            profileMenu.addEventListener('click', onProfileMenuClick);
            document.addEventListener('click', (event) => {
                if (!event.target.closest('.profile-menu-wrap')) closeProfileMenu();
            });
        }

        document.addEventListener('click', (event) => {
            const pageLink = event.target.closest('[data-page-link]');
            if (pageLink) navigate(pageLink.dataset.pageLink);
        });

        const sidebarFriends = $('#sidebar-friends');
        if (sidebarFriends) {
            sidebarFriends.addEventListener('click', (event) => {
                const link = event.target.closest('[data-page-link]');
                if (!link) return;
                const friendRow = event.target.closest('[data-friend-id]');
                if (friendRow) {
                    // Use the canonical pair key the bridge publishes; the raw
                    // friend id would point at a different thread for the peer.
                    const dialog = (state.chat.dialogs || []).find(
                        (item) => item.friend_id === friendRow.dataset.friendId
                    );
                    state.chat.selected = dialog ? dialog.key : `dm:${friendRow.dataset.friendId}`;
                    state.chat.loaded = false;
                }
                navigate(link.dataset.pageLink);
            });
        }

        document.addEventListener('click', (event) => {
            if (event.target.closest('#btn-security-login')) openLoginModal();
            else if (event.target.closest('#btn-security-create')) openCreateAccountModal();
            else if (event.target.closest('#btn-security-link')) openLinkAccountModal();
        });

        $('#btn-chat-send').addEventListener('click', sendChatMessage);
        $('#chat-input').addEventListener('keydown', (event) => {
            if (event.key === 'Enter') sendChatMessage();
        });
        $('#chat-dialog-list').addEventListener('click', (event) => {
            const dialog = event.target.closest('[data-conversation]');
            if (dialog && dialog.dataset.conversation !== state.chat.selected) {
                state.chat.selected = dialog.dataset.conversation;
                openChatConversation();
            }
        });
        $('#btn-chat-sql').addEventListener('click', () => {
            call('open_chat_sql').then((res) => {
                if (!res.ok) toast(res.message || 'Не удалось открыть SQL-файл', 'error');
            });
        });

        // Delegated so a re-render of the brand bubble can never detach the
        // only handler for the collapse button.
        document.addEventListener('click', (event) => {
            if (event.target.closest('#sidebar-toggle')) toggleSidebar();
        }, true);

        window.addEventListener('resize', () => {
            // A resize must not undo an explicit choice: clearing the override
            // here made the button look dead (the rail snapped back collapsed).
            syncResponsiveSidebar();
        });
        window.addEventListener('pywebviewready', () => { if (!state.ready) boot(); });

        const buildWidget = $('#sidebar-build-widget');
        if (buildWidget) buildWidget.addEventListener('click', () => navigate('home'));
        $('#play-button').addEventListener('click', onPlay);
        $('#btn-change-version').addEventListener('click', () => navigate('versions'));

        // Сборки: создание и поиск
        $('#btn-create-build').addEventListener('click', openCreateBuildDialog);
        if ($('#build-create-card')) $('#build-create-card').addEventListener('click', openCreateBuildDialog);
        const diskChip = $('#disk-chip');
        if (diskChip) {
            diskChip.setAttribute('role', 'button');
            diskChip.setAttribute('tabindex', '0');
            diskChip.setAttribute('aria-haspopup', 'true');
            diskChip.setAttribute('aria-expanded', 'false');
        }
        // Delegated on document so the chip keeps working even if the header
        // is re-rendered or the button appears after the initial wiring.
        document.addEventListener('click', (event) => {
            const target = event.target;
            if (!target || !target.closest) return;
            if (target.closest('#disk-chip')) {
                toggleDiskMenu(event);
                return;
            }
            if (target.closest('#disk-popover [data-disk]')) {
                onDiskMenuClick(event);
                return;
            }
            if (!target.closest('.disk-chip-wrap')) closeDiskMenu();
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') closeDiskMenu();
            const onChip = event.target && event.target.closest ? event.target.closest('#disk-chip') : null;
            if (onChip && (event.key === 'Enter' || event.key === ' ')) {
                event.preventDefault();
                toggleDiskMenu(event);
            }
        });
        if ($('#btn-change-disk')) $('#btn-change-disk').addEventListener('click', openDiskPickerDialog);
        $('#build-search').addEventListener('input', onBuildSearch);
        if ($('#btn-popular-builds')) $('#btn-popular-builds').addEventListener('click', scrollToBuilds);
        if ($('#home-popular-builds')) $('#home-popular-builds').addEventListener('click', (event) => {
            const card = event.target.closest('[data-build-id]');
            if (card) selectBuild(card.dataset.buildId);
        });

        for (const grid of $$('.builds-grid')) {
            grid.addEventListener('click', onBuildsGridClick);
            grid.addEventListener('contextmenu', onBuildsGridContextMenu);
        }

        // Пересобираем раздачу сборок по рейлам при пересечении порогов компоновки.
        for (const query of ['(min-width: 1381px)', '(min-width: 1101px)']) {
            window.matchMedia(query).addEventListener('change', () => {
                renderBuildsGrid(state.builds, state.activeBuildId);
            });
        }

        // Быстрые параметры (делегирование)
        document.addEventListener('click', (event) => {
            const btn = event.target.closest('[data-action]');
            if (!btn) return;
            const action = btn.dataset.action;
            const buildId = state.activeBuildId || '';
            if (action === 'open-build-dir') openBuildDir(buildId);
            else if (action === 'open-mods-dir') openBuildMods(buildId);
            else if (action === 'change-skin') openChangeSkin();
            else if (action === 'open-settings') navigate('settings');
        });

        $('#btn-refresh-versions').addEventListener('click', refreshVersions);
        $('#version-search').addEventListener('input', onVersionSearch);
        $('#snapshots-toggle').addEventListener('change', onSnapshotsToggle);
        $('#versions-loader-filter').addEventListener('click', onVersionFilterClick);
        $('#versions-era-filter').addEventListener('click', onVersionFilterClick);
        $('#versions-list').addEventListener('click', onVersionsClick);
        $('#version-favorites').addEventListener('click', onVersionsClick);
        $('#btn-versions-more').addEventListener('click', () => {
            state.versionOffset += PAGE_SIZE_VERSIONS;
            renderVersions();
        });

        $('#btn-refresh-friends').addEventListener('click', refreshFriends);
        $('#btn-setup-save').addEventListener('click', saveSupabase);
        $('#btn-setup-cancel').addEventListener('click', cancelSetup);
        $('#btn-setup-copy').addEventListener('click', () => copyText($('#setup-code').textContent, 'Код скопирован'));
        $('#btn-identity-copy').addEventListener('click', () => copyText($('#identity-code').textContent, 'Код скопирован'));
        $('#btn-open-sql').addEventListener('click', () => call('open_sql_file'));
        $('#btn-supabase-settings').addEventListener('click', () => showSetup(true));
        $('#btn-search-friend').addEventListener('click', searchFriends);
        $('#search-entry').addEventListener('keydown', (event) => {
            if (event.key === 'Enter') searchFriends();
        });
        $('#search-results').addEventListener('click', onSearchResultsClick);
        $('#requests-frame').addEventListener('click', onRequestsClick);
        $('#friends-frame').addEventListener('click', onFriendsClick);

        $('#server-core').addEventListener('change', onServerCoreChange);
        $('#server-version').addEventListener('change', onServerVersionChange);
        $('#server-ram-slider').addEventListener('input', (event) => {
            const mb = Math.round(Number(event.target.value) / 512) * 512;
            $('#server-ram-label').textContent = `${mb / 1024} ГБ`;
        });
        $('#server-ram-slider').addEventListener('change', (event) => {
            const mb = Math.max(1024, Math.round(Number(event.target.value) / 512) * 512);
            call('set_server_settings', '', '', mb, null);
        });
        $('#server-eula').addEventListener('change', (event) => {
            call('set_server_settings', '', '', 0, event.target.checked);
        });
        $('#server-view-slider').addEventListener('input', (event) => {
            const value = Math.max(5, Math.min(12, Number(event.target.value) || 7));
            $('#server-view-label').textContent = `${value} чанков`;
        });
        $('#server-view-slider').addEventListener('change', onServerViewChange);
        $('#server-tunnel-mode').addEventListener('click', onServerTunnelMode);
        const claimButton = $('#btn-playit-claim');
        if (claimButton) claimButton.addEventListener('click', onPlayitClaim);
        const copyLanButton = $('#btn-copy-lan');
        if (copyLanButton) copyLanButton.addEventListener('click', () => {
            const box = $('#lan-box');
            copyText(box ? (box.dataset.full || $('#lan-address').textContent) : '', 'Адрес скопирован');
        });
        $('#btn-cancel-task-home').addEventListener('click', onCancelTask);
        $('#btn-cancel-task-version').addEventListener('click', onCancelTask);
        $('#btn-server-action').addEventListener('click', onServerAction);
        if ($('#btn-server-tunnel')) $('#btn-server-tunnel').addEventListener('click', onServerTunnelRestart);
        if ($('#btn-refresh-server')) $('#btn-refresh-server').addEventListener('click', refreshServer);
        if ($('#btn-avatar-change')) $('#btn-avatar-change').addEventListener('click', openAvatarPicker);
        if ($('#btn-avatar-reset')) $('#btn-avatar-reset').addEventListener('click', onAvatarReset);
        if ($('#avatar-file-input')) $('#avatar-file-input').addEventListener('change', onAvatarFileChosen);
        $('#btn-copy-address').addEventListener('click', () => copyText($('#public-address').textContent, 'Адрес скопирован'));

        $('#btn-mods-search').addEventListener('click', () => searchMods(true));
        $('#mods-search').addEventListener('keydown', (event) => {
            if (event.key === 'Enter') searchMods(true);
        });
        $('#mods-mode').addEventListener('click', onModsMode);
        $('#mods-content-type').addEventListener('click', onModsContentType);
        $('#mods-categories').addEventListener('click', onModsCategory);
        if ($('#mods-engine-pills')) $('#mods-engine-pills').addEventListener('click', onModsEngine);
        if ($('#mods-cross-hint')) $('#mods-cross-hint').addEventListener('click', onModsCrossHint);
        if ($('#btn-skin-server-command')) {
            $('#btn-skin-server-command').addEventListener('click', onSkinServerCommand);
        }
        $('#mods-loader').addEventListener('change', () => {
            state.mods.loader = $('#mods-loader').value;
            if (state.mods.mode === 'search') searchMods(true);
        });
        $('#mods-game-version').addEventListener('change', () => {
            state.mods.gv = $('#mods-game-version').value;
            if (state.mods.mode === 'search') searchMods(true);
        });
        $('#mods-list').addEventListener('click', onModsClick);
        const packTarget = $('#mods-pack-target');
        if (packTarget) {
            packTarget.addEventListener('change', () => {
                state.mods.packTarget = packTarget.value;
            });
        }
        const installMissing = $('#btn-mods-install-missing');
        if (installMissing) installMissing.addEventListener('click', installMissingDeps);
        $('#btn-mods-more').addEventListener('click', () => {
            state.mods.offset += 20;
            if (state.mods.mode === 'search') searchMods(false);
            else loadInstalledMods();
        });
        $('#btn-mods-folder').addEventListener('click', () => call('open_mods', state.mods.contentType));

        $('#theme-switch').addEventListener('click', onThemeSwitch);
        const languageSwitch = $('#language-switch');
        if (languageSwitch) languageSwitch.addEventListener('click', onLanguageSwitch);
        const accentPresets = $('#accent-presets');
        if (accentPresets) accentPresets.addEventListener('click', onAccentPreset);
        const accentHue = $('#accent-hue');
        if (accentHue) accentHue.addEventListener('input', onAccentHue);
        const accentColor = $('#accent-color');
        if (accentColor) accentColor.addEventListener('input', (event) => setAccent(event.target.value, true));
        if ($('#btn-create-build-compact')) $('#btn-create-build-compact').addEventListener('click', openCreateBuildDialog);
        const colorInputs = {
            'theme-c-grad': 'gradient_top',
            'theme-c-bg': 'background',
            'theme-c-accent': 'accent',
            'theme-c-sidebar': 'sidebar_bg',
        };
        let themeColorTimer = null;
        Object.entries(colorInputs).forEach(([id, key]) => {
            document.getElementById(id).addEventListener('input', (event) => {
                if (!state.theme) state.theme = { name: 'custom', colors: {} };
                state.theme.name = 'custom';
                state.theme.palette = '';
                state.theme.colors = Object.assign({ gradient_top: '#0b0b0d', background: '#0b0b0d', accent: '#ffffff' }, themeColors(state.theme), { [key]: event.target.value });
                applyTheme(state.theme);
                if (key === 'accent') updatePaletteControls();
                $('#custom-theme-row').style.display = 'flex';
                $$('#theme-switch .seg-btn').forEach((item) => {
                    item.classList.toggle('active', item.dataset.theme === 'custom');
                    item.setAttribute('aria-checked', String(item.dataset.theme === 'custom'));
                });
                if (themeColorTimer) window.clearTimeout(themeColorTimer);
                themeColorTimer = window.setTimeout(() => {
                    call('set_theme', 'custom', state.theme.colors);
                }, 350);
            });
        });
        $('#btn-theme-reset').addEventListener('click', async () => {
            const result = await call('set_theme', 'dark', { gradient_top: '#0b0b0d', background: '#0b0b0d', accent: '#ffffff', sidebar_bg: '#0f0f11' }, '');
            if (result.ok) {
                state.theme = result.theme;
                applyTheme(state.theme);
                fillThemeControls();
            }
        });

        $('#btn-skins-search').addEventListener('click', searchSkins);
        $('#skins-search').addEventListener('keydown', (event) => {
            if (event.key === 'Enter') searchSkins();
        });
        $('#category-pills').addEventListener('click', onCategoryClick);
        $('#skins-grid').addEventListener('click', onSkinsClick);
        $('#skins-favorites').addEventListener('click', onSkinsClick);
        $('#btn-upload-skin').addEventListener('click', uploadSkin);
        $('#btn-rotate-left').addEventListener('click', () => rotateSkinViewer(-0.35));
        $('#btn-rotate-right').addEventListener('click', () => rotateSkinViewer(0.35));
        $('#btn-skin-autorotate').addEventListener('click', toggleSkinAutoRotate);
        $$('.seg-btn[data-model]').forEach((button) => {
            button.addEventListener('click', () => onModelChange(button.dataset.model));
        });
        $('#btn-apply-skin').addEventListener('click', applySkin);

        $('#ram-slider').addEventListener('input', (event) => {
            const mb = Math.max(1024, Math.round(Number(event.target.value) / 512) * 512);
            $('#ram-value').textContent = ramText(mb);
        });
        $('#ram-slider').addEventListener('change', async (event) => {
            const mb = Math.max(1024, Math.round(Number(event.target.value) / 512) * 512);
            const result = await call('set_ram', mb);
            if (result.ok) {
                state.system = result.system;
                renderHome();
                renderSettings();
            }
        });
        $('#btn-browse-path').addEventListener('click', async () => {
            const result = await call('browse_game_dir');
            if (result.ok) $('#path-input').value = result.path;
        });
        $('#btn-apply-path').addEventListener('click', applyGameDir);
        $('#btn-reset-path').addEventListener('click', async () => {
            const result = await call('reset_game_dir');
            if (result.ok) {
                $('#path-input').value = result.path;
                applySystemResult(result);
                toast('Папка игры сброшена', 'success');
            } else if (result.message) {
                toast(result.message, 'error');
            }
        });
        $('#btn-check-java').addEventListener('click', onCheckJava);
        $('#setting-minimize').addEventListener('change', (event) => {
            call('set_setting', 'minimize_on_launch', event.target.checked);
        });
        $('#setting-skins').addEventListener('change', (event) => {
            call('set_setting', 'skins_enabled', event.target.checked);
        });

        document.addEventListener('click', onGlobalAction);

        $('#modal-close').addEventListener('click', closeModal);
        $('#modal-overlay').addEventListener('click', (event) => {
            if (event.target === $('#modal-overlay')) closeModal();
        });
        $('#modal-footer').addEventListener('click', (event) => {
            const button = event.target.closest('[data-modal]');
            if (!button) return;
            if (button.dataset.modal === 'ok') resolveModal(true);
            else resolveModal(false);
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') {
                closeProfileMenu();
                if ($('#modal-overlay').style.display !== 'none') resolveModal(false);
            }
            if (event.ctrlKey && event.key.toLowerCase() === 'r') {
                event.preventDefault();
                refreshVersions();
            }
        });
        } catch (e) {
            window.__bindErr = String(e.stack || e);
        }
    }

    // ------------------------------------------------------------- navigation

    function navigate(page, silent = false) {
        if (!['home', 'friends', 'server', 'chat', 'skins', 'mods', 'versions', 'settings'].includes(page)) return;
        state.page = page;
        $$('.page').forEach((section) => {
            section.classList.toggle('active', section.dataset.page === page);
        });
        $$('.nav-btn').forEach((button) => {
            button.setAttribute('aria-selected', String(button.dataset.page === page));
        });
        const active = $('.nav-btn[aria-selected="true"]');
        if (active) placeNavIndicator(active);
        if (silent) return;
        if (page === 'versions') renderVersions();
        if (page === 'settings') renderSettings();
        if (page === 'friends') {
            renderFriends();
            refreshFriends();
        }
        if (page === 'server') {
            renderServerOptions();
            renderServer(state.server);
            refreshServer();
        }
        if (page === 'skins') onSkinsShow();
        if (page === 'mods') onModsShow();
        if (page === 'chat') onChatShow();
        if (page === 'home') renderHome();
    }

    function navGeometry(btn, nav, sidebar) {
        // Rows are 42px + 4px gap when expanded and 40px + 4px gap in the
        // 66px rail. The position comes from the index, never from live row
        // centers, so the indicator cannot drift sideways while resizing.
        const list = nav.querySelector('.nav-list');
        const index = $$('.nav-btn').indexOf(btn);
        const collapsed = sidebar.dataset.collapsed === 'true';
        if (index < 0 || !list) return null;
        const step = collapsed ? 44 : 46;
        const y = list.offsetTop + index * step + (collapsed ? 1 : 0);
        const w = collapsed ? 38 : nav.clientWidth - 12;
        const h = collapsed ? 38 : 42;
        const tx = collapsed ? -50 : 0;
        return { y, w, h, tx };
    }

    // The white capsule spans the whole nav list: its width is driven by CSS
    // (`left: 0; right: 0; width: auto`), so it stretches and shrinks with the
    // sidebar grid frame by frame. JS only moves it vertically, using the same
    // 0.24s cubic-bezier as #sidebar so both animations stay in sync.
    function placeNavIndicator(btn) {
        const indicator = $('#nav-indicator');
        const sidebar = $('#sidebar');
        if (!indicator || !sidebar || !btn) return;
        const index = $$('.nav-btn').indexOf(btn);
        if (index < 0) return;
        const collapsed = sidebar.dataset.collapsed === 'true';
        const step = collapsed ? 44 : 46;
        indicator.style.opacity = '1';
        // Collapsed: the capsule becomes a 38px circle centred on the icon.
        // CSS owns its width/transform there; JS only feeds the vertical
        // offset (+1px keeps the circle centred inside the 40px row).
        indicator.style.setProperty('--nav-y', `${index * step + (collapsed ? 1 : 0)}px`);
        if (collapsed) {
            indicator.style.width = '';
            indicator.style.height = '';
            indicator.style.transform = '';
        } else {
            indicator.style.width = '';
            indicator.style.height = '42px';
            indicator.style.transform = `translateY(${index * step}px)`;
        }
    }

    function hideNavIndicator() {
        const indicator = $('#nav-indicator');
        if (indicator) indicator.style.opacity = '0';
    }

    let bubbleTarget = null;

    function showNavBubble(btn) {
        const bubble = $('#nav-bubble');
        const nav = $('.bubble-nav');
        const sidebar = $('#sidebar');
        if (!bubble || !nav || !sidebar || !btn) return;
        // Активный пункт уже подсвечен белым кругом-индикатором — бабл не нужен.
        if (btn.matches('[aria-selected="true"]')) {
            hideNavBubble();
            return;
        }
        bubbleTarget = btn;
        const place = navGeometry(btn, nav, sidebar);
        if (!place) return;
        bubble.style.width = `${Math.round(place.w)}px`;
        bubble.style.height = `${Math.round(place.h)}px`;
        bubble.style.transform = `translate(${place.tx}%, ${Math.round(place.y)}px)`;
        bubble.style.opacity = '';
        bubble.classList.add('active');
    }

    function hideNavBubble() {
        const bubble = $('#nav-bubble');
        if (!bubble) return;
        bubbleTarget = null;
        bubble.classList.remove('active');
    }

    function updateNavIndicator() {
        const active = $('.nav-btn[aria-selected="true"]');
        if (!active) {
            hideNavIndicator();
            hideNavBubble();
            return;
        }
        placeNavIndicator(active);
    }

    function syncSidebarToggle() {
        const sidebar = $('#sidebar');
        const toggle = $('#sidebar-toggle');
        if (!sidebar || !toggle) return;
        const collapsed = sidebar.dataset.collapsed === 'true';
        const label = collapsed ? 'Развернуть боковую панель' : 'Свернуть боковую панель';
        toggle.setAttribute('aria-label', label);
        toggle.setAttribute('aria-expanded', String(!collapsed));
        toggle.title = collapsed ? 'Развернуть' : 'Свернуть';
    }

    function syncResponsiveSidebar() {
        const autoCollapse = innerWidth >= 1280 && innerWidth < 1800;
        state.collapsed = (autoCollapse && !state.sidebarManualOverride) || state.sidebarPreference;
        $('#sidebar').dataset.collapsed = state.collapsed ? 'true' : 'false';
        syncSidebarToggle();
        updateNavIndicator();
    }

    function toggleSidebar(force) {
        const sidebar = $('#sidebar');
        const collapsed = force === undefined
            ? sidebar.dataset.collapsed !== 'true'
            : Boolean(force);
        sidebar.dataset.collapsed = collapsed ? 'true' : 'false';
        state.collapsed = collapsed;
        state.sidebarPreference = collapsed;
        state.sidebarManualOverride = true;
        // Hide the floating hover bubble immediately: it must never freeze
        // mid-animation while the rail resizes.
        const bubbleNode = $('#nav-bubble');
        if (bubbleNode) bubbleNode.style.opacity = '0';
        hideNavBubble();
        try {
            window.localStorage.setItem('nova.sidebar', collapsed ? '1' : '0');
        } catch (error) { /* ignore */ }
        syncSidebarToggle();
        // Width is CSS-driven (`left: 0; right: 0`), so the capsule stretches
        // with the grid animation; only its vertical target is updated here.
        updateNavIndicator();
    }

    // ------------------------------------------------------------- sidebar/home

    function renderAccount() {
        const nickname = state.account.nickname || 'Player';
        $('#sidebar-name').textContent = nickname;
        $('#sidebar-mode').textContent = 'Оффлайн-аккаунт';
        const avatar = $('#sidebar-avatar');
        avatar.dataset.letter = (nickname || 'P').slice(0, 1).toUpperCase();
        const headSrc = state.account.avatar || 'vendor/steve_head.png';
        avatar.classList.add('has-image');
        avatar.style.backgroundImage = `url("${headSrc}")`;
        const heroHead = $('#hero-head');
        if (heroHead) heroHead.src = headSrc;
        const greeting = $('#greeting');
        if (greeting) greeting.textContent = `ПРИВЕТ, ${nickname.toUpperCase()}`;
        renderProfileMenu();
    }

    function renderProfileMenu() {
        const nameNode = $('#profile-menu-name');
        if (nameNode) nameNode.textContent = state.account.nickname || 'Player';
        const popoverAvatar = $('#popover-avatar');
        if (popoverAvatar) {
            popoverAvatar.style.backgroundImage = `url("${state.account.avatar || 'vendor/steve_head.png'}")`;
        }
        const sec = securityState();
        const linkState = $('#profile-link-state');
        if (linkState) {
            linkState.textContent = sec.linked
                ? `Привязан${sec.email ? `: ${sec.email}` : ''}`
                : 'Не привязан';
            linkState.classList.toggle('ok', Boolean(sec.linked));
        }
        const delHint = $('#profile-delete-hint');
        if (delHint) delHint.textContent = state.account.nickname || 'Player';
        const list = $('#profile-nickname-list');
        if (!list) return;
        const current = String(state.account.nickname || '').toLowerCase();
        const history = Array.from(new Set((state.account.history || []).map((name) => String(name).trim()).filter(Boolean)));
        list.innerHTML = history.length
            ? history.map((name) => {
                const active = name.toLowerCase() === current;
                return `<div class="profile-nickname-row${active ? ' active' : ''}">`
                    + `<button class="profile-nickname-item ${active ? 'active' : ''}" type="button" data-profile-nickname="${escapeHtml(name)}"><span>${escapeHtml(name)}</span>${active ? '<span class="profile-nickname-current">текущий</span>' : ''}</button>`
                    + `<button class="profile-nickname-remove" type="button" data-profile-remove="${escapeHtml(name)}" title="Удалить аккаунт ${escapeHtml(name)}" aria-label="Удалить аккаунт ${escapeHtml(name)}">${TRASH_SVG}</button>`
                    + '</div>';
            }).join('')
            : '<div class="profile-menu-empty">Пока нет сохранённых аккаунтов</div>';
    }

    // The popover lives at app level so no ancestor transform/filter can
    // capture its fixed positioning: it is anchored to the profile card in JS.
    function placeProfilePopover() {
        const menu = $('#profile-popover');
        const chip = $('#profile-bubble');
        if (!menu || !chip || menu.hidden) return;
        const sidebar = $('#sidebar');
        const collapsed = sidebar && sidebar.dataset.collapsed === 'true';
        const rect = chip.getBoundingClientRect();
        // A collapsed rail gets the icon-only mini popover, still opening upwards.
        menu.classList.toggle('compact', collapsed);
        const width = collapsed ? 52 : 224;
        const left = collapsed ? 12 : Math.max(12, Math.min(rect.left - 8, window.innerWidth - width - 12));
        menu.style.position = 'fixed';
        menu.style.width = `${width}px`;
        menu.style.left = `${left}px`;
        menu.style.right = 'auto';
        menu.style.bottom = `${collapsed ? 78 : Math.max(10, window.innerHeight - rect.top + 8)}px`;
        menu.style.top = 'auto';
        menu.style.zIndex = '9999';
        if (collapsed) {
            menu.querySelectorAll('.profile-popover-item').forEach((item) => {
                const label = (item.querySelector('span') ? item.querySelector('span').textContent : item.textContent) || '';
                if (label.trim()) item.title = label.trim();
            });
        }
        const box = menu.getBoundingClientRect();
        if (box.top < 8) {
            menu.style.top = '8px';
            menu.style.bottom = 'auto';
        }
    }

    function toggleProfileMenu() {
        const menu = $('#profile-popover');
        const chip = $('#profile-bubble');
        if (!menu || !chip) return;
        const open = menu.hidden;
        menu.hidden = !open;
        chip.setAttribute('aria-expanded', String(open));
        if (open) {
            const pane = $('#profile-accounts-pane');
            if (pane) pane.hidden = true;
            const accountsBtn = $('#btn-profile-accounts');
            if (accountsBtn) accountsBtn.setAttribute('aria-expanded', 'false');
            renderProfileMenu();
            placeProfilePopover();
        }
    }

    function closeProfileMenu() {
        const menu = $('#profile-popover');
        const chip = $('#profile-bubble');
        if (!menu || !chip) return;
        menu.hidden = true;
        chip.setAttribute('aria-expanded', 'false');
    }

    function openHelpModal() {
        openModal({
            title: 'Помощь',
            body: `
                <div class="help-list">
                    <div class="help-item"><strong>Создать сборку</strong><span>Нажмите «+ Создать сборку», выберите версию и загрузчик (Vanilla, Fabric, Forge, NeoForge, Quilt, OptiFine).</span></div>
                    <div class="help-item"><strong>Запуск игры</strong><span>Выберите карточку сборки в сетке — она появится в нижней панели, затем нажмите «▶ Играть». Java и файлы скачаются автоматически.</span></div>
                    <div class="help-item"><strong>Моды и ресурсы</strong><span>Кнопка «Моды» в нижней панели открывает каталог для выбранной сборки и папку profiles\\&lt;id&gt;\\mods.</span></div>
                    <div class="help-item"><strong>Сменить версию</strong><span>Кнопка «Сменить версию» в нижней панели или вкладка «Версии» слева.</span></div>
                    <div class="help-item"><strong>Друзья и сервер</strong><span>Раздел «Друзья» синхронизирует статус и чат, «Сервер» поднимает свою комнату с кодом подключения.</span></div>
                    <div class="help-item"><strong>Если что-то не запускается</strong><span>Откройте «Настройки» → «Обслуживание» → «Открыть логи» и проверьте папку игры.</span></div>
                    <div class="help-item"><strong>Версия</strong><span>NOVA Launcher v${escapeHtml((state.system && state.system.app_version) || '1.2.1')} · портативный режим · данные хранятся рядом с .exe.</span></div>
                </div>
                <p class="help-footnote">NOVA Launcher — независимый лаунчер, не связанный с Mojang Studios или Microsoft. Minecraft является товарным знаком Mojang Synergies AB.</p>`,
            footer: '<button class="btn btn-primary" type="button" id="btn-help-close">Понятно</button>',
        });
        const close = $('#btn-help-close');
        if (close) close.addEventListener('click', closeModal);
    }

    async function onProfileMenuClick(event) {
        if (event.target.closest('#btn-profile-settings')) {
            closeProfileMenu();
            navigate('settings');
            return;
        }
        if (event.target.closest('#btn-profile-help')) {
            closeProfileMenu();
            openHelpModal();
            return;
        }
        if (event.target.closest('#btn-profile-accounts')) {
            openAccountsModal();
            return;
        }
        const removeBtn = event.target.closest('[data-profile-remove]');
        if (removeBtn) {
            closeProfileMenu();
            openDeleteAccountModal(removeBtn.dataset.profileRemove);
            return;
        }
        if (event.target.closest('#btn-profile-delete')) {
            closeProfileMenu();
            openDeleteAccountModal(state.account.nickname);
            return;
        }
        const nickname = event.target.closest('[data-profile-nickname]');
        if (nickname) {
            closeProfileMenu();
            await saveNickname(nickname.dataset.profileNickname);
            return;
        }
        if (event.target.closest('#btn-profile-nickname')) {
            closeProfileMenu();
            openNicknameModal();
            return;
        }
        if (event.target.closest('#btn-profile-avatar')) {
            closeProfileMenu();
            openAvatarPicker();
            return;
        }
        if (event.target.closest('#btn-profile-skins')) {
            closeProfileMenu();
            navigate('skins');
            return;
        }
        if (event.target.closest('#btn-profile-login')) {
            closeProfileMenu();
            openLoginModal();
            return;
        }
        if (event.target.closest('#btn-profile-create')) {
            closeProfileMenu();
            openCreateAccountModal();
            return;
        }
        if (event.target.closest('#btn-profile-link')) {
            closeProfileMenu();
            openLinkAccountModal();
        }
    }

    // The accounts pane is a single DOM node shared by the (hidden) popover slot
    // and the standalone "Аккаунты" modal, so it is parked before any modal body
    // is rebuilt or cleared.
    function parkAccountsPane() {
        const pane = $('#profile-accounts-pane');
        const list = $('#profile-popover .profile-popover-list');
        if (pane && list && pane.parentElement !== list) {
            pane.hidden = true;
            list.appendChild(pane);
        }
    }

    function openAccountsModal() {
        closeProfileMenu();
        openModal({
            title: 'Аккаунты',
            body: '<p class="card-desc">Все сохранённые аккаунты. Выберите ник, чтобы переключиться, или добавьте новый.</p><div class="accounts-modal" id="accounts-modal-slot"></div>',
            footer: '<button class="btn btn-primary" type="button" id="btn-accounts-done">Готово</button>',
            className: 'modal-accounts',
        });
        const slot = $('#accounts-modal-slot');
        const pane = $('#profile-accounts-pane');
        if (slot && pane) {
            pane.hidden = false;
            slot.appendChild(pane);
        }
        renderProfileMenu();
        if (slot) slot.addEventListener('click', onAccountsModalClick);
        const done = $('#btn-accounts-done');
        if (done) done.addEventListener('click', closeModal);
    }

    async function onAccountsModalClick(event) {
        const removeBtn = event.target.closest('[data-profile-remove]');
        if (removeBtn) {
            openDeleteAccountModal(removeBtn.dataset.profileRemove);
            return;
        }
        const nickname = event.target.closest('[data-profile-nickname]');
        if (nickname) {
            await saveNickname(nickname.dataset.profileNickname);
            parkAccountsPane();
            return;
        }
        if (event.target.closest('#btn-profile-login')) {
            openLoginModal();
            return;
        }
        if (event.target.closest('#btn-profile-create')) {
            openCreateAccountModal();
            return;
        }
        if (event.target.closest('#btn-profile-link')) {
            openLinkAccountModal();
            return;
        }
        if (event.target.closest('#btn-profile-delete')) {
            openDeleteAccountModal(state.account.nickname);
        }
    }

    function openNicknameModal() {
        openModal({
            title: 'Смена ника',
            body: `
                <div class="form-group">
                    <label class="form-label">Никнейм для входа</label>
                    <input type="text" class="form-input" id="nickname-modal-input" maxlength="16" value="${escapeHtml(state.account.nickname || 'Player')}">
                </div>
                <p class="form-hint">3–16 символов: A–Z, 0–9, _. Ник видят друзья и серверы.</p>`,
            footer: `<button class="btn btn-outline" data-modal="cancel">Отмена</button><button class="btn btn-primary" id="btn-nickname-save">Сохранить</button>`,
        });
        $('#nickname-modal-input').focus();
        $('#btn-nickname-save').addEventListener('click', async () => {
            const value = $('#nickname-modal-input').value.trim();
            const result = await call('save_nickname', value);
            if (!result.ok) {
                toast(result.message || 'Проверьте никнейм', 'error');
                return;
            }
            state.account.nickname = result.nickname;
            state.account.history = result.history || [];
            state.account.avatar = result.avatar || '';
            renderAccount();
            renderHome();
            renderFriends();
            resolveModal(false);
        });
    }

    function openDeleteAccountModal(nickname) {
        const name = String(nickname || state.account.nickname || 'Player').trim();
        const isCurrent = name.toLowerCase() === String(state.account.nickname || '').toLowerCase();
        const sec = securityState();
        const rest = Array.from(new Set((state.account.history || [])
            .map((item) => String(item).trim())
            .filter((item) => item && item.toLowerCase() !== name.toLowerCase())));
        const nextName = rest[0] || 'Player';
        const bound = (state.account.bound || []).map((item) => String(item).toLowerCase());
        const freesNick = isCurrent || bound.includes(name.toLowerCase());
        const body = [
            `<p class="delete-choice-target"><span>Аккаунт</span><b>${escapeHtml(name)}</b></p>`,
            `<p class="delete-choice-note">${isCurrent ? 'Это текущий аккаунт лаунчера.' : 'Он сохранён в списке, но сейчас не активен.'}</p>`,
        ];
        if (isCurrent) {
            if (sec.linked) {
                body.push(`<p class="modal-warn">Аккаунт привязан к ${sec.email ? escapeHtml(sec.email) : 'Google / E-mail'}. `
                    + 'Привязка и резервный ключ удалятся вместе с ним — восстановить вход будет нельзя.</p>');
            }
            body.push(`<p class="modal-text">Профиль «${escapeHtml(name)}» сотрётся из облака: друзья, заявки и переписка `
                + 'удалятся безвозвратно, а ник освободится сразу — его сможет занять любой игрок.</p>');
            body.push(`<p class="form-hint">Сборки, моды и настройки не трогаются. После удаления станет активен `
                + (rest.length ? `аккаунт «${escapeHtml(nextName)}».` : 'чистый профиль Player.') + '</p>');
        } else if (freesNick) {
            body.push(`<p class="modal-text">Аккаунт «${escapeHtml(name)}» сотрётся и из облака: друзья, переписка и его ник `
                + 'освободятся сразу.</p>');
            body.push('<p class="form-hint">Сборки, моды и настройки не трогаются.</p>');
        } else {
            body.push(`<p class="modal-text">Аккаунт «${escapeHtml(name)}» уберётся только из списка на этом ПК: облачный `
                + 'профиль останется на сервере, и его ник останется занятым.</p>');
            body.push('<p class="form-hint">Чтобы освободить ник, удали аккаунт, когда он станет активным.</p>');
        }
        body.push('<p class="form-status" id="delete-account-status"></p>');
        openModal({
            title: 'Удалить аккаунт',
            className: 'security-modal',
            body: body.join(''),
            footer: `<button class="btn btn-outline" data-modal="cancel">Отмена</button>`
                + '<button class="btn btn-danger" id="btn-delete-account" type="button">Удалить аккаунт</button>',
        });
        $('#btn-delete-account').addEventListener('click', async () => {
            const button = $('#btn-delete-account');
            if (button) button.disabled = true;
            try {
                const result = await call('delete_account', name);
                if (!result.ok) {
                    setFormStatus('#delete-account-status', result.message || 'Не удалось удалить аккаунт', 'error');
                    if (button) button.disabled = false;
                    return;
                }
                resolveModal(false);
                applyAccountPayload(result);
                toast(result.message || 'Аккаунт удалён', 'success', 5200);
                if (result.cloud_note) toast(result.cloud_note, 'info', 6400);
            } catch (error) {
                setFormStatus('#delete-account-status', (error && error.message) || 'Не удалось удалить аккаунт', 'error');
                if (button) button.disabled = false;
            }
        });
    }

    function securityState() {
        const sec = (state.friends && state.friends.security) || {};
        return Object.assign(
            { linked: false, email: '', recovery_saved: false, nickname: state.account.nickname, configured: true },
            sec
        );
    }

    function setFormStatus(selector, text, kind = '') {
        const node = $(selector);
        if (!node) return;
        node.textContent = text || '';
        node.className = `form-status ${kind}`.trim();
    }

    function accountTakenBoxHtml(message) {
        return `
            <div class="auth-taken">
                <strong>Этот аккаунт уже существует</strong>
                <p>${escapeHtml(message || 'Этот Google / E-mail уже привязан к другому аккаунту.')}</p>
                <button class="btn btn-primary btn-sm" id="auth-taken-login" type="button">Войти в этот аккаунт</button>
            </div>`;
    }

    function wireTakenLogin() {
        const button = $('#auth-taken-login');
        if (button) button.addEventListener('click', () => openLoginModal());
    }

    function applyAccountPayload(result) {
        if (!result) return;
        if (result.nickname) {
            state.account.nickname = result.nickname;
            if (Array.isArray(result.history)) state.account.history = result.history;
        }
        if (result.mode && result.current !== false) {
            // Login and re-link rewrite profile_id / profile_secret in config.json,
            // so the red «Секрет профиля не совпадает» notice must clear instantly.
            // Removing a saved-but-inactive account keeps the identity untouched.
            const identity = result.identity || {};
            state.friends = Object.assign({}, state.friends, {
                error: '',
                nickname: state.account.nickname,
                code: identity.code || result.code || (state.friends && state.friends.code) || '',
                security: Object.assign({}, (state.friends && state.friends.security) || {}, identity, {
                    nickname: state.account.nickname,
                    code: identity.code || result.code || '',
                }),
            });
            state.friendsSignature = '';
            const notice = $('#friends-notice');
            if (notice) {
                notice.textContent = '';
                notice.className = 'friends-notice';
            }
        }
        if (result.avatar !== undefined) state.account.avatar = result.avatar || '';
        if (Array.isArray(result.bound)) state.account.bound = result.bound;
        if (result.theme) {
            state.theme = result.theme;
            applyTheme(state.theme);
            fillThemeControls();
        }
        if (Object.prototype.hasOwnProperty.call(result, 'applied_skin')) {
            state.appliedSkin = result.applied_skin || null;
            if (state.appliedSkin) {
                state.currentSkin = state.appliedSkin;
                state.skinCache.set(state.appliedSkin.id, state.appliedSkin);
            }
            renderSkinPreview();
        }
        renderAccount();
        renderHome();
        renderSidebar();
        syncAll().then(() => renderFriends());
        if (state.page === 'chat') {
            state.chat.loaded = false;
            onChatShow();
        }
    }

    function finishAccountModal(result, fallbackMessage) {
        resolveModal(true);
        applyAccountPayload(result);
        toast((result && result.message) || fallbackMessage || 'Готово', 'success');
    }

    function openLoginModal(focus = '') {
        closeProfileMenu();
        openModal({
            title: 'Войти в аккаунт',
            className: 'modal-wide',
            body: `
                <div class="security-modal">
                    <p class="form-hint">Вход в существующий аккаунт NOVA. Ник, скин, тема, друзья и чаты подтянутся автоматически — даже если сейчас профиль называется Player.</p>
                    <div class="security-block">
                        <div class="security-block-head"><strong>Google</strong><span class="security-state">1 клик в браузере</span></div>
                        <button class="btn btn-primary" id="login-google" type="button">Войти через Google</button>
                        <p class="form-status" id="login-google-status"></p>
                    </div>
                    <div class="security-block">
                        <div class="security-block-head"><strong>E-mail с кодом</strong><span class="security-state">6 цифр из письма</span></div>
                        <div class="input-group">
                            <input class="form-input" id="login-email" type="email" placeholder="you@example.com" autocomplete="email">
                            <button class="btn btn-outline" id="login-email-send" type="button">Получить код</button>
                        </div>
                        <div class="input-group" id="login-email-code-row" hidden>
                            <input class="form-input" id="login-email-code" inputmode="numeric" maxlength="10" placeholder="123456">
                            <button class="btn btn-primary" id="login-email-verify" type="button">Войти</button>
                        </div>
                        <p class="form-status" id="login-email-status"></p>
                    </div>
                    <div class="security-block">
                        <div class="security-block-head"><strong>Резервный ключ</strong><span class="security-state">NOVA-KEY-…</span></div>
                        <div class="input-group">
                            <input class="form-input" id="login-key" placeholder="NOVA-KEY-XXXX-XXXX-XXXX-XXXX" autocomplete="off">
                            <button class="btn btn-primary" id="login-key-btn" type="button">Войти</button>
                        </div>
                        <p class="form-status" id="login-key-status"></p>
                    </div>
                </div>`,
            footer: `<button class="btn btn-outline" data-modal="cancel">Закрыть</button>`,
        });

        $('#login-google').addEventListener('click', async (event) => {
            const button = event.currentTarget;
            button.disabled = true;
            setFormStatus('#login-google-status', 'Открываю браузер… Подтвердите вход в Google и вернитесь в лаунчер.');
            const result = await call('login_account_google');
            button.disabled = false;
            if (!result || !result.ok) {
                setFormStatus('#login-google-status', (result && result.message) || 'Не удалось войти через Google.', 'error');
                return;
            }
            finishAccountModal(result, 'Вы вошли в аккаунт');
        });

        $('#login-email-send').addEventListener('click', async (event) => {
            const email = ($('#login-email').value || '').trim();
            const button = event.currentTarget;
            button.disabled = true;
            const result = await call('send_email_code', email);
            button.disabled = false;
            if (!result || !result.ok) {
                setFormStatus('#login-email-status', (result && result.message) || 'Не удалось отправить код.', 'error');
                return;
            }
            $('#login-email-code-row').hidden = false;
            setFormStatus('#login-email-status', result.message || 'Код отправлен на e-mail.', 'success');
        });

        $('#login-email-verify').addEventListener('click', async (event) => {
            const email = ($('#login-email').value || '').trim();
            const code = ($('#login-email-code').value || '').trim();
            const button = event.currentTarget;
            button.disabled = true;
            setFormStatus('#login-email-status', 'Проверяю код…');
            const result = await call('login_email_code', email, code);
            button.disabled = false;
            if (!result || !result.ok) {
                setFormStatus('#login-email-status', (result && result.message) || 'Код не подошёл.', 'error');
                return;
            }
            finishAccountModal(result, 'Вы вошли в аккаунт');
        });

        $('#login-key-btn').addEventListener('click', async (event) => {
            const key = ($('#login-key').value || '').trim();
            const button = event.currentTarget;
            button.disabled = true;
            setFormStatus('#login-key-status', 'Проверяю резервный ключ…');
            const result = await call('login_with_recovery_key', key);
            button.disabled = false;
            if (!result || !result.ok) {
                setFormStatus('#login-key-status', (result && result.message) || 'Ключ не подошёл.', 'error');
                return;
            }
            finishAccountModal(result, 'Вы вошли по резервному ключу');
        });

        if (focus === 'email') $('#login-email').focus();
        else if (focus === 'key') $('#login-key').focus();
    }

    function openCreateAccountModal() {
        closeProfileMenu();
        openModal({
            title: 'Добавить аккаунт',
            className: 'modal-wide',
            body: `
                <div class="security-modal">
                    <p class="form-hint">Новый аккаунт получит собственный ник, код друга и историю. Текущий останется в облаке — вернуться в него можно через «Войти в аккаунт».</p>
                    <div class="auth-tabs" role="tablist">
                        <button class="auth-tab active" type="button" data-auth-tab="simple">Без пароля</button>
                        <button class="auth-tab" type="button" data-auth-tab="secure">Через Google / E-mail</button>
                    </div>
                    <div class="auth-pane" data-auth-pane="simple">
                        <div class="input-group">
                            <input class="form-input" id="create-simple-nick" maxlength="16" placeholder="Новый ник (3–16 символов)" autocomplete="off" spellcheck="false">
                            <button class="btn btn-primary" id="create-simple-btn" type="button">Создать аккаунт</button>
                        </div>
                        <p class="form-hint">Ник сразу занимается в сети друзей. Пароль не нужен.</p>
                        <p class="form-status" id="create-simple-status"></p>
                    </div>
                    <div class="auth-pane" data-auth-pane="secure" hidden>
                        <div class="input-group">
                            <input class="form-input" id="create-auth-nick" maxlength="16" placeholder="Ник нового аккаунта" autocomplete="off" spellcheck="false">
                        </div>
                        <button class="btn btn-primary" id="create-google-btn" type="button">Создать через Google</button>
                        <div class="input-group">
                            <input class="form-input" id="create-email" type="email" placeholder="you@example.com" autocomplete="email">
                            <button class="btn btn-outline" id="create-email-send" type="button">Получить код</button>
                        </div>
                        <div class="input-group" id="create-email-code-row" hidden>
                            <input class="form-input" id="create-email-code" inputmode="numeric" maxlength="10" placeholder="123456">
                            <button class="btn btn-primary" id="create-email-btn" type="button">Создать через E-mail</button>
                        </div>
                        <p class="form-status" id="create-auth-status"></p>
                        <div id="create-taken"></div>
                    </div>
                </div>`,
            footer: `<button class="btn btn-outline" data-modal="cancel">Закрыть</button>`,
        });

        $$('.auth-tab').forEach((tab) => {
            tab.addEventListener('click', () => {
                $$('.auth-tab').forEach((item) => item.classList.toggle('active', item === tab));
                $$('.auth-pane').forEach((pane) => {
                    pane.hidden = pane.dataset.authPane !== tab.dataset.authTab;
                });
            });
        });

        const failCreate = (result) => {
            const message = (result && result.message) || 'Не удалось создать аккаунт.';
            setFormStatus('#create-auth-status', message, 'error');
            if (result && result.error_code === 'auth_taken') {
                $('#create-taken').innerHTML = accountTakenBoxHtml(message);
                wireTakenLogin();
            }
        };

        $('#create-simple-btn').addEventListener('click', async (event) => {
            const nickname = ($('#create-simple-nick').value || '').trim();
            if (!nickname) {
                setFormStatus('#create-simple-status', 'Введите ник нового аккаунта.', 'error');
                return;
            }
            const button = event.currentTarget;
            button.disabled = true;
            setFormStatus('#create-simple-status', 'Создаю аккаунт…');
            const result = await call('create_account_simple', nickname);
            button.disabled = false;
            if (!result || !result.ok) {
                setFormStatus('#create-simple-status', (result && result.message) || 'Не удалось создать аккаунт.', 'error');
                return;
            }
            finishAccountModal(result, 'Аккаунт создан');
        });

        $('#create-google-btn').addEventListener('click', async (event) => {
            const nickname = ($('#create-auth-nick').value || '').trim();
            if (!nickname) {
                setFormStatus('#create-auth-status', 'Сначала введите ник нового аккаунта.', 'error');
                return;
            }
            const button = event.currentTarget;
            button.disabled = true;
            $('#create-taken').innerHTML = '';
            setFormStatus('#create-auth-status', 'Открываю браузер… Подтвердите Google и вернитесь в лаунчер.');
            const result = await call('create_account_google', nickname);
            button.disabled = false;
            if (!result || !result.ok) {
                failCreate(result);
                return;
            }
            finishAccountModal(result, 'Аккаунт создан через Google');
        });

        $('#create-email-send').addEventListener('click', async (event) => {
            const email = ($('#create-email').value || '').trim();
            const button = event.currentTarget;
            button.disabled = true;
            const result = await call('send_email_code', email);
            button.disabled = false;
            if (!result || !result.ok) {
                setFormStatus('#create-auth-status', (result && result.message) || 'Не удалось отправить код.', 'error');
                return;
            }
            $('#create-email-code-row').hidden = false;
            setFormStatus('#create-auth-status', result.message || 'Код отправлен на e-mail.', 'success');
        });

        $('#create-email-btn').addEventListener('click', async (event) => {
            const nickname = ($('#create-auth-nick').value || '').trim();
            const email = ($('#create-email').value || '').trim();
            const code = ($('#create-email-code').value || '').trim();
            if (!nickname) {
                setFormStatus('#create-auth-status', 'Сначала введите ник нового аккаунта.', 'error');
                return;
            }
            const button = event.currentTarget;
            button.disabled = true;
            $('#create-taken').innerHTML = '';
            setFormStatus('#create-auth-status', 'Проверяю код…');
            const result = await call('create_account_email', nickname, email, code);
            button.disabled = false;
            if (!result || !result.ok) {
                failCreate(result);
                return;
            }
            finishAccountModal(result, 'Аккаунт создан через E-mail');
        });
    }

    async function openLinkAccountModal() {
        closeProfileMenu();
        let sec = securityState();
        try {
            const info = await call('get_account_security');
            if (info && info.ok) sec = info;
        } catch (error) { /* keep local defaults */ }
        const linkState = sec.linked
            ? `Привязан${sec.email ? `: ${sec.email}` : ''}`
            : 'Не привязан';
        const recoveryState = sec.recovery_saved ? 'Ключ создан' : 'Не создан';
        openModal({
            title: 'Привязать аккаунт',
            className: 'modal-wide',
            body: `
                <div class="security-modal">
                    <div class="security-block">
                        <div class="security-block-head"><strong>Текущий профиль</strong><span class="security-state ${sec.linked ? 'ok' : ''}">${escapeHtml(linkState)}</span></div>
                        <p class="form-hint">Привязка защищает профиль «${escapeHtml(sec.nickname || state.account.nickname || 'Player')}»: в него можно войти на любом ПК через Google, e-mail или резервный ключ.</p>
                        <button class="btn btn-primary" id="link-google" type="button">${sec.linked ? 'Перепривязать через Google' : 'Привязать Google'}</button>
                        <p class="form-status" id="link-google-status"></p>
                    </div>
                    <div class="security-block">
                        <div class="security-block-head"><strong>E-mail с кодом</strong><span class="security-state">6 цифр из письма</span></div>
                        <div class="input-group">
                            <input class="form-input" id="link-email" type="email" placeholder="you@example.com" autocomplete="email">
                            <button class="btn btn-outline" id="link-email-send" type="button">Получить код</button>
                        </div>
                        <div class="input-group" id="link-email-code-row" hidden>
                            <input class="form-input" id="link-email-code" inputmode="numeric" maxlength="10" placeholder="123456">
                            <button class="btn btn-primary" id="link-email-verify" type="button">Привязать E-mail</button>
                        </div>
                        <p class="form-status" id="link-email-status"></p>
                    </div>
                    <div class="security-block">
                        <div class="security-block-head"><strong>Резервный ключ</strong><span class="security-state">${recoveryState}</span></div>
                        <p class="form-hint">Работает без Google и почты. Ключ показывается один раз — сохраните его.</p>
                        <button class="btn btn-outline" id="link-key-create" type="button">Создать резервный ключ</button>
                        <div class="recovery-key-box" id="link-key-box" hidden>
                            <code class="recovery-key" id="link-key-value"></code>
                            <button class="btn btn-outline btn-sm" id="link-key-copy" type="button">Копировать</button>
                        </div>
                        <p class="form-status" id="link-key-status"></p>
                    </div>
                    <div id="link-taken"></div>
                </div>`,
            footer: `<button class="btn btn-outline" data-modal="cancel">Закрыть</button>`,
        });

        const failLink = (selector, result) => {
            const message = (result && result.message) || 'Не удалось привязать аккаунт.';
            setFormStatus(selector, message, 'error');
            if (result && result.error_code === 'auth_taken') {
                $('#link-taken').innerHTML = accountTakenBoxHtml(message);
                wireTakenLogin();
            }
        };

        $('#link-google').addEventListener('click', async (event) => {
            const button = event.currentTarget;
            button.disabled = true;
            $('#link-taken').innerHTML = '';
            setFormStatus('#link-google-status', 'Открываю браузер… Подтвердите Google и вернитесь в лаунчер.');
            const result = await call('link_account_google');
            button.disabled = false;
            if (!result || !result.ok) {
                failLink('#link-google-status', result);
                return;
            }
            finishAccountModal(result, 'Аккаунт привязан');
        });

        $('#link-email-send').addEventListener('click', async (event) => {
            const email = ($('#link-email').value || '').trim();
            const button = event.currentTarget;
            button.disabled = true;
            const result = await call('send_email_code', email);
            button.disabled = false;
            if (!result || !result.ok) {
                setFormStatus('#link-email-status', (result && result.message) || 'Не удалось отправить код.', 'error');
                return;
            }
            $('#link-email-code-row').hidden = false;
            setFormStatus('#link-email-status', result.message || 'Код отправлен на e-mail.', 'success');
        });

        $('#link-email-verify').addEventListener('click', async (event) => {
            const email = ($('#link-email').value || '').trim();
            const code = ($('#link-email-code').value || '').trim();
            const button = event.currentTarget;
            button.disabled = true;
            $('#link-taken').innerHTML = '';
            setFormStatus('#link-email-status', 'Проверяю код…');
            const result = await call('link_email_code', email, code);
            button.disabled = false;
            if (!result || !result.ok) {
                failLink('#link-email-status', result);
                return;
            }
            finishAccountModal(result, 'Аккаунт привязан');
        });

        $('#link-key-create').addEventListener('click', async (event) => {
            const button = event.currentTarget;
            button.disabled = true;
            const result = await call('create_recovery_key');
            button.disabled = false;
            if (!result || !result.ok) {
                setFormStatus('#link-key-status', (result && result.message) || 'Не удалось создать ключ.', 'error');
                return;
            }
            $('#link-key-value').textContent = result.key || '';
            $('#link-key-box').hidden = false;
            setFormStatus('#link-key-status', result.message || 'Ключ создан.', 'success');
        });

        $('#link-key-copy').addEventListener('click', () => {
            copyText($('#link-key-value').textContent, 'Резервный ключ скопирован');
        });
    }
    function renderSidebar() {
        const versionNode = $('#app-version');
        if (versionNode) versionNode.textContent = `v${(state.system && state.system.app_version) || '1.2.1'} · портативный режим`;
    }

    function renderHome() {
        const profile = state.profile;
        const system = state.system || {};
        const ramMb = system.ram_mb || 4096;
        const drive = system.drive || (system.game_dir || '').slice(0, 2).toUpperCase();
        const diskChipNode = $('#disk-chip');
        if (diskChipNode) diskChipNode.innerHTML = `<span class="disk-chip-drive">${escapeHtml(drive || '—')}</span><span class="disk-chip-sep">·</span><span class="disk-chip-space">${escapeHtml(system.free_space || '—')} свободно</span><span class="disk-chip-caret" aria-hidden="true">▾</span>`;
        const metaRam = $('#meta-ram');
        if (metaRam) metaRam.textContent = `RAM · ${ramText(ramMb).split(' (')[0].toUpperCase()}`;
        const metaJava = $('#meta-java');
        if (metaJava) metaJava.textContent = 'JAVA · АВТО';
        const metaDisk = $('#meta-disk');
        if (metaDisk) metaDisk.textContent = drive || '—';

        // Чип профиля в шапке (голова скина + ник)
        const chipAvatar = $('#chip-avatar');
        const chipNick = $('#chip-nick');
        if (chipAvatar && chipNick) {
            const headSrc = state.account.avatar || 'vendor/steve_head.png';
            chipAvatar.style.backgroundImage = `url("${headSrc}")`;
            chipNick.textContent = state.account.nickname || 'Player';
        }

        // Счётчики и сетка сборок
        const requestId = ++state.buildsRequestId;
        const profileRequestId = state.profileRequestId;
        call('get_builds').then((result) => {
            if (!result.ok || requestId !== state.buildsRequestId || profileRequestId !== state.profileRequestId) return;
            const activeId = result.active_id || (result.builds && result.builds[0] && result.builds[0].id) || '';
            const activeChanged = activeId !== state.activeBuildId;
            state.activeBuildId = activeId;
            $('#stat-total-builds').textContent = result.total || 0;
            $('#stat-total-playtime').textContent = playtimeLabel(result.total_playtime);
            state.builds = result.builds || [];
            renderBuildsGrid(state.builds, activeId);
            renderVersions();
            if (activeChanged) {
                renderSidebar();
                refreshModsForBuild(true);
            }
        }).catch(() => {});

        const server = state.server || {};
        const serverLine = $('#home-server-status');
        if (serverLine) {
            serverLine.className = 'server-line ' + (server.running ? 'running' : server.starting ? 'starting' : server.error ? 'error' : '');
            serverLine.textContent = server.running
                ? `Сервер запущен · ${server.public_address || `0.0.0.0:${server.local_port || ''}`}`
                : server.starting
                    ? 'Сервер запускается…'
                    : server.error
                        ? 'Ошибка сервера'
                        : 'Сервер не запущен';
        }
        const friendsLine = $('#home-friends-line');
        if (friendsLine) {
            const online = (state.friends.friends || []).filter((friend) => friend.is_online);
            friendsLine.textContent = online.length
                ? `Друзья в сети: ${online.length} · ${online.slice(0, 3).map((friend) => friend.nickname).join(', ')}`
                : 'Друзья в сети: 0';
        }
        const ramNode = $('#home-ram');
        if (ramNode) ramNode.textContent = ramText(ramMb).split(' (')[0];
        const javaNode = $('#home-java');
        if (javaNode) javaNode.textContent = system.java ? system.java.component : 'авто';
        if ($('#home-mods')) {
            const buildId = state.activeBuildId;
            call('list_mods', 'mod').then((result) => {
                if (result.ok && result.build_id === buildId && state.activeBuildId === buildId) {
                    const items = result.items || [];
                    const active = items.filter((item) => !item.disabled).length;
                    $('#home-mods').textContent = `${active} шт.${items.length !== active ? ` (+${items.length - active} выкл.)` : ''}`;
                }
            }).catch(() => {});
        }
        if (!profile || (!profile.installed_id && !profile.mc_version)) {
            $('#version-label').textContent = 'Выберите версию';
            $('#compact-version-core').textContent = '';
            $('#version-sub').textContent = 'Выберите версию на странице «Версии».';
            setChip('loader-chip', '—', 'chip');
            setChip('installed-chip', 'НЕТ ВЕРСИИ', 'chip chip-warning');
            $('#play-hint').textContent = 'Сначала выберите версию';
            renderSidebar();
            return;
        }
        const base = profile.mc_version || profile.installed_id;
        $('#version-label').textContent = profile.label || base;
        const loader = (profile.loader || 'vanilla').toLowerCase();
        setChip('loader-chip', loaderLabel(loader), `chip ${loader === 'vanilla' ? 'chip-info' : loader === 'fabric' ? 'chip-success' : 'chip-warning'}`);
        setChip('installed-chip', profile.installed ? 'УСТАНОВЛЕНА' : 'БУДЕТ УСТАНОВЛЕНА', profile.installed ? 'chip chip-success' : 'chip chip-warning');
        if (loader === 'vanilla') {
            $('#version-sub').textContent = `Minecraft ${base} · ванильная версия`;
        } else {
            $('#version-sub').textContent = `Minecraft ${base} · ${loaderLabel(loader).replace(/^VANILLA$/, 'Vanilla')} ${profile.loader_version || ''}`.trim();
        }
        const coreLine = `${base} · ${UNIFIED_NAMES[loader] || loader}${profile.loader_version ? ` ${profile.loader_version}` : ''}`;
        $('#compact-version-core').textContent = coreLine === $('#version-label').textContent ? '' : coreLine;
        $('#play-hint').textContent = state.gameRunning
            ? 'Minecraft уже запущен'
            : state.busy
                ? 'Идёт установка или проверка'
                : profile.installed
                    ? 'Всё готово к запуску'
                    : 'Будет установлена при запуске';
        setPlayLabel();
        renderSidebar();
    }

    // ------------------------------------------------------------- builds grid

    function bundledCoverForBuild(build) {
        const match = String(build.mc_version || '').match(/^(\d+)\.(\d+)/);
        const major = Number(match ? match[1] : 1);
        const minor = Number(match ? match[2] : 21);
        if (major > 1 || minor >= 21) return 'assets/covers/tricky-trials-1.21.jpg';
        if (minor === 20) return 'assets/covers/trails-tales-1.20.jpg';
        if (minor === 19) return 'assets/covers/the-wild-1.19.jpg';
        if (minor === 17 || minor === 18) return 'assets/covers/caves-cliffs-1.17-1.18.jpg';
        if (minor === 16) return 'assets/covers/nether-update-1.16.jpg';
        if (minor === 15) return 'assets/covers/buzzy-bees-1.15.jpg';
        if (minor === 14) return 'assets/covers/village-pillage-1.14.jpg';
        if (minor === 13) return 'assets/covers/update-aquatic-1.13.jpg';
        if (minor >= 8) return 'assets/covers/classic-mojang-1.8-1.12.jpg';
        return 'assets/covers/classic-landscape-1.0-1.7.jpg';
    }

    function coverForBuild(build) {
        const supplied = String(build.cover_url || '');
        if (supplied && (location.protocol === 'file:' || !/^file:/i.test(supplied))) return supplied;
        return bundledCoverForBuild(build);
    }

    function playtimeLabel(seconds) {
        const value = Math.max(0, Number(seconds) || 0);
        if (value >= 3600) return `${Math.floor(value / 3600)} ч`;
        return `${Math.floor(value / 60)} мин`;
    }

    function loaderKeyForBuild(build) {
        return String(build.loader || build.loader_name || 'vanilla').toLowerCase().replace(/[^a-z]/g, '');
    }

    function buildCardMarkup(build, activeId) {
        const installed = build.installed ? 'installed' : '';
        const isActive = build.id === activeId ? 'active is-selected' : '';
        const coverUrl = coverForBuild(build);
        const coverFallback = bundledCoverForBuild(build);
        const loader = build.loader_name || 'Vanilla';
        const loaderKey = loaderKeyForBuild(build);
        return `
            <div class="build-card ${installed} ${isActive}" data-build-id="${escapeHtml(build.id || '')}" data-build-name="${escapeHtml(build.name || '')}" data-build-version="${escapeHtml(build.mc_version || '')}" data-build-cover="${escapeHtml(coverUrl)}" data-build-cover-fallback="${escapeHtml(coverFallback)}">
                <div class="build-cover" style="background-image: url('${escapeHtml(coverUrl)}'), url('${escapeHtml(coverFallback)}')"></div>
                <button class="btn-configure" type="button" title="Настроить сборку" aria-label="Настроить сборку ${escapeHtml(build.name || '')}">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="5" cy="12" r="1.4"></circle><circle cx="12" cy="12" r="1.4"></circle><circle cx="19" cy="12" r="1.4"></circle></svg>
                </button>
                <div class="build-info">
                    <div class="build-name" title="${escapeHtml(build.name || '')}">${escapeHtml(build.name || '')}</div>
                    <div class="build-sub">Minecraft ${escapeHtml(build.mc_version || '')}</div>
                    <div class="build-meta">
                        <span class="chip-loader loader-${escapeHtml(loaderKey)}">${escapeHtml(loader)}</span>
                        <span class="build-playtime" title="Время в игре">${playtimeLabel(build.playtime)} в игре</span>
                    </div>
                </div>
            </div>`;
    }

    function renderSidebarBuildWidget(activeId) {
        const widget = $('#sidebar-build-widget');
        if (!widget) return;
        const build = (state.builds || []).find((item) => item.id === activeId);
        const cover = $('#sbw-cover');
        const name = $('#sbw-name');
        const version = $('#sbw-version');
        if (!build) {
            widget.hidden = true;
            return;
        }
        widget.hidden = false;
        const url = coverForBuild(build) || '';
        if (cover) cover.style.backgroundImage = url ? `url("${url}")` : '';
        if (name) name.textContent = build.name || 'Сборка';
        if (version) {
            version.textContent = `Minecraft ${build.mc_version || ''}${build.loader_name ? ` · ${build.loader_name}` : ''}`;
        }
        widget.title = `Текущая сборка: ${build.name || ''}`;
    }

    function renderBuildsGrid(builds, activeId) {
        const grid = $('#builds-zone-all');
        if (!grid) return;
        const query = (state.buildQuery || '').trim().toLowerCase();
        const filtered = builds.filter((build) => {
            if (!query) return true;
            return `${build.name || ''} ${build.mc_version || ''} ${build.loader_name || ''}`.toLowerCase().includes(query);
        });
        const cards = filtered.map((build) => buildCardMarkup(build, activeId));
        const emptyHtml = `<div class="empty-state home-empty">${query ? 'Сборок не найдено' : 'Пока нет сборок — создайте первую'}</div>`;
        const railLeft = $('#builds-rail-left');
        const railRight = $('#builds-rail-right');
        const railSide = $('#builds-rail-side');
        if (window.matchMedia('(min-width: 1381px)').matches) {
            // Круговая компоновка: колонки сборок слева и справа от центра.
            const half = Math.ceil(cards.length / 2);
            if (railLeft) railLeft.innerHTML = cards.slice(0, half).join('');
            if (railRight) railRight.innerHTML = cards.slice(half).join('');
            if (railSide) railSide.innerHTML = '';
            grid.innerHTML = cards.join('') || emptyHtml;
        } else {
            if (railLeft) railLeft.innerHTML = '';
            if (railRight) railRight.innerHTML = '';
            if (window.matchMedia('(min-width: 1101px)').matches && railSide) {
                // Маленькое окно: первые 3 сборки — вертикальным столбиком справа,
                // остальные — крупной сеткой ниже (скроллится вся страница).
                railSide.innerHTML = cards.slice(0, 3).join('');
                grid.innerHTML = cards.slice(3).join('');
            } else {
                if (railSide) railSide.innerHTML = '';
                grid.innerHTML = cards.join('');
            }
            if (!grid.innerHTML.trim()) grid.innerHTML = emptyHtml;
        }
        renderPopularBuilds(builds);
        showBuildWallpaper(activeId);
            renderSidebarBuildWidget(activeId);
    }

    function renderPopularBuilds(builds) {
        const list = $('#home-popular-builds');
        if (!list) return;
        const popular = [...builds]
            .sort((a, b) => (b.playtime || 0) - (a.playtime || 0))
            .slice(0, 3);
        if (!popular.length) {
            list.innerHTML = '<div class="bubble-empty">Создайте первую сборку</div>';
            return;
        }
        list.innerHTML = popular.map((build) => `
            <button class="popular-build-row" type="button" data-build-id="${escapeHtml(build.id || '')}">
                <span class="popular-build-cover" style="background-image:url('${escapeHtml(coverForBuild(build))}'),url('${escapeHtml(bundledCoverForBuild(build))}')"></span>
                <span class="popular-build-copy"><span class="popular-build-name">${escapeHtml(build.name || '')}</span><span class="popular-build-time">${playtimeLabel(build.playtime)} в игре</span></span>
            </button>`).join('');
    }

    function scrollToBuilds() {
        // В круговой компоновке (≥1381px) блок «Мои сборки» скрыт — сборки уже на экране.
        const grid = $('#home-builds');
        if (grid && grid.offsetParent !== null) grid.scrollIntoView({ behavior: 'smooth', block: 'start' });
        else document.querySelector('#page-home .command-center-layout')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    function onBuildSearch() {
        state.buildQuery = $('#build-search').value;
        refreshBuildsUi();
    }

    async function selectBuild(buildId) {
        const result = await requestProfileChange('set_active_build', buildId);
        if (!result) return;
        if (!result.ok) {
            toast(result.message || 'Не удалось выбрать сборку', 'error');
            return;
        }
        state.profile = result.profile || null;
        state.activeBuildId = result.active_id || buildId;
        renderHome();
        renderSidebar();
        renderVersions();
        refreshModsForBuild(true);
    }

    function onBuildsGridClick(event) {
        const card = event.target.closest('.build-card');
        if (!card) return;
        const configure = event.target.closest('.btn-configure');
        if (configure) {
            event.preventDefault();
            event.stopPropagation();
            openBuildManage(card.dataset.buildId, card.dataset.buildName);
            return;
        }
        // Один клик делает всё сразу: обои Главной + название на баннере мгновенно,
        // выбор активной сборки для ▶ и вкладки «Моды» — в фоне.
        showBuildWallpaper(card.dataset.buildId, event);
        selectBuild(card.dataset.buildId);
    }

    // Обложка сборки становится фоном Главной и главного баннера.
    function showBuildWallpaper(buildId, origin) {
        const page = $('#page-home');
        const layer = $('#home-wallpaper');
        const media = $('#home-wallpaper-img');
        if (!page || !layer) return;
        const build = (state.builds || []).find((item) => item.id === buildId);
        if (!build) {
            if (!state.wallpaperBuildId) return;
            page.classList.remove('has-wallpaper');
            layer.classList.remove('is-rippling');
            const banner = $('#hero-banner');
            if (banner) banner.classList.remove('visible');
            state.wallpaperBuildId = '';
            state.wallpaperSource = '';
            return;
        }
        // Covers are cached next to the exe; over http(s) a file:// URL is unreadable.
        const source = coverForBuild(build);
        const safe = source.replace(/['"\\()]/g, '');
        const same = state.wallpaperBuildId === build.id
            && page.classList.contains('has-wallpaper')
            && source === state.wallpaperSource;

        // Liquid Ripple origin: the click point (or the page centre when triggered by code).
        const hasOrigin = Boolean(origin && typeof origin.clientX === 'number' && (origin.clientX || origin.clientY));
        if (hasOrigin || !same) {
            const rect = page.getBoundingClientRect();
            let rx = 50;
            let ry = 50;
            if (hasOrigin) {
                rx = ((origin.clientX - rect.left) / Math.max(1, rect.width)) * 100;
                ry = ((origin.clientY - rect.top) / Math.max(1, rect.height)) * 100;
            }
            layer.style.setProperty('--rx', `${rx.toFixed(2)}%`);
            layer.style.setProperty('--ry', `${ry.toFixed(2)}%`);
        }

        if (!same) {
            const url = `url('${safe}')`;
            page.style.setProperty('--hero-cover', url);
            if (media) media.style.backgroundImage = url;
            else layer.style.backgroundImage = url;
            const name = $('#hero-banner-name');
            const version = $('#hero-banner-version');
            if (name) name.textContent = build.name || '';
            if (version) version.textContent = `Minecraft ${build.mc_version || ''}`;
            const banner = $('#hero-banner');
            if (banner) banner.classList.add('visible');
        }
        page.classList.add('has-wallpaper');

        // Replay the 0.65s drop expansion from the new origin (only for a real click
        // or a new cover — background refreshes must not restart it from the centre).
        if (hasOrigin || !same) {
            layer.classList.remove('is-rippling');
            void layer.offsetWidth;
            layer.classList.add('is-rippling');
        }

        state.wallpaperBuildId = build.id;
        state.wallpaperSource = source;
    }

    function onBuildsGridContextMenu(event) {
        event.preventDefault();
        const card = event.target.closest('.build-card');
        if (!card || card.classList.contains('create')) return;
        openBuildContextMenu(event, card.dataset.buildId, card.dataset.buildName);
    }

    // ------------------------------------------------------------- disk menu

    let diskMenuDisks = [];

    function closeDiskMenu() {
        const pop = $('#disk-popover');
        if (pop) pop.hidden = true;
        const chip = $('#disk-chip');
        if (chip) chip.setAttribute('aria-expanded', 'false');
    }

    async function toggleDiskMenu(event) {
        if (event) event.stopPropagation();
        const pop = $('#disk-popover');
        if (!pop) return;
        if (!pop.hidden) {
            closeDiskMenu();
            return;
        }
        const chip = $('#disk-chip');
        if (chip) chip.setAttribute('aria-expanded', 'true');
        pop.innerHTML = '<div class="disk-menu-empty">Сканирую диски…</div>';
        pop.hidden = false;
        try {
            const result = await call('get_disks');
            if (!result.ok) {
                pop.innerHTML = `<div class="disk-menu-empty">${escapeHtml(result.message || 'Диски недоступны')}</div>`;
                return;
            }
            diskMenuDisks = result.disks || [];
            const rows = diskMenuDisks.map((disk) => `
                <button class="disk-item ${disk.current ? 'current' : ''}" type="button" data-disk="${escapeHtml(disk.drive)}">
                    <span class="disk-item-main">
                        <strong>${escapeHtml(disk.drive)}</strong>
                        <span>${escapeHtml(disk.free_label || '—')} свободно из ${escapeHtml(disk.total_label || '—')}</span>
                    </span>
                    ${disk.current ? '<span class="disk-check" aria-label="Текущий диск">✓</span>' : ''}
                </button>`).join('');
            const note = `<div class="disk-menu-note">${escapeHtml((state.system && state.system.game_dir) || '')}</div>`;
            pop.innerHTML = rows + note;
        } catch (error) {
            pop.innerHTML = '<div class="disk-menu-empty">Не удалось получить список дисков</div>';
        }
    }

    function onDiskMenuClick(event) {
        const item = event.target.closest('[data-disk]');
        if (!item) return;
        const disk = diskMenuDisks.find((entry) => entry.drive === item.dataset.disk);
        closeDiskMenu();
        if (disk) openDiskChoiceDialog(disk);
    }

    function openDiskChoiceDialog(disk) {
        const system = state.system || {};
        const fromDrive = system.drive || (system.game_dir || '').slice(0, 2).toUpperCase();
        const targetRoot = disk.target_root || `${disk.drive}\\NOVA-Minecraft`;
        openModal({
            title: `Диск данных ${disk.drive}`,
            body: `
                <div class="disk-summary">
                    <span>Сейчас: <b>${escapeHtml(system.game_dir || '—')}</b></span>
                    <span>Станет: <b>${escapeHtml(targetRoot)}</b></span>
                    <span>Свободно на ${escapeHtml(disk.drive)}: <b>${escapeHtml(disk.free_label || '—')}</b></span>
                </div>
                <div class="disk-actions">
                    <button class="disk-action" type="button" id="disk-choice-move">
                        <strong>Перенести мои сборки, моды и версии на диск ${escapeHtml(disk.drive)} и очистить лишнее на ${escapeHtml(fromDrive || 'старом диске')}</strong>
                        <span>Сначала копирует и проверяет все сборки, моды, шейдеры, текстур-паки и версии в ${escapeHtml(targetRoot)}, обновляет пути в config.json и каждой сборке, затем удаляет перенесённое со старого диска.</span>
                    </button>
                    <button class="disk-action secondary" type="button" id="disk-choice-switch">
                        <strong>Просто переключить диск для новых установок без переноса</strong>
                        <span>Существующие сборки останутся на прежнем месте, новые версии и сборки будут ставиться в ${escapeHtml(targetRoot)}.</span>
                    </button>
                </div>`,
            footer: `<button class="btn btn-outline" data-modal="cancel">Отмена</button>`,
        });
        $('#disk-choice-move').addEventListener('click', () => startDiskChange(disk, 'move'));
        $('#disk-choice-switch').addEventListener('click', () => startDiskChange(disk, 'switch'));
    }

    async function openDiskPickerDialog() {
        if (state.busy || state.gameRunning) {
            toast('Дождитесь завершения текущей задачи.', 'warning');
            return;
        }
        let disks = [];
        try {
            const result = await call('get_disks');
            if (result.ok) disks = result.disks || [];
        } catch (error) {
            console.warn('get_disks', error);
        }
        if (!disks.length) {
            toast('Не удалось получить список дисков', 'error');
            return;
        }
        const rows = disks.map((disk) => {
            const marks = [
                disk.current ? ' · текущий' : '',
                disk.recommended ? ' · рекомендуется' : '',
            ].join('');
            return `
                <button class="disk-action" type="button" data-disk="${escapeHtml(disk.drive)}">
                    <strong>${escapeHtml(disk.drive)}${marks}</strong>
                    <span>${escapeHtml(disk.free_label || '—')} свободно из ${escapeHtml(disk.total_label || '—')} → ${escapeHtml(disk.target_root || `${disk.drive}\\NOVA-Minecraft`)}</span>
                </button>`;
        }).join('');
        openModal({
            title: 'Сменить диск и перенести сборки',
            body: `<div class="disk-actions">${rows}</div>`,
            footer: `<button class="btn btn-outline" data-modal="cancel">Отмена</button>`,
        });
        $$('#modal-body [data-disk]').forEach((button) => {
            button.addEventListener('click', () => {
                const disk = disks.find((entry) => entry.drive === button.dataset.disk);
                resolveModal(false);
                if (disk) openDiskChoiceDialog(disk);
            });
        });
    }

    async function startDiskChange(disk, mode) {
        const result = await call('set_data_disk', disk.drive, mode);
        if (!result.ok) {
            toast(result.message || 'Не удалось сменить диск', 'error', 6500);
            return;
        }
        resolveModal(false);
        if (result.started) {
            setStatus('Перенос данных…', `Копирую на ${disk.drive}`, 'busy');
            toast('Переношу данные. Это может занять несколько минут — не закрывайте лаунчер.', 'info', 8000);
            return;
        }
        if (result.path && state.system && result.path === state.system.game_dir) {
            toast('Данные уже на этом диске', 'info');
            return;
        }
        if (result.system) state.system = result.system;
        toast(`Диск данных: ${disk.drive}`, 'success');
        await syncAll();
        refreshBuildsUi();
    }

    // Единый выбор «версия + ядро» одним списком (TLauncher-стиль).
    function unifiedComboOptions(limit = 400) {
        const releases = state.versions.filter((entry) => entry.type === 'release');
        const options = [];
        for (const entry of releases) {
            for (const loader of UNIFIED_LOADERS) {
                if ((loader === 'optifine' || loader === 'forgeoptifine' || loader === 'fabricoptifine')
                    && !combinedComboAllowed(loader, entry.id)) continue;
                if (options.length >= limit) return options;
                options.push({ value: `${loader}|${entry.id}`, label: `${UNIFIED_NAMES[loader]} ${entry.id}` });
            }
        }
        return options;
    }

    async function openCreateBuildDialog(preset) {
        if (state.busy || state.gameRunning) {
            toast('Дождитесь завершения текущей задачи.', 'warning');
            return;
        }
        await ensureCombinedSupport();
        const combos = unifiedComboOptions();
        if (!combos.length) {
            toast('Список версий ещё не загружен.', 'warning');
            return;
        }
        let disks = [];
        try {
            const diskResult = await call('get_disks');
            if (diskResult.ok) disks = diskResult.disks || [];
        } catch (error) {
            console.warn('get_disks', error);
        }
        const currentDrive = (state.system && state.system.drive) || '';
        if (!disks.length && currentDrive) {
            disks = [{ drive: currentDrive, free_label: (state.system && state.system.free_space) || '—', current: true, recommended: true, target_root: `${currentDrive}\\NOVA-Minecraft` }];
        }
        const recommended = disks.find((d) => d.recommended) || disks.find((d) => d.current) || disks[0];
        const diskOptions = disks.map((d) => {
            const marks = [
                d.recommended ? ' (рекомендуется)' : '',
                d.current ? ' · текущий' : '',
            ].join('');
            return `<option value="${escapeHtml(d.drive)}" ${d === recommended ? 'selected' : ''}>${escapeHtml(d.drive)} · ${escapeHtml(d.free_label || '—')} свободно${marks}</option>`;
        }).join('');
        const targetRoot = (recommended && recommended.target_root) || (recommended ? `${recommended.drive}\\NOVA-Minecraft` : '');
        const combosHtml = combos
            .map((c) => `<option value="${escapeHtml(c.value)}">${escapeHtml(c.label)}</option>`)
            .join('');
        openModal({
            title: '+ Создать сборку',
            body: `
                <div class="form-group">
                    <label class="form-label">Название сборки</label>
                    <input type="text" class="form-input" id="cb-name" placeholder="Моя сборка" maxlength="80">
                </div>
                <div class="form-group">
                    <label class="form-label">Версия и ядро</label>
                    <select class="form-input" id="cb-combo">${combosHtml}</select>
                </div>
                <div class="form-group">
                    <label class="form-label">Диск для установки сборки</label>
                    <select class="form-input" id="cb-disk">${diskOptions}</select>
                </div>
                <p class="form-hint">Сборка сохранится в ${escapeHtml(targetRoot)}\\profiles\\… — моды, шейдеры и ресурсы будут лежать на выбранном диске. Если версия ещё не установлена — ядро и Minecraft скачаются автоматически.</p>
            `,
            footer: `<button class="btn btn-outline" data-modal="cancel">Отмена</button><button class="btn btn-primary" id="cb-save">Создать</button>`,
        });
        if (preset && combos.some((c) => c.value === preset)) $('#cb-combo').value = preset;
        $('#cb-save').addEventListener('click', async () => {
            const name = $('#cb-name').value.trim();
            const [loader, mcVersion] = String($('#cb-combo').value || '').split('|');
            const disk = $('#cb-disk') ? $('#cb-disk').value : '';
            const result = await requestProfileChange('create_build', name, mcVersion, loader, '', disk);
            if (!result) return;
            if (!result.ok) {
                if (result.started) {
                    resolveModal(false);
                    setStatus('Создание сборки…', `${UNIFIED_NAMES[loader] || loader} ${mcVersion}`, 'busy');
                    toast('Создаю сборку: сначала установлю выбранную версию…', 'info');
                    return;
                }
                toast(result.message || 'Не удалось создать сборку', 'error');
                return;
            }
            resolveModal(false);
            toast(`Сборка «${result.build.name}» создана`, 'success');
            applyProfileResult(result);
            refreshBuildsUi();
        });
    }

    function refreshBuildsUi() {
        const requestId = ++state.buildsRequestId;
        const profileRequestId = state.profileRequestId;
        call('get_builds').then((r) => {
            if (!r.ok || requestId !== state.buildsRequestId || profileRequestId !== state.profileRequestId) return;
            const activeId = r.active_id || '';
            const activeChanged = activeId !== state.activeBuildId;
            state.activeBuildId = activeId;
            $('#stat-total-builds').textContent = r.total || 0;
            $('#stat-total-playtime').textContent = playtimeLabel(r.total_playtime);
            state.builds = r.builds || [];
            renderBuildsGrid(state.builds, activeId);
            renderVersions();
            if (activeChanged) {
                renderHome();
                renderSidebar();
                refreshModsForBuild(true);
            }
        });
    }

    async function openBuildManage(buildId, buildName) {
        const buildsResult = await call('get_builds');
        if (!buildsResult || !buildsResult.ok) return;
        const build = (buildsResult.builds || []).find((b) => b.id === buildId);
        if (!build) return;
        const summaryResult = await call('get_build_content_summary', buildId);
        const summary = (summaryResult && summaryResult.summary) || {};
        await ensureCombinedSupport();
        const combos = unifiedComboOptions();
        const current = `${build.loader || 'vanilla'}|${build.mc_version || ''}`;
        if (!combos.some((c) => c.value === current)) {
            combos.unshift({ value: current, label: `${build.loader_name || 'Vanilla'} ${build.mc_version || ''}` });
        }
        const combosHtml = combos
            .map((c) => `<option value="${escapeHtml(c.value)}" ${c.value === current ? 'selected' : ''}>${escapeHtml(c.label)}</option>`)
            .join('');
        const coverUrl = coverForBuild(build);
        const rows = Object.keys(MODS_CONTENT).map((type) => {
            const meta = MODS_CONTENT[type];
            const info = summary[type] || { total: 0, disabled: 0, path: `profiles\\${buildId}\\${meta.folder}` };
            const note = info.disabled ? ` · выключено ${info.disabled}` : '';
            return `
                <div class="bm-content-row">
                    <span class="bm-content-count">${Number(info.total) || 0}</span>
                    <span class="bm-content-copy">
                        <strong>${meta.label}</strong>
                        <span class="bm-content-path">${escapeHtml(info.path || '')}${note}</span>
                    </span>
                    <span class="bm-content-actions">
                        <button class="btn btn-secondary btn-sm" type="button" data-bm-folder="${type}">Папка</button>
                        <button class="btn btn-secondary btn-sm" type="button" data-bm-catalog="${type}">Каталог</button>
                    </span>
                </div>`;
        }).join('');
        openModal({
            title: `Управление: ${escapeHtml(buildName)}`,
            body: `
                <div class="form-group">
                    <label class="form-label">Название</label>
                    <input type="text" class="form-input" id="bm-name" maxlength="80" value="${escapeHtml(build.name || '')}">
                </div>
                <div class="form-group">
                    <label class="form-label">Версия и ядро</label>
                    <select class="form-input" id="bm-combo">${combosHtml}</select>
                </div>
                <div class="form-group">
                    <span class="form-label">Обложка</span>
                    <div class="bm-cover-row">
                        <div class="bm-cover-preview" id="bm-cover-preview" style="${coverUrl ? `background-image:url('${escapeHtml(coverUrl)}')` : ''}"></div>
                        <button class="btn btn-secondary btn-sm" id="bm-cover">Выбрать картинку</button>
                    </div>
                </div>
                <div class="form-group"><span class="form-label">Время в игре</span><span class="form-value">${playtimeLabel(build.playtime)}</span></div>
                <div class="form-group">
                    <span class="form-label">Содержимое этой сборки</span>
                    <div class="bm-content-list" id="bm-content-list">${rows}</div>
                </div>
                <p class="form-hint" id="bm-hint">${build.installed ? 'Сборка установлена.' : 'Выбранное ядро будет установлено при сохранении.'}</p>
            `,
            footer: `
                <button class="btn btn-secondary" id="bm-open-build-dir">Папка сборки</button>
                <button class="btn btn-primary" id="bm-save">Сохранить</button>
                <button class="btn btn-danger" id="bm-delete">Удалить</button>
            `,
        });
        $('#bm-cover').addEventListener('click', async () => {
            const result = await call('set_build_cover', buildId);
            if (result.ok) {
                $('#bm-cover-preview').style.backgroundImage = `url('${escapeHtml(result.cover || '')}')`;
                toast('Обложка обновлена', 'success');
            } else {
                toast(result.message || 'Обложка не выбрана', 'info');
            }
        });
        $('#bm-open-build-dir').addEventListener('click', () => { resolveModal(false); openBuildDir(buildId); });
        $$('#bm-content-list [data-bm-folder]').forEach((button) => {
            button.addEventListener('click', async () => {
                const result = await call('open_build_mods', buildId, button.dataset.bmFolder);
                if (!result.ok) toast(result.message || 'Папка не открыта', 'error');
            });
        });
        $$('#bm-content-list [data-bm-catalog]').forEach((button) => {
            button.addEventListener('click', async () => {
                resolveModal(false);
                state.mods.mode = 'search';
                state.mods.contentType = button.dataset.bmCatalog;
                if (state.activeBuildId !== buildId) await selectBuild(buildId);
                else refreshModsForBuild(true);
                navigate('mods');
            });
        });
        $('#bm-save').addEventListener('click', async () => {
            const name = $('#bm-name').value.trim();
            const [loader, mcVersion] = String($('#bm-combo').value || '').split('|');
            const result = await call('update_build', buildId, name, mcVersion, loader);
            resolveModal(false);
            if (result.ok) {
                toast(`Сборка «${result.build.name}» обновлена`, 'success');
                applyProfileResult(result);
                refreshBuildsUi();
                if (!result.build.installed) {
                    setStatus('Установка ядра…', `${result.build.loader_name || loader} ${result.build.mc_version || mcVersion}`, 'busy');
                }
            } else {
                toast(result.message || 'Не удалось обновить сборку', 'error');
            }
        });
        $('#bm-delete').addEventListener('click', async () => {
            const build = state.builds.find((item) => item.id === buildId) || {};
            const versionLabel = build.installed_id || build.mc_version || '';
            const choice = await chooseBuildDeletion(buildName, versionLabel);
            if (!choice) return;
            resolveModal(false);
            const result = await call('delete_build', buildId, choice === 'build_version');
            if (result.ok) {
                toast(result.removed_version ? 'Сборка и файлы версии удалены' : 'Сборка удалена', 'success');
                if (result.version_note) toast(result.version_note, 'info', 5200);
                applyProfileResult(result);
                refreshBuildsUi();
            } else {
                toast(result.message || 'Не удалось удалить', 'error');
            }
        });
    }

    function openBuildContextMenu(event, buildId, buildName) {
        openModal({
            title: escapeHtml(buildName),
            body: `<p class="form-hint">Выберите действие со сборкой.</p>`,
            footer: `
                <button class="btn btn-primary" id="ccm-play">Играть</button>
                <button class="btn btn-secondary" id="ccm-manage">Настроить</button>
                <button class="btn btn-secondary" id="ccm-mods">Папка модов</button>
                <button class="btn btn-danger" id="ccm-delete">Удалить</button>
            `,
        });
        $('#ccm-play').addEventListener('click', async () => {
            resolveModal(false);
            await selectBuild(buildId);
            onPlay();
        });
        $('#ccm-manage').addEventListener('click', () => { resolveModal(false); openBuildManage(buildId, buildName); });
        $('#ccm-mods').addEventListener('click', () => { resolveModal(false); openBuildMods(buildId); });
        $('#ccm-delete').addEventListener('click', async () => {
            resolveModal(false);
            const build = state.builds.find((item) => item.id === buildId) || {};
            const versionLabel = build.installed_id || build.mc_version || '';
            const choice = await chooseBuildDeletion(buildName, versionLabel);
            if (!choice) return;
            const result = await call('delete_build', buildId, choice === 'build_version');
            if (result.ok) {
                toast(result.removed_version ? 'Сборка и файлы версии удалены' : 'Сборка удалена', 'success');
                if (result.version_note) toast(result.version_note, 'info', 5200);
                applyProfileResult(result);
                refreshBuildsUi();
            } else {
                toast(result.message || 'Не удалось удалить', 'error');
            }
        });
    }

    async function openBuildDir(buildId) {
        const result = await call('open_build_dir', buildId);
        if (!result.ok) toast(result.message || 'Не удалось открыть папку сборки', 'error');
    }

    async function openBuildMods(buildId) {
        const result = await call('open_build_mods', buildId);
        if (!result.ok) toast(result.message || 'Не удалось открыть папку модов', 'error');
    }

    function openChangeSkin() {
        navigate('skins');
    }

    function setChip(id, text, className) {
        const chip = document.getElementById(id);
        if (!chip) return;
        chip.textContent = text;
        chip.className = className;
    }

    // ---------------------------------------------------------------- status

    function setStatus(title, detail, kind = 'idle') {
        const dot = $('#status-dot');
        if (dot) dot.className = `status-dot ${kind}`;
        const titleNode = $('#status-title');
        if (titleNode) titleNode.textContent = title;
        const detailNode = $('#status-detail');
        if (detailNode && detail !== undefined) detailNode.textContent = detail || '';
        if (kind !== 'busy') {
            const percent = $('#status-percent');
            const fill = $('#progress-fill');
            if (percent) percent.textContent = '';
            if (fill) fill.style.width = '0%';
        }
        mirrorCompactStatus();
    }

    // Компактный пульт показывает тот же прогресс, что и большой статус-блок.
    function mirrorCompactStatus() {
        const box = $('#compact-status');
        if (!box) return;
        const title = $('#status-title');
        const percent = $('#status-percent');
        const fill = $('#progress-fill');
        const label = $('#compact-status-label');
        const out = $('#compact-status-percent');
        const bar = $('#compact-status-fill');
        if (label && title) label.textContent = title.textContent;
        if (out && percent) out.textContent = percent.textContent;
        if (bar && fill) bar.style.width = fill.style.width || '0%';
        box.classList.toggle('is-active', Boolean(percent && percent.textContent));
    }

    function setPlayLabel() {
        const button = $('#play-button');
        if (!button) return;
        const key = state.gameRunning ? 'Minecraft уже запущен'
            : state.busy ? 'Идёт установка или проверка'
                : 'Играть';
        button.setAttribute('aria-label', key);
        button.title = (window.I18N && window.I18N.t(key)) || key;
        const label = $('#play-label');
        if (label) {
            label.textContent = state.gameRunning
                ? 'Запущено'
                : state.busy
                    ? 'Подождите…'
                    : ((window.I18N && window.I18N.t('Играть')) || 'Играть');
        }
    }

    async function onCancelTask() {
        // Отмена должна быть мгновенной на глазах: сначала гасим все шкалы,
        // потом просим бэкенд прервать загрузку.
        state.cancelHoldUntil = Date.now() + 5000;
        hideAllProgressUI();
        const result = await call('cancel_download');
        if (!result.ok) {
            state.cancelHoldUntil = 0;
            toast(result.message || 'Не удалось отменить загрузку', 'error');
            return;
        }
        toast('Загрузка отменена', 'warning');
    }

    function hideAllProgressUI() {
        if (progressHideTimer) {
            window.clearTimeout(progressHideTimer);
            progressHideTimer = null;
        }
        state.busy = false;
        state.cancellable = false;
        hideProgressPanel();
        const home = $('#btn-cancel-task-home');
        if (home) home.hidden = true;
        const version = $('#btn-cancel-task-version');
        if (version) version.hidden = true;
        const panel = $('#versions-progress');
        if (panel) panel.hidden = true;
        const dot = $('#status-dot');
        if (dot) dot.className = 'status-dot idle';
        state.downloads = (state.downloads || []).map((item) => (item.state === 'active'
            ? { ...item, state: 'cancelled', message: 'Загрузка отменена' }
            : item));
        state.activeDownload = null;
        state.mods.installing = null;
        renderDownloadsCount();
        updateInstallProgress();
        setStatus('Загрузка отменена', 'Можно запустить или установить что-нибудь снова.', 'idle');
        setPlayLabel();
        if (state.mods.mode === 'downloads') {
            state.downloadsSignature = '';
            if (state.page === 'mods') renderMods();
        }
    }

    function applyTaskControls(status) {
        const cancellable = Boolean(status.cancellable);
        state.cancellable = cancellable;
        const home = $('#btn-cancel-task-home');
        if (home) home.hidden = !cancellable;
        const panel = $('#versions-progress');
        if (panel) {
            const show = Boolean(status.busy) && ['install', 'loader', 'java'].includes(status.task);
            panel.hidden = !show;
            if (show) {
                const percent = Math.round((status.percent || 0) * 100);
                const label = $('#versions-progress-label');
                if (label) label.textContent = status.status || 'Загрузка…';
                const out = $('#versions-progress-percent');
                if (out) out.textContent = status.maximum > 0 ? `${percent}%` : '';
                const fill = $('#versions-progress-fill');
                if (fill) fill.style.width = `${percent}%`;
                const cancel = $('#btn-cancel-task-version');
                if (cancel) cancel.hidden = !cancellable;
            }
        }
    }

    function applyDownloads(items) {
        state.downloads = items;
        const active = items.find((item) => item.state === 'active') || null;
        state.activeDownload = active;
        renderDownloadsCount();
        updateInstallProgress();
        if (state.mods.installing && !active && !state.busy) {
            state.mods.installing = null;
            if (state.page === 'mods') renderMods();
        }
        if (state.mods.mode === 'downloads') {
            const signature = JSON.stringify(items);
            if (signature !== state.downloadsSignature) {
                state.downloadsSignature = signature;
                renderMods();
            }
        }
    }

    // Шкала «Выполняется задача… 100%» не должна висеть как вечный рекорд:
    // показываем финальный процент полторы секунды и убираем панель.
    let progressHideTimer = null;
    function hideProgressPanel() {
        const bar = $('#progress-bar');
        if (bar) bar.hidden = true;
        const percent = $('#status-percent');
        if (percent) percent.textContent = '';
        const fill = $('#progress-fill');
        if (fill) fill.style.width = '0%';
        const panel = $('#versions-progress');
        if (panel) panel.hidden = true;
        mirrorCompactStatus();
    }

    function scheduleProgressHide() {
        if (progressHideTimer) window.clearTimeout(progressHideTimer);
        progressHideTimer = window.setTimeout(() => {
            progressHideTimer = null;
            if (state.busy) return;
            hideProgressPanel();
        }, 1500);
    }

    function applyStatus(status) {
        // Короткое «удержание» после отмены: рабочий поток ещё может несколько
        // тактов отвечать busy=true, но шкала уже не должна возвращаться.
        if (Date.now() < state.cancelHoldUntil) {
            if (status.busy) status = { ...status, busy: false, cancellable: false };
            else state.cancelHoldUntil = 0;
        }
        const wasBusy = state.busy;
        state.busy = Boolean(status.busy);
        state.gameRunning = Boolean(status.game_running);
        state.task = status.task || '';
        applyDownloads(status.downloads || []);
        applyTaskControls(status);
        if (!state.busy) {
            // После задачи шкалу показываем полторы секунды, в покое её нет вовсе.
            if (wasBusy) scheduleProgressHide();
            else hideProgressPanel();
        }
        if (status.event && status.event.id !== state.lastEventId) {
            state.lastEventId = status.event.id;
            handleEvent(status.event);
        }
        if (state.busy) {
            if (progressHideTimer) {
                window.clearTimeout(progressHideTimer);
                progressHideTimer = null;
            }
            const bar = $('#progress-bar');
            if (bar) bar.hidden = false;
            const dot = $('#status-dot');
            if (dot) dot.className = 'status-dot busy';
            $('#status-title').textContent = state.task === 'launch' ? 'Запуск Minecraft…' : 'Выполняется задача…';
            $('#status-detail').textContent = status.status || 'Подготовка…';
            const percent = Math.round((status.percent || 0) * 100);
            $('#status-percent').textContent = status.maximum > 0 ? `${percent}%` : '';
            $('#progress-fill').style.width = `${percent}%`;
            mirrorCompactStatus();
        } else if (state.gameRunning) {
            const detail = status.game_line
                ? String(status.game_line).slice(0, 140)
                : (status.status_detail || 'Игра работает в отдельном процессе.');
            setStatus('Minecraft запущен', detail, 'game');
        } else {
            setStatus(status.status_title, status.status_detail, status.status_kind || 'idle');
        }
        if (status.server) renderServer(status.server);
        if (status.friends) {
            const signature = JSON.stringify(status.friends);
            if (signature !== state.friendsSignature) {
                state.friendsSignature = signature;
                renderFriends();
            }
        }
        if (state.page === 'home') {
            const hint = $('#play-hint');
            if (hint && !state.busy && !state.gameRunning && state.profile) {
                hint.textContent = state.profile.installed ? 'Всё готово к запуску' : 'Будет установлена при запуске';
            }
            setPlayLabel();
        }
    }

    function startPolling() {
        const loop = async () => {
            if (state.ready) {
                try {
                    const status = await call('get_status');
                    if (status.ok) applyStatus(status);
                } catch (error) { /* the window may be closing */ }
            }
            window.setTimeout(loop, 300);
        };
        loop();
    }

    async function handleEvent(event) {
        if (!event) return;
        const kind = event.kind || '';
        const message = event.message || '';
        if (!event.ok) {
            toast(message || 'Операция завершилась ошибкой', 'error', 6500);
        } else if (kind !== 'game_exit' && kind !== 'versions' && kind !== 'builds' && kind !== 'playtime' && kind !== 'account') {
            toast(message || 'Готово', 'success');
        }
        if (kind === 'account') {
            const payload = Object.assign({}, event.data || {}, { ok: true });
            applyAccountPayload(payload);
            if (message) toast(message, 'success');
            return;
        }
        if (kind === 'playtime') {
            refreshBuildsUi();
            if (event.data && event.data.final && message) toast(message, 'success');
            return;
        }
        if (kind === 'versions') {
            if (event.ok && event.data && event.data.versions) {
                state.versions = event.data.versions;
                renderVersions();
                renderHome();
            }
            return;
        }
        if (kind === 'game_exit') {
            toast(message, event.ok ? 'success' : 'error');
        }
        if (kind === 'builds') {
            refreshBuildsUi();
            if (event.data && event.data.pack && state.mods.contentType === 'modpack' && state.mods.mode === 'search') {
                searchMods(true);
            }
        }
        if (kind === 'skin_applied') {
            if (event.data && event.data.skin) {
                state.appliedSkin = event.data.skin;
                state.currentSkin = event.data.skin;
                state.skinCache.set(event.data.skin.id, event.data.skin);
                renderSkinPreview();
            }
        }
        await syncAll();
    }

    async function syncAll() {
        const requestId = ++state.syncRequestId;
        const profileRequestId = state.profileRequestId;
        const previousModsContext = modsContextKey();
        try {
            const [versions, system, friends] = await Promise.all([
                call('get_versions'),
                call('get_system'),
                call('get_friends'),
            ]);
            if (requestId !== state.syncRequestId || profileRequestId !== state.profileRequestId) return;
            if (versions.ok) {
                state.versions = versions.versions || state.versions;
                state.profiles = versions.profiles || state.profiles;
                state.profile = versions.selected || state.profile;
                state.activeBuildId = versions.active_id || state.activeBuildId;
                state.favorites = versions.favorites || state.favorites;
            }
            if (system.ok) state.system = system.system;
            if (friends.ok) state.friends = Object.assign(state.friends, friends.friends || {});
            renderHome();
            renderVersions();
            renderSettings();
            renderFriends();
            renderSidebar();
            if (previousModsContext !== modsContextKey()) refreshModsForBuild(true);
        } catch (error) {
            console.warn('syncAll', error);
        }
    }

    // -------------------------------------------------------------- home actions

    async function onPlay() {
        if (state.busy) {
            toast('Подождите, сейчас выполняется другая задача.', 'warning');
            return;
        }
        if (state.gameRunning) {
            setStatus('Minecraft уже запущен', 'Игра работает в отдельном процессе.', 'game');
            return;
        }
        const result = await call('play');
        if (!result.ok) {
            if (result.need_page === 'versions') navigate('versions');
            toast(result.message || 'Не удалось запустить игру', 'error', 6000);
            return;
        }
        setStatus('Запуск Minecraft…', 'Проверка файлов и Java может занять время.', 'busy');
    }

    async function saveNickname(value) {
        const result = await call('save_nickname', value);
        if (!result.ok) {
            toast(result.message || 'Проверьте никнейм', 'error');
            return;
        }
        state.account.nickname = result.nickname;
        state.account.history = result.history || [];
        state.account.avatar = result.avatar || '';
        renderAccount();
        renderHome();
        renderFriends();
    }

    function onGlobalAction(event) {
        const button = event.target.closest('[data-action]');
        if (!button) return;
        const action = button.dataset.action;
        if (action === 'open-settings') navigate('settings');
        else if (action === 'open-game-dir') call('open_game_dir');
        else if (action === 'open-mods') call('open_mods');
        else if (action === 'open-logs') call('open_logs');
        else if (action === 'open-config') call('open_config');
        else if (action === 'check-java') onCheckJava();
        else if (action === 'open-server-folder') call('open_server_folder');
        else if (action === 'open-server-mods') call('open_server_mods');
    }

    async function onCheckJava() {
        if (state.busy) {
            toast('Подождите, сейчас выполняется другая задача.', 'warning');
            return;
        }
        const result = await call('install_java');
        if (!result.ok) {
            toast(result.message || 'Не удалось проверить Java', 'error', 6000);
            return;
        }
        setStatus('Проверка Java…', 'Java 8/17/21 скачивается автоматически при необходимости.', 'busy');
    }

    // ----------------------------------------------------------------- versions

    function onSnapshotsToggle(event) {
        state.showSnapshots = Boolean(event.target.checked);
        state.versionOffset = 0;
        call('set_setting', 'show_snapshots', state.showSnapshots);
        renderVersions();
    }

    function onVersionSearch(event) {
        state.versionQuery = event.target.value;
        state.versionOffset = 0;
        renderVersions();
    }

    function onVersionFilterClick(event) {
        const button = event.target.closest('[data-loader], [data-era]');
        if (!button) return;
        if (button.dataset.loader) state.versionLoader = button.dataset.loader;
        if (button.dataset.era) state.versionEra = button.dataset.era;
        state.versionOffset = 0;
        renderVersions();
    }

    function matchesVersionEra(version) {
        if (state.versionEra === 'all') return true;
        const match = String(version || '').match(/^(\d+)\.(\d+)/);
        if (!match) return false;
        const major = Number(match[1]);
        const minor = Number(match[2]);
        if (state.versionEra === '1.21+') return major > 1 || minor >= 21;
        if (state.versionEra === '1.20') return major === 1 && minor === 20;
        if (state.versionEra === '1.16-1.19') return major === 1 && minor >= 16 && minor <= 19;
        if (state.versionEra === '1.8-1.12') return major === 1 && minor >= 8 && minor <= 12;
        if (state.versionEra === '1.0-1.7') return major === 1 && minor <= 7;
        return true;
    }

    function mcAtLeast(version, reference) {
        const nums = (String(version || '').match(/\d+/g) || []).map(Number);
        for (let i = 0; i < reference.length; i += 1) {
            const value = nums[i] || 0;
            if (value !== reference[i]) return value > reference[i];
        }
        return true;
    }

    function combinedComboAllowed(loader, mc) {
        if (!combinedSupport) return true;
        if (loader === 'optifine') return combinedSupport.optifine.has(mc);
        if (loader === 'forgeoptifine') return combinedSupport.forgeoptifine.has(mc);
        if (loader === 'fabricoptifine') return combinedSupport.fabricoptifine.has(mc);
        return true;
    }

    async function ensureCombinedSupport() {
        if (combinedSupportRequested) return;
        combinedSupportRequested = true;
        try {
            const result = await call('get_combined_support');
            if (result.ok) {
                combinedSupport = {
                    optifine: new Set(result.optifine || []),
                    forgeoptifine: new Set(result.forgeoptifine || []),
                    fabricoptifine: new Set(result.fabricoptifine || []),
                };
                renderVersions();
            } else {
                combinedSupportRequested = false;
            }
        } catch (error) {
            combinedSupportRequested = false;
        }
    }

    function isVersionSelected(entry) {        const profile = state.profile;
        if (!profile) return false;
        if ((profile.loader || 'vanilla') === 'vanilla') {
            return profile.mc_version === entry.id || profile.installed_id === entry.id;
        }
        return Boolean(entry.installed) && profile.installed_id === entry.id;
    }

    // Единый список версий и ядер (как в TLauncher): сначала всё установленное,
    // затем релизы × ядра (Vanilla/Fabric/Forge/NeoForge/Quilt/OptiFine),
    // снапшоты — только при включённом переключателе.
    function unifiedEntries() {
        const installedRows = [];
        const seen = new Set();
        for (const profile of state.profiles) {
            const loader = (profile.loader || 'vanilla').toLowerCase();
            const mc = (profile.mc_version || '').toLowerCase();
            const key = `${loader}|${mc}`;
            if (seen.has(key)) continue;
            seen.add(key);
            installedRows.push({
                kind: 'profile',
                loader,
                mc: profile.mc_version || '',
                installedId: profile.installed_id,
                label: profile.label || '',
                loaderVersion: profile.loader_version || '',
                installed: true,
            });
        }
        const releases = state.versions.filter((entry) => entry.type === 'release');
        const combos = [];
        for (const entry of releases) {
            for (const loader of UNIFIED_LOADERS) {
                if (seen.has(`${loader}|${entry.id.toLowerCase()}`)) continue;
                if ((loader === 'optifine' || loader === 'forgeoptifine' || loader === 'fabricoptifine')
                    && !combinedComboAllowed(loader, entry.id)) continue;
                combos.push({ kind: 'combo', loader, mc: entry.id, installed: false });
            }
        }
        if (state.showSnapshots) {
            for (const entry of state.versions) {
                if (entry.type !== 'snapshot') continue;
                if (seen.has(`vanilla|${entry.id.toLowerCase()}`)) continue;
                combos.push({ kind: 'combo', loader: 'vanilla', mc: entry.id, installed: false, snapshot: true });
            }
        }
        return { installedRows, combos };
    }

    function filterUnified(items, query) {
        return items.filter((item) => {
            if (state.versionLoader !== 'all' && item.loader !== state.versionLoader) return false;
            if (!matchesVersionEra(item.mc)) return false;
            if (!query) return true;
            return `${UNIFIED_NAMES[item.loader] || item.loader} ${item.mc} ${item.label || ''}`
                .toLowerCase()
                .includes(query);
        });
    }

    function buildCountForInstalled(installedId) {
        if (!installedId) return 0;
        return state.builds.filter((build) => String(build.installed_id || '') === installedId).length;
    }

    const TRASH_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16"></path><path d="M9 7V4h6v3"></path><path d="M6 7l1 13h10l1-13"></path></svg>';

    function unifiedRowHtml(item) {
        const loader = item.loader;
        const name = `${UNIFIED_NAMES[loader] || loader} ${item.mc}`;
        const selected = item.kind === 'profile'
            ? Boolean(state.profile && state.profile.installed_id === item.installedId)
            : false;
        const favoriteKey = `${loader}:${item.kind === 'profile' ? item.installedId : item.mc}`;
        const favorite = state.favorites.includes(favoriteKey);
        const comboId = `${loader}|${item.mc}`;
        const meta = item.kind === 'profile'
            ? `<span class="version-badge ${loaderBadge(loader)}">${UNIFIED_NAMES[loader] || loader}</span>${item.loaderVersion ? `<span>${escapeHtml(item.loaderVersion)}</span>` : ''}`
            : `<span class="version-badge ${loaderBadge(loader)}">${UNIFIED_NAMES[loader] || loader}</span>${item.snapshot ? '<span>снапшот</span>' : ''}`;
        const hasBuild = item.installed && buildCountForInstalled(item.installedId) > 0;
        const mainAction = item.installed
            ? (hasBuild
                ? `<button class="btn btn-primary btn-sm" data-select-combo="${escapeHtml(comboId)}">Выбрать</button>`
                : `<button class="btn btn-outline btn-sm" data-create-combo="${escapeHtml(comboId)}">Создать сборку</button>`)
            : `<button class="btn btn-outline btn-sm" data-install-combo="${escapeHtml(comboId)}">Установить</button>`;
        const removeAction = item.installed
            ? `<button class="icon-btn icon-btn-danger" data-delete-version="${escapeHtml(item.installedId)}" title="Удалить версию с диска" aria-label="Удалить версию">${TRASH_SVG}</button>`
            : '';
        return `<div class="version-row ${selected ? 'selected' : ''}" ${item.kind === 'profile' ? `data-profile="${escapeHtml(item.installedId)}"` : `data-combo="${escapeHtml(comboId)}"`} data-combo-installed="${item.installed ? '1' : '0'}">
            <div class="version-icon ${iconClass(loader)}">${loaderIconSvg(loader)}</div>
            <div class="version-info">
                <div class="version-name">${escapeHtml(name)}</div>
                <div class="version-meta">
                    ${meta}
                    ${item.installed ? '<span class="version-badge badge-installed">Установлена</span>' : ''}
                    ${favorite ? '<span class="version-badge badge-favorite">★</span>' : ''}
                </div>
            </div>
            <div class="version-actions">
                <button class="icon-btn ${favorite ? 'active' : ''}" data-fav-combo="${escapeHtml(comboId)}" data-fav-installed="${item.kind === 'profile' ? escapeHtml(item.installedId) : ''}" title="★ В избранное" aria-label="В избранное">${favorite ? '★' : '☆'}</button>
                ${mainAction}
                ${removeAction}
            </div>
        </div>`;
    }

    function versionRowHtml(entry, options = {}) {
        const selected = isVersionSelected(entry);
        const installed = Boolean(entry.installed);
        const favoriteKey = `vanilla:${entry.id}`;
        const favorite = state.favorites.includes(favoriteKey);
        const type = entry.type === 'release' ? 'Релиз' : 'Снапшот';
        return `<div class="version-row ${selected ? 'selected' : ''}" data-version="${escapeHtml(entry.id)}">
            <div class="version-icon ${iconClass('vanilla')}">${loaderIconSvg('vanilla')}</div>
            <div class="version-info">
                <div class="version-name">${escapeHtml(entry.id)}</div>
                <div class="version-meta">
                    <span>${type} · ${escapeHtml(entry.date_label || '')}</span>
                    <span class="version-badge badge-vanilla">Vanilla</span>
                    ${installed ? '<span class="version-badge badge-installed">Установлена</span>' : ''}
                    ${favorite ? '<span class="version-badge badge-favorite">★</span>' : ''}
                </div>
            </div>
            <div class="version-actions">
                <button class="icon-btn ${favorite ? 'active' : ''}" data-fav-version="${escapeHtml(entry.id)}" title="★ В избранное" aria-label="В избранное">${favorite ? '★' : '☆'}</button>
                ${installed
                    ? `<button class="btn btn-primary btn-sm" data-select-version="${escapeHtml(entry.id)}">Выбрать</button>`
                    : `<button class="btn btn-outline btn-sm" data-install-version="${escapeHtml(entry.id)}">Установить</button>`}
            </div>
        </div>`;
    }

    function profileRowHtml(profile) {
        const selected = Boolean(state.profile && state.profile.installed_id === profile.installed_id);
        const favoriteKey = `${profile.loader}:${profile.installed_id}`;
        const favorite = state.favorites.includes(favoriteKey);
        const loader = (profile.loader || 'vanilla').toLowerCase();
        return `<div class="version-row profile-row ${selected ? 'selected' : ''}" data-profile="${escapeHtml(profile.installed_id)}">
            <div class="version-icon ${iconClass(loader)}">${loaderIconSvg(loader)}</div>
            <div class="version-info">
                <div class="version-name">${escapeHtml(profile.label || profile.installed_id)}</div>
                <div class="version-meta">
                    <span>Minecraft ${escapeHtml(profile.mc_version || profile.installed_id)}</span>
                    <span class="version-badge ${loaderBadge(loader)}">${loaderLabel(loader)}</span>
                    ${profile.loader_version ? `<span>${escapeHtml(profile.loader_version)}</span>` : ''}
                    ${favorite ? '<span class="version-badge badge-favorite">★</span>' : ''}
                </div>
            </div>
            <div class="version-actions">
                <button class="icon-btn ${favorite ? 'active' : ''}" data-fav-profile="${escapeHtml(profile.installed_id)}" title="★ В избранное" aria-label="В избранное">${favorite ? '★' : '☆'}</button>
                <button class="btn btn-primary btn-sm" data-select-profile="${escapeHtml(profile.installed_id)}">Выбрать</button>
            </div>
        </div>`;
    }

    function favoriteVersionItems() {
        const profilesById = new Map(state.profiles.map((profile) => [profile.installed_id, profile]));
        const versionsById = new Map(state.versions.map((entry) => [entry.id, entry]));
        const seen = new Set();
        const items = [];
        for (const key of state.favorites) {
            const [loader, installedId] = splitKey(key);
            if (!installedId) continue;
            const profile = profilesById.get(installedId);
            if (profile && (profile.loader || 'vanilla').toLowerCase() === loader) {
                if (!seen.has(installedId)) {
                    seen.add(installedId);
                    items.push({ kind: 'profile', item: profile });
                }
                continue;
            }
            if (loader === 'vanilla') {
                const entry = versionsById.get(installedId);
                if (entry && !seen.has(installedId)) {
                    seen.add(installedId);
                    items.push({ kind: 'version', item: entry });
                }
            }
        }
        return items;
    }

    function renderVersionFavorites() {
        const wrap = $('#version-favorites');
        if (!wrap) return;
        const items = favoriteVersionItems();
        if (!items.length) {
            wrap.innerHTML = '';
            wrap.style.display = 'none';
            return;
        }
        wrap.style.display = 'block';
        wrap.innerHTML = `
            <div class="favorites-header">
                <span class="favorites-title">★ Избранное</span>
                <span class="favorites-subtitle">Закреплённые сборки — выбор в один клик.</span>
            </div>
            <div class="favorites-list">
                ${items.map(({ kind, item }) => (kind === 'profile' ? profileRowHtml(item) : versionRowHtml(item))).join('')}
            </div>`;
    }

    function renderVersions() {
        renderVersionFavorites();
        syncSnapshotsToggle();
        syncVersionFilters();
        renderSelectedBuild();
        ensureCombinedSupport();
        const list = $('#versions-list');
        if (!list) return;
        const query = state.versionQuery.trim().toLowerCase();
        const { installedRows, combos } = unifiedEntries();
        const installed = filterUnified(installedRows, query);
        const available = filterUnified(combos, query);
        const total = installed.length + available.length;
        const merged = [...installed, ...available];
        const shown = merged.slice(0, Math.max(PAGE_SIZE_VERSIONS, state.versionOffset + PAGE_SIZE_VERSIONS));
        $('#versions-count').textContent = total
            ? `Найдено версий: ${total} · показано ${shown.length}`
            : 'Ничего не найдено';
        $('#versions-hint').textContent = '';
        $('#btn-versions-more').style.display = total > shown.length ? '' : 'none';
        list.innerHTML = shown.length
            ? shown.map((item) => unifiedRowHtml(item)).join('')
            : `<div class="empty-state"><div class="empty-icon">◌</div><div class="empty-title">Версии не найдены</div><div class="empty-text">Измените запрос или обновите список версий.</div></div>`;
    }

    function syncSnapshotsToggle() {
        const toggle = $('#snapshots-toggle');
        if (toggle) toggle.checked = Boolean(state.showSnapshots);
    }

    function syncVersionFilters() {
        $$('#versions-loader-filter [data-loader]').forEach((button) => {
            const active = button.dataset.loader === state.versionLoader;
            button.classList.toggle('active', active);
            button.setAttribute('aria-pressed', String(active));
        });
        $$('#versions-era-filter [data-era]').forEach((button) => {
            const active = button.dataset.era === state.versionEra;
            button.classList.toggle('active', active);
            button.setAttribute('aria-pressed', String(active));
        });
    }

    function renderSelectedBuild() {
        const name = $('#versions-selected-build');
        const meta = $('#versions-selected-meta');
        if (!name || !meta) return;
        const profile = state.profile;
        if (!profile) {
            name.textContent = 'Сборка не выбрана';
            meta.textContent = 'Minecraft · Vanilla';
            return;
        }
        const loader = String(profile.loader || 'vanilla').toLowerCase();
        name.textContent = profile.label || profile.installed_id || profile.mc_version || 'Сборка не выбрана';
        meta.textContent = `Minecraft ${profile.mc_version || profile.installed_id || '—'} · ${UNIFIED_NAMES[loader] || loader}`;
    }

    async function applyProfileResult(result) {
        state.profile = result.profile || state.profile;
        state.activeBuildId = result.active_id || state.activeBuildId;
        renderHome();
        renderSidebar();
        renderVersions();
        refreshModsForBuild(true);
    }

    async function onVersionsClick(event) {
        const favCombo = event.target.closest('[data-fav-combo]');
        if (favCombo) {
            event.stopPropagation();
            const [loader, mc] = String(favCombo.dataset.favCombo || '').split('|');
            const installedId = favCombo.dataset.favInstalled || '';
            const key = installedId ? `${loader}:${installedId}` : `${loader}:${mc}`;
            const result = await call('toggle_version_favorite', key);
            if (result.ok) {
                state.favorites = result.favorites || [];
                renderVersions();
                renderVersionFavorites();
            }
            return;
        }
        const favVersion = event.target.closest('[data-fav-version]');
        if (favVersion) {
            event.stopPropagation();
            const result = await call('toggle_version_favorite', `vanilla:${favVersion.dataset.favVersion}`);
            if (result.ok) {
                state.favorites = result.favorites || [];
                renderVersions();
                renderVersionFavorites();
            }
            return;
        }
        const favProfile = event.target.closest('[data-fav-profile]');
        if (favProfile) {
            event.stopPropagation();
            const profile = state.profiles.find((item) => item.installed_id === favProfile.dataset.favProfile);
            const key = `${profile ? profile.loader : 'vanilla'}:${favProfile.dataset.favProfile}`;
            const result = await call('toggle_version_favorite', key);
            if (result.ok) {
                state.favorites = result.favorites || [];
                renderVersions();
                renderVersionFavorites();
            }
            return;
        }
        const selectVersion = event.target.closest('[data-select-version]');
        if (selectVersion) {
            const result = await requestProfileChange('select_version', selectVersion.dataset.selectVersion);
            if (!result) return;
            if (!result.ok) {
                toast(result.message || 'Не удалось выбрать версию', 'error');
                return;
            }
            await applyProfileResult(result);
            navigate('home');
            return;
        }
        const selectProfile = event.target.closest('[data-select-profile]');
        if (selectProfile) {
            const result = await requestProfileChange('select_profile', selectProfile.dataset.selectProfile);
            if (!result) return;
            if (!result.ok) {
                toast(result.message || 'Не удалось выбрать сборку', 'error');
                return;
            }
            await applyProfileResult(result);
            navigate('home');
            return;
        }
        // Клик по установленной строке единого списка выбирает её сразу.
        const installedRow = event.target.closest('[data-combo][data-combo-installed="1"]');
        if (installedRow && !event.target.closest('button')) {
            const [loader, mc] = String(installedRow.dataset.combo || '').split('|');
            const profile = state.profiles.find(
                (item) => (item.loader || 'vanilla').toLowerCase() === loader && item.mc_version === mc
            );
            if (profile) {
                const result = await requestProfileChange('select_profile', profile.installed_id);
                if (!result) return;
                if (result.ok) {
                    await applyProfileResult(result);
                    navigate('home');
                }
            }
            return;
        }
        const selectCombo = event.target.closest('[data-select-combo]');
        if (selectCombo) {
            const [loader, mc] = String(selectCombo.dataset.selectCombo || '').split('|');
            const profile = state.profiles.find(
                (item) => (item.loader || 'vanilla').toLowerCase() === loader && item.mc_version === mc
            );
            if (!profile) return;
            const result = await requestProfileChange('select_profile', profile.installed_id);
            if (!result) return;
            if (!result.ok) {
                toast(result.message || 'Не удалось выбрать сборку', 'error');
                return;
            }
            await applyProfileResult(result);
            navigate('home');
            return;
        }
        const installCombo = event.target.closest('[data-install-combo]');
        if (installCombo) {
            const [loader, mc] = String(installCombo.dataset.installCombo || '').split('|');
            if (loader === 'optifine') {
                await installOptifine(mc);
                return;
            }
            if (loader === 'vanilla') {
                const result = await call('install_vanilla', mc);
                if (!result.ok) {
                    toast(result.message || 'Не удалось установить версию', 'error', 6000);
                    return;
                }
                toast(`Устанавливаю Minecraft ${mc}…`, 'info');
                return;
            }
            const result = await call('install_loader', loader, mc, '');
            if (!result.ok) {
                toast(result.message || 'Не удалось установить ядро', 'error', 6000);
                return;
            }
            setStatus(`Установка ${UNIFIED_NAMES[loader] || loader}…`, `Minecraft ${mc}`, 'busy');
            if (COMBINED_BASE[loader]) {
                toast('Ядро установлено. OptiFine и моды шейдеров добавятся в папку mods при создании сборки.', 'info', 8000);
            } else {
                toast(`Устанавливаю ${UNIFIED_NAMES[loader] || loader} ${mc}…`, 'info');
            }
            return;
        }
        const createCombo = event.target.closest('[data-create-combo]');
        if (createCombo) {
            await openCreateBuildDialog(String(createCombo.dataset.createCombo || ''));
            return;
        }
        const deleteVersion = event.target.closest('[data-delete-version]');
        if (deleteVersion) {
            await onDeleteVersionClick(String(deleteVersion.dataset.deleteVersion || ''));
            return;
        }
        const installVersion = event.target.closest('[data-install-version]');
        if (installVersion) {
            const result = await call('install_vanilla', installVersion.dataset.installVersion);
            if (!result.ok) {
                toast(result.message || 'Не удалось установить версию', 'error', 6000);
                return;
            }
            toast(`Устанавливаю Minecraft ${installVersion.dataset.installVersion}…`, 'info');
        }
    }

    async function onDeleteVersionClick(installedId) {
        if (!installedId) return;
        if (state.busy || state.gameRunning) {
            toast('Дождитесь завершения текущей задачи.', 'warning');
            return;
        }
        const plan = await call('preview_version_removal', installedId);
        if (!plan.ok) {
            toast(plan.message || 'Не удалось прочитать версию', 'error', 7000);
            return;
        }
        const choice = await chooseVersionDeletion(plan);
        if (!choice) return;
        const result = await call('uninstall_version', installedId, choice === 'version_builds');
        if (!result.ok) {
            toast(result.message || 'Не удалось удалить версию', 'error', 9000);
            return;
        }
        const gone = (result.removed || []).join(', ');
        toast(result.removed_builds && result.removed_builds.length
            ? 'Версия и связанные сборки удалены'
            : 'Версия удалена с диска', 'success', 6000);
        if (gone) setStatus('Версия удалена', gone, 'success');
        await syncAll();
    }

    async function installOptifine(mc) {
        // Один клик: лаунчер сам берёт последнюю стабильную версию OptiFine.
        const result = await call('install_loader', 'optifine', mc, '');
        if (!result.ok) {
            toast(result.message || 'Не удалось установить OptiFine', 'error', 6000);
            return;
        }
        setStatus('Установка OptiFine…', `Minecraft ${mc}`, 'busy');
        toast('Устанавливаю последнюю стабильную версию OptiFine…', 'info');
    }

    async function refreshVersions() {
        const result = await call('refresh_versions');
        if (result.ok) {
            $('#versions-hint').textContent = 'Обновление списка версий…';
            toast('Обновляю список версий…', 'info');
        } else if (result.message) {
            toast(result.message, 'warning');
        }
    }

    // ----------------------------------------------------------------- friends

    function renderFriends() {
        const friends = state.friends || {};
        const setup = $('#setup-frame');
        const main = $('#main-frame');
        const configured = Boolean(friends.configured);
        setup.style.display = configured ? 'none' : 'block';
        main.style.display = configured ? 'block' : 'none';
        mergeFriendAvatars(friends.friends);
        // Входящая заявка в друзья — из «важных» событий, уведомляем, только
        // когда список уже был загружен раньше и пользователь не на «Друзьях».
        const requestIds = Array.isArray(friends.requests)
            ? new Set(friends.requests.map((request) => request.id))
            : null;
        if (requestIds !== null) {
            if (state.seenRequestIds !== null && state.page !== 'friends') {
                let fresh = 0;
                for (const id of requestIds) {
                    if (!state.seenRequestIds.has(id)) fresh += 1;
                }
                if (fresh) toast(`Новая заявка в друзья${fresh > 1 ? ` (+${fresh})` : ''}`, 'info', 5200);
            }
            state.seenRequestIds = requestIds;
        }
        const security = friends.security || {};
        const securityBadge = $('#security-badge');
        if (securityBadge) {
            const linked = Boolean(security.linked);
            securityBadge.textContent = linked
                ? `Привязан${security.email ? `: ${security.email}` : ''}`
                : 'Не привязан';
            securityBadge.className = `security-badge ${linked ? 'ok' : ''}`;
        }
        const notice = $('#friends-notice');
        if (friends.error) {
            notice.textContent = friends.error;
            notice.className = 'friends-notice visible error';
        } else {
            notice.className = 'friends-notice';
            notice.textContent = '';
        }
        if (!configured) {
            $('#setup-code').textContent = friends.code || '—';
            $('#identity-code').textContent = friends.code || '—';
            return;
        }
        $('#identity-name').textContent = friends.nickname || state.account.nickname;
        renderIdentityAvatar();
        $('#identity-code').textContent = friends.code || '—';
        const identityStatus = $('#identity-status');
        identityStatus.textContent = state.server && state.server.running ? 'СОЗДАЛ СЕРВЕР' : 'В СЕТИ';
        identityStatus.className = `chip ${state.server && state.server.running ? 'chip-warning' : 'chip-success'}`;
        $('#requests-title').textContent = `Заявки в друзья${friends.requests && friends.requests.length ? ` (${friends.requests.length})` : ''}`;
        $('#friends-title').textContent = `Друзья${friends.friends && friends.friends.length ? ` (${friends.friends.length})` : ''}`;
        $('#requests-frame').innerHTML = (friends.requests || []).map((request) => `
            <div class="request-item">
                <span class="friend-dot online"></span>
                <div class="friend-info">
                    <div class="friend-name">${escapeHtml(request.nickname)}</div>
                    <div class="friend-detail">Код: ${escapeHtml(request.friend_code || '—')}</div>
                </div>
                <div class="friend-actions">
                    <button class="btn btn-primary btn-sm" data-accept-request="${escapeHtml(request.id)}">Принять</button>
                    <button class="btn btn-outline btn-sm" data-decline-request="${escapeHtml(request.id)}">Отклонить</button>
                </div>
            </div>`).join('') || '<p class="empty-inline">Новых заявок нет.</p>';
        $('#friends-frame').innerHTML = (friends.friends || []).map(friendItemHtml).join('')
            || '<p class="empty-inline">Пока нет друзей. Отправьте заявку по нику или коду.</p>';
        $('#search-results').innerHTML = (friends.search || []).map(searchResultHtml).join('');
        const searchStatus = $('#search-status');
        searchStatus.textContent = friends.search_error || '';
        searchStatus.className = `form-status ${friends.search_error ? 'error' : ''}`;
        renderSidebarFriends();
    }

    // Своя картинка друга приходит вместе со списком, голова скина — запасной вариант.
    function mergeFriendAvatars(friends) {
        for (const friend of friends || []) {
            if (friend && friend.avatar_url && friend.nickname) {
                state.friendHeads[friend.nickname] = friend.avatar_url;
            }
        }
    }

    function friendAvatarHtml(friend, size) {
        const head = (friend.avatar_url || state.friendHeads[friend.nickname] || '');
        if (!head) {
            return `<span class="friend-avatar is-letter">${escapeHtml((friend.nickname || '?').slice(0, 1).toUpperCase())}</span>`;
        }
        return `<img class="friend-avatar" src="${escapeHtml(head)}" alt="" loading="lazy" style="width:${size}px;height:${size}px">`;
    }

    function friendItemHtml(friend) {
        let detail = '';
        if (friend.status === 'hosting') {
            detail = `Сервер ${friend.server_version || friend.game_version || ''} · ${friend.server_address}:${friend.server_port}`;
        } else if (friend.status === 'playing') {
            detail = `Играет ${friend.game_version || 'Minecraft'}`;
        } else if (friend.status === 'online') {
            detail = 'В сети';
        } else {
            detail = friend.last_seen ? `Был в сети ${friend.last_seen}` : 'Не в сети';
        }
        return `<div class="friend-item">
            <div class="friend-avatar-wrap">
                ${friendAvatarHtml(friend, 38)}
                <span class="friend-dot ${friend.status}"></span>
            </div>
            <div class="friend-info">
                <div class="friend-name">${escapeHtml(friend.nickname)}</div>
                <div class="friend-detail">${escapeHtml(detail)}</div>
            </div>
            <div class="friend-actions">
                ${friend.can_join ? `<button class="btn btn-primary btn-sm" data-join-friend="${escapeHtml(friend.id)}">Подключиться</button>` : ''}
                <button class="btn btn-secondary btn-sm" data-write-friend="${escapeHtml(friend.id)}">Написать</button>
                <button class="btn btn-danger btn-sm" data-remove-friend="${escapeHtml(friend.id)}">Удалить</button>
            </div>
        </div>`;
    }

    function searchResultHtml(user) {
        const labels = { online: 'В сети', playing: 'В игре', hosting: 'Создал сервер', offline: 'Не в сети' };
        const action = user.is_friend
            ? '<button class="btn btn-secondary btn-sm" disabled>В друзьях</button>'
            : user.request_sent
                ? '<button class="btn btn-secondary btn-sm" disabled>Отправлено</button>'
                : `<button class="btn btn-primary btn-sm" data-send-request="${escapeHtml(user.id)}">Добавить</button>`;
        return `<div class="search-result-item">
            <span class="friend-dot ${user.status}"></span>
            <div class="search-result-info">
                <div class="search-result-name">${escapeHtml(user.nickname)}</div>
                <div class="search-result-code">${escapeHtml(user.friend_code || '')} · ${escapeHtml(labels[user.status] || '')}</div>
            </div>
            ${action}
        </div>`;
    }

    // «Написать» из списка друзей открывает личный диалог во вкладке «Чат».
    async function writeFriendMessage(friendId) {
        const friend = (state.friends.friends || []).find((item) => item.id === friendId);
        if (!friend) return;
        navigate('chat');
        if (!state.chat.dialogs.length) await pollChat(true);
        const dialog = state.chat.dialogs.find(
            (item) => item.friend_id === friendId || item.title === friend.nickname
        );
        if (!dialog) {
            toast('Диалог ещё не появился. Откройте вкладку «Чат».', 'warning');
            return;
        }
        state.chat.selected = dialog.key;
        await openChatConversation();
    }

    // ---------------------------------------------------------------- avatar

    function renderIdentityAvatar() {
        const box = $('#identity-avatar');
        if (box) {
            const src = state.account.avatar || '';
            box.style.backgroundImage = src ? `url("${src}")` : '';
            box.textContent = src ? '' : (state.account.nickname || 'P').slice(0, 1).toUpperCase();
        }
        const reset = $('#btn-avatar-reset');
        if (reset) reset.hidden = !state.account.custom_avatar;
    }

    function openAvatarPicker() {
        const input = $('#avatar-file-input');
        if (!input) {
            toast('Выберите файл PNG, JPG или WEBP', 'error');
            return;
        }
        input.value = '';
        input.click();
    }

    // Квадрат 128×128 весит единицы килобайт — его можно положить в config.json
    // и отправить друзьям целиком.
    async function downscaleAvatar(file) {
        const url = URL.createObjectURL(file);
        try {
            const image = await new Promise((resolve, reject) => {
                const node = new Image();
                node.onload = () => resolve(node);
                node.onerror = () => reject(new Error('unreadable image'));
                node.src = url;
            });
            const width = image.naturalWidth || image.width || 0;
            const height = image.naturalHeight || image.height || 0;
            if (!width || !height) return '';
            const side = Math.min(width, height);
            const canvas = document.createElement('canvas');
            canvas.width = 128;
            canvas.height = 128;
            const context = canvas.getContext('2d');
            if (!context) return '';
            context.drawImage(
                image,
                (width - side) / 2, (height - side) / 2, side, side,
                0, 0, 128, 128,
            );
            const webp = canvas.toDataURL('image/webp', 0.85);
            return webp.startsWith('data:image/webp') ? webp : canvas.toDataURL('image/jpeg', 0.85);
        } catch (error) {
            return '';
        } finally {
            URL.revokeObjectURL(url);
        }
    }

    async function onAvatarFileChosen(event) {
        const file = event.target.files && event.target.files[0];
        if (!file) return;
        if (!/^image\/(png|jpeg|webp)$/.test(file.type)) {
            toast('Подойдёт изображение PNG, JPG или WEBP', 'error');
            return;
        }
        if (file.size > 5 * 1024 * 1024) {
            toast('Файл больше 5 МБ — выберите изображение поменьше', 'error');
            return;
        }
        const dataUrl = await downscaleAvatar(file);
        if (!dataUrl) {
            toast('Не удалось прочитать изображение', 'error');
            return;
        }
        const result = await call('set_avatar', dataUrl);
        if (!result.ok) {
            toast(result.message || 'Не удалось сохранить аватарку', 'error');
            return;
        }
        state.account.avatar = result.avatar || dataUrl;
        state.account.custom_avatar = Boolean(result.custom);
        renderAccount();
        renderIdentityAvatar();
        if (result.cloud_error) {
            toast('Картинка сохранена, но облако не обновлено: выполните supabase_chat.sql', 'warning', 9000);
        } else {
            toast('Аватарка обновлена', 'success');
        }
    }

    async function onAvatarReset() {
        const result = await call('reset_avatar');
        if (!result.ok) {
            toast(result.message || 'Не удалось вернуть голову скина', 'error');
            return;
        }
        state.account.avatar = result.avatar || '';
        state.account.custom_avatar = false;
        renderAccount();
        renderIdentityAvatar();
        toast(result.cloud_error ? 'Вернули голову скина локально' : 'Вернули голову скина', 'success');
    }

    async function refreshFriends() {
        const result = await call('refresh_friends');
        if (!result.ok) {
            toast(result.message || 'Не удалось обновить друзей', 'warning');
        }
    }

    function startFriendsPolling() {
        const loop = async () => {
            if (state.ready) {
                try {
                    const result = await call('get_friends');
                    if (result.ok) {
                        const signature = JSON.stringify(result.friends || {});
                        if (signature !== state.friendsSignature) {
                            state.friendsSignature = signature;
                            state.friends = Object.assign(state.friends, result.friends || {});
                            renderFriends();
                        }
                    }
                } catch (error) { /* ignore */ }
            }
            window.setTimeout(loop, 4000);
        };
        loop();
    }

    async function searchFriends() {
        const query = $('#search-entry').value.trim();
        if (!query) return;
        const status = $('#search-status');
        status.textContent = 'Ищу…';
        status.className = 'form-status';
        const result = await call('search_friends', query);
        if (!result.ok) {
            status.textContent = result.message || 'Ничего не найдено.';
            status.className = 'form-status error';
            state.friends.search = [];
            state.friends.search_error = result.message || '';
            renderFriends();
            return;
        }
        state.friends.search = result.users || [];
        state.friends.search_error = '';
        renderFriends();
    }

    async function saveSupabase() {
        const url = $('#setup-url').value.trim();
        const key = $('#setup-key').value.trim();
        const status = $('#setup-status');
        status.textContent = 'Подключение…';
        status.className = 'form-status';
        const result = await call('configure_friends', url, key);
        if (!result.ok) {
            status.textContent = result.message || 'Не удалось подключиться.';
            status.className = 'form-status error';
            return;
        }
        status.textContent = '';
        const fresh = await call('get_friends');
        if (fresh.ok) state.friends = Object.assign(state.friends, fresh.friends || {});
        renderFriends();
        toast('Supabase подключён', 'success');
    }

    function showSetup(force = false) {
        if (!force && state.friends.configured) return;
        $('#setup-url').value = (state.friends.identity && state.friends.identity.url) || '';
        $('#setup-key').value = (state.friends.identity && state.friends.identity.key) || '';
        $('#setup-status').textContent = '';
        $('#setup-frame').style.display = 'block';
        $('#main-frame').style.display = 'none';
    }

    function cancelSetup() {
        if (!state.friends.configured) {
            toast('Подключите Supabase, чтобы видеть друзей.', 'warning');
            return;
        }
        $('#setup-frame').style.display = 'none';
        $('#main-frame').style.display = 'block';
    }

    async function onSearchResultsClick(event) {
        const button = event.target.closest('[data-send-request]');
        if (!button) return;
        const result = await call('send_friend_request', button.dataset.sendRequest);
        toast(result.message || (result.ok ? 'Заявка отправлена' : 'Ошибка'), result.ok ? 'success' : 'error');
        if (result.ok) {
            state.friends.search = [];
            state.friends.search_error = '';
            renderFriends();
        }
    }

    async function onRequestsClick(event) {
        const accept = event.target.closest('[data-accept-request]');
        const decline = event.target.closest('[data-decline-request]');
        if (!accept && !decline) return;
        const id = accept ? accept.dataset.acceptRequest : decline.dataset.declineRequest;
        const result = await call('respond_friend_request', id, Boolean(accept));
        toast(result.message || (result.ok ? 'Готово' : 'Ошибка'), result.ok ? 'success' : 'error');
    }

    async function onFriendsClick(event) {
        const write = event.target.closest('[data-write-friend]');
        if (write) {
            await writeFriendMessage(write.dataset.writeFriend);
            return;
        }
        const join = event.target.closest('[data-join-friend]');
        if (join) {
            const result = await call('connect_friend', join.dataset.joinFriend);
            if (!result.ok) {
                toast(result.message || 'Не удалось подключиться', 'error', 6000);
                return;
            }
            setStatus('Подключение к другу…', 'Проверка файлов и Java…', 'busy');
            return;
        }
        const remove = event.target.closest('[data-remove-friend]');
        if (remove) {
            const confirmed = await confirmDialog('Удалить друга', `Убрать друга из списка?`);
            if (!confirmed) return;
            const result = await call('remove_friend', remove.dataset.removeFriend);
            toast(result.message || (result.ok ? 'Друг удалён' : 'Ошибка'), result.ok ? 'success' : 'error');
        }
    }

    // ------------------------------------------------------------------ server

    function renderServerOptions() {
        const coreSelect = $('#server-core');
        const versionSelect = $('#server-version');
        if (!coreSelect || !versionSelect) return;
        const cores = (state.server && state.server.cores && state.server.cores.length)
            ? state.server.cores.map((core) => [core.id || core, core.label || CORE_LABELS[core.id] || core.id])
            : Object.entries(CORE_LABELS);
        coreSelect.innerHTML = cores.map(([id, label]) => `<option value="${id}">${label}</option>`).join('');
        const versions = state.serverVersions.length
            ? state.serverVersions
            : state.versions.filter((entry) => entry.type === 'release').map((entry) => entry.id);
        const settings = (state.server && state.server.settings) || {};
        const options = settings.version && !versions.includes(settings.version)
            ? [settings.version, ...versions]
            : versions;
        versionSelect.innerHTML = options.slice(0, 200)
            .map((id) => `<option value="${escapeHtml(id)}">${escapeHtml(id)}</option>`)
            .join('');
        if (settings.core && cores.some(([id]) => id === settings.core)) coreSelect.value = settings.core;
        if (settings.version && options.includes(settings.version)) versionSelect.value = settings.version;
        if (settings.ram_mb) {
            const slider = $('#server-ram-slider');
            slider.value = String(settings.ram_mb);
            $('#server-ram-label').textContent = `${settings.ram_mb / 1024} ГБ`;
        }
        const view = Number(settings.view_distance) || 7;
        $('#server-view-slider').value = String(view);
        $('#server-view-label').textContent = `${view} чанков`;
        renderServerTunnelMode(settings.tunnel_provider || 'auto');
        $('#server-eula').checked = Boolean(settings.eula);
    }

    function renderServerTunnelMode(provider) {
        const active = provider === 'lan' ? 'lan' : provider === 'pinggy' ? 'pinggy' : 'auto';
        document.querySelectorAll('#server-tunnel-mode .tunnel-option').forEach((option) => {
            option.classList.toggle('active', option.dataset.tunnel === active);
            option.setAttribute('aria-checked', option.dataset.tunnel === active ? 'true' : 'false');
        });
    }

    function renderServer(server) {
        if (!server) return;
        const settings = server.settings || {};
        const lanList = Array.isArray(server.lan_addresses) ? server.lan_addresses : [];
        const signature = JSON.stringify([
            server.running, server.starting, server.version, server.core, server.local_port,
            server.public_host, server.public_port, server.tunnel, server.tunnel_label,
            server.playit_claim_url, server.playit_linked, server.message, server.error,
            server.log_tail, settings.tunnel_provider || '', lanList.map((item) => `${item.ip}:${item.label}`),
        ]);
        if (signature === state.serverSignature) return;
        state.serverSignature = signature;
        const wasRunning = Boolean(state.server && state.server.running);
        state.server = server;
        const status = $('#server-status');
        status.className = `server-status ${server.running ? 'running' : server.starting ? 'starting' : server.error ? 'error' : ''}`;
        status.textContent = server.running
            ? `Сервер запущен · Minecraft ${server.version}`
            : server.starting
                ? 'Сервер запускается…'
                : server.error
                    ? 'Ошибка сервера'
                    : 'Сервер не запущен';
        $('#server-detail').textContent = server.error || server.message || 'Выберите ядро, версию и подтвердите EULA.';
        const action = $('#btn-server-action');
        if (server.running || server.starting) {
            action.textContent = 'Остановить сервер';
            action.classList.add('btn-danger');
            action.classList.remove('btn-primary');
        } else {
            action.textContent = 'Создать сервер';
            action.classList.add('btn-primary');
            action.classList.remove('btn-danger');
        }
        const tunnel = $('#btn-server-tunnel');
        if (tunnel) {
            tunnel.style.display = server.running ? '' : 'none';
            tunnel.disabled = Boolean(state.busy);
        }
        renderSkinServerCommand();
        renderServerTunnelMode(settings.tunnel_provider || 'auto');
        const addressBox = $('#address-box');
        if (server.public_address) {
            addressBox.style.display = 'block';
            $('#public-address').textContent = server.public_address;
            $('#public-address-label').textContent = server.tunnel === 'lan'
                ? 'Адрес в Radmin / LAN'
                : `Публичный адрес${server.tunnel_label ? ` · ${server.tunnel_label}` : ''}`;
        } else {
            addressBox.style.display = 'none';
        }
        const claimBox = $('#playit-claim-box');
        if (claimBox) {
            claimBox.style.display = server.running && server.playit_claim_url ? 'block' : 'none';
        }
        const lanBox = $('#lan-box');
        if (lanBox) {
            const lanAddress = lanList.length
                ? `${lanList[0].ip}${server.local_port ? `:${server.local_port}` : ''}`
                : '';
            lanBox.style.display = lanAddress ? 'block' : 'none';
            if (lanAddress) {
                $('#lan-address').textContent = lanAddress;
                lanBox.dataset.full = lanAddress;
            }
        }
        $('#local-address').textContent = server.local_port
            ? `Локально: 0.0.0.0:${server.local_port}${server.directory ? ` · ${server.directory}` : ''}`
            : 'Локально: —';
        $('#server-log').textContent = server.log_tail || '';
        if (wasRunning !== Boolean(server.running)) renderFriends();
    }

    // Свежее состояние сервера: консоль, адрес и туннель живут на бэкенде.
    async function refreshServer() {
        try {
            const result = await call('get_server_state');
            if (!result || !result.ok || !result.server) return;
            state.serverSignature = '';
            renderServer(result.server);
            renderServerOptions();
        } catch (error) { /* the window may be closing */ }
    }

    async function onServerAction() {
        if (state.server && (state.server.running || state.server.starting)) {
            const result = await call('stop_server');
            if (!result.ok) toast(result.message || 'Не удалось остановить сервер', 'error');
            else setStatus('Остановка сервера…', 'Закрываю туннель и сохраняю мир.', 'busy');
            return;
        }
        const version = $('#server-version').value;
        const core = $('#server-core').value;
        const ram = Math.max(1024, Math.round(Number($('#server-ram-slider').value) / 512) * 512);
        const eula = $('#server-eula').checked;
        if (!eula) {
            toast('Подтвердите принятие EULA Minecraft.', 'warning');
            return;
        }
        const result = await call('start_server', version, core, ram, eula);
        if (!result.ok) {
            toast(result.message || 'Не удалось запустить сервер', 'error', 6000);
            return;
        }
        setStatus('Создание сервера…', `Minecraft ${version} · ${CORE_LABELS[core] || core} · Java, оптимизации и туннель.`, 'busy');
    }

    async function onServerTunnelRestart() {
        const result = await call('restart_server_tunnel');
        if (!result.ok) {
            toast(result.message || 'Не удалось перезапустить туннель', 'error', 6000);
            return;
        }
        setStatus('Перезапуск туннеля…', 'Сервер продолжает работать — друзья получат новый адрес.', 'busy');
    }

    async function onServerCoreChange() {
        await call('set_server_settings', '', $('#server-core').value, 0, null);
    }

    async function onServerVersionChange() {
        await call('set_server_settings', $('#server-version').value, '', 0, null);
    }

    async function onServerViewChange(event) {
        const value = Math.max(5, Math.min(12, Number(event.target.value) || 7));
        $('#server-view-label').textContent = `${value} чанков`;
        await call('set_server_tuning', value, '');
    }

    async function onServerTunnelMode(event) {
        const option = event.target.closest('[data-tunnel]');
        if (!option) return;
        const provider = option.dataset.tunnel;
        renderServerTunnelMode(provider);
        const result = await call('set_server_tuning', 0, provider);
        if (!result.ok) {
            toast(result.message || 'Не удалось сохранить способ подключения', 'error');
            return;
        }
        if (result.server && result.server.running) {
            setStatus('Смена туннеля…', 'Сервер продолжает работать — друзья получат новый адрес.', 'busy');
            const restarted = await call('restart_server_tunnel');
            if (!restarted.ok) {
                toast(restarted.message || 'Не удалось перезапустить туннель', 'error', 6000);
            }
        }
    }

    async function onPlayitClaim() {
        const result = await call('open_playit_claim');
        if (!result.ok) toast(result.message || 'Ссылка подтверждения ещё не готова', 'warning');
    }

    // ------------------------------------------------------------------- skins

    function renderSkinCategories() {
        const wrap = $('#category-pills');
        if (!wrap) return;
        wrap.innerHTML = state.skinCategories.map((category) => `
            <button class="category-pill ${category.label === state.skinCategory ? 'active' : ''}" data-category="${escapeHtml(category.label)}">${escapeHtml(category.label)}</button>`).join('');
    }

    function onCategoryClick(event) {
        const button = event.target.closest('[data-category]');
        if (!button) return;
        state.skinCategory = button.dataset.category;
        state.skinQuery = '';
        $('#skins-search').value = '';
        state.skinOffset = 0;
        state.skinItems = [];
        renderSkinCategories();
        loadSkins(true);
    }

    function onSkinsShow() {
        if (!state.skinsLoaded) loadSkins(true);
        else renderSkins();
        // Let the tab become visible and get its final flex height before the
        // WebGL canvas is created; this avoids a 0×0 or wrongly sized preview.
        window.requestAnimationFrame(() => {
            if (state.page !== 'skins') return;
            ensureSkinViewer();
            syncSkinViewerSize();
            renderSkinPreview();
        });
    }

    // Only intersecting cards request a head. The bridge keeps full textures
    // and rendered heads in a local disk cache, so cache hits do not use network.
    const skinHeadSrcCache = new Map();
    const skinHeadFailures = new Set();
    const skinHeadInFlight = new Set();
    const skinHeadQueue = [];
    let skinHeadObserver = null;
    let skinHeadActive = 0;
    const SKIN_HEAD_PARALLEL = 4;

    function skinHeadKey(img) {
        return `${img.dataset.skinHeadKind || 'full'}:${img.dataset.skinHead}`;
    }

    function attachSkinHead(id, kind, src) {
        $$('[data-skin-head]').forEach((img) => {
            if (img.dataset.skinHead !== id) return;
            if ((img.dataset.skinHeadKind || 'full') !== kind) return;
            img.src = src;
        });
    }

    function pumpSkinHeadQueue() {
        while (skinHeadActive < SKIN_HEAD_PARALLEL && skinHeadQueue.length) {
            const img = skinHeadQueue.shift();
            const id = img.dataset.skinHead;
            img.dataset.skinHeadQueued = '';
            if (!id || img.getAttribute('src') || !img.isConnected) continue;
            const kind = img.dataset.skinHeadKind || 'full';
            const key = `${kind}:${id}`;
            const cached = skinHeadSrcCache.get(key);
            if (cached) {
                img.src = cached;
                continue;
            }
            if (skinHeadFailures.has(key) || skinHeadInFlight.has(key)) continue;
            skinHeadInFlight.add(key);
            skinHeadActive += 1;
            call('get_skin_head', id, kind).then((result) => {
                if (result.ok && result.head) {
                    skinHeadSrcCache.set(key, result.head);
                    attachSkinHead(id, kind, result.head);
                } else {
                    skinHeadFailures.add(key);
                    $$('[data-skin-head]').forEach((node) => {
                        if (node.dataset.skinHead !== id) return;
                        if ((node.dataset.skinHeadKind || 'full') !== kind) return;
                        node.classList.add('failed');
                        node.title = result.message || 'Превью скина недоступно';
                    });
                }
            }).catch(() => {
                skinHeadFailures.add(key);
            }).finally(() => {
                skinHeadInFlight.delete(key);
                skinHeadActive -= 1;
                pumpSkinHeadQueue();
            });
        }
    }

    function loadSkinHeadInto(img) {
        if (!img || img.getAttribute('src') || img.dataset.skinHeadQueued !== undefined) return;
        const cached = skinHeadSrcCache.get(skinHeadKey(img));
        if (cached) {
            img.src = cached;
            return;
        }
        img.dataset.skinHeadQueued = '';
        skinHeadQueue.push(img);
        pumpSkinHeadQueue();
    }

    function observeSkinHeads() {
        const pending = $$('[data-skin-head]').filter((img) => !img.getAttribute('src'));
        if (!pending.length) return;
        if (!skinHeadObserver) {
            skinHeadObserver = new IntersectionObserver((entries) => {
                entries.forEach((entry) => {
                    if (!entry.isIntersecting) return;
                    skinHeadObserver.unobserve(entry.target);
                    loadSkinHeadInto(entry.target);
                });
            }, { rootMargin: '0px', threshold: 0.01 });
        }
        pending.forEach((img) => skinHeadObserver.observe(img));
    }

    async function loadSkins(reset = false) {
        if (reset) {
            state.skinOffset = 0;
            state.skinItems = [];
        }
        if (state.loaderBusy) return;
        state.loaderBusy = true;
        $('#catalog-status').textContent = 'Загрузка каталога…';
        try {
            // The bridge returns the WHOLE category (duplicates removed
            // server-side); the grid scrolls, heads load lazily.
            const result = await call('get_skin_catalog', state.skinCategory, state.skinQuery, 0, PAGE_SIZE_SKINS);
            if (!result.ok) {
                $('#catalog-status').textContent = result.message || 'Не удалось загрузить скины.';
                state.loaderBusy = false;
                return;
            }
            state.skinItems = result.items || [];
            state.skinTotal = result.total || state.skinItems.length;
            state.skinCatalogTotal = result.catalog_total || state.skinCatalogTotal;
            state.skinsLoaded = true;
            renderSkins();
            renderSkinFavorites();
        } finally {
            state.loaderBusy = false;
        }
    }

    function renderSkins() {
        const grid = $('#skins-grid');
        if (!grid) return;
        const subtitle = $('#skins-subtitle');
        if (subtitle && state.skinCatalogTotal) {
            subtitle.textContent = `Каталог из ${state.skinCatalogTotal} реальных скинов с категориями, избранным и обзором 360°. Применённый скин видят друзья в игре.`;
        }
        const items = state.skinItems;
        grid.innerHTML = items.length
            ? items.map(skinCardHtml).join('')
            : `<div class="empty-state skin-empty"><div class="empty-icon">◇</div><div class="empty-title">Ничего не найдено</div><div class="empty-text">Попробуйте другой ник или тег: рыцарь, мрачный, 3d.</div></div>`;
        $('#skins-count').textContent = items.length ? `Скинов в категории: ${items.length}` : '';
        $('#catalog-status').textContent = state.skinQuery
            ? `Найдено: ${state.skinTotal} · «${state.skinQuery}»`
            : 'Выберите скин или найдите ник / тег. Превью персонажей подгружаются автоматически.';
        const favWrap = $('#skins-favorites');
        if (favWrap && favWrap.parentElement !== grid) grid.prepend(favWrap);
        observeSkinHeads();
    }

    function skinCardHtml(item) {
        const selected = Boolean(state.currentSkin && state.currentSkin.id === item.id);
        const headSrc = item.head || skinHeadSrcCache.get(`full:${item.id}`) || '';
        const head = headSrc
            ? `<img class="skin-card-image" src="${headSrc}" alt="" loading="lazy" decoding="async">`
            : `<img class="skin-card-image" data-skin-head="${escapeHtml(item.id)}" alt="${escapeHtml(item.name)}" loading="lazy" decoding="async">`;
        return `<div class="skin-card ${selected ? 'selected' : ''}" data-skin-id="${escapeHtml(item.id)}">
            <div class="skin-card-stage">
                ${head}
                ${selected ? '<span class="skin-card-applied">Надет</span>' : ''}
                <span class="skin-card-cta">Применить</span>
            </div>
            <div class="skin-card-name">${escapeHtml(item.name)}</div>
            <button class="skin-card-fav ${item.favorite ? 'active' : ''}" data-skin-fav="${escapeHtml(item.id)}" title="В избранное" aria-label="В избранное">${item.favorite ? '♥' : '♡'}</button>
        </div>`;
    }

    function renderSkinFavorites() {
        const wrap = $('#skins-favorites');
        if (!wrap) return;
        const favorites = state.skinItems.filter((item) => item.favorite);
        if (!favorites.length) {
            wrap.innerHTML = '';
            wrap.style.display = 'none';
            return;
        }
        wrap.style.display = 'block';
        wrap.innerHTML = `
            <div class="favorites-header">
                <span class="favorites-title">♥ Избранное</span>
                <span class="favorites-subtitle">Любимые скины — один клик.</span>
            </div>
            <div class="skin-fav-strip">
                ${favorites.map((item) => {
                    const face = item.head || skinHeadSrcCache.get(`head:${item.id}`) || '';
                    return `
                    <button class="skin-mini ${state.currentSkin && state.currentSkin.id === item.id ? 'selected' : ''}" data-skin-id="${escapeHtml(item.id)}" title="${escapeHtml(item.name)}">
                        ${face
                            ? `<img src="${face}" alt="" loading="lazy" decoding="async">`
                            : `<img data-skin-head="${escapeHtml(item.id)}" data-skin-head-kind="head" alt="" loading="lazy" decoding="async">`}
                        <span>${escapeHtml(item.name)}</span>
                    </button>`;
                }).join('')}
            </div>`;
        observeSkinHeads();
    }

    async function onSkinsClick(event) {
        const favorite = event.target.closest('[data-skin-fav]');
        if (favorite) {
            event.stopPropagation();
            const result = await call('toggle_skin_favorite', favorite.dataset.skinFav);
            if (!result.ok) {
                toast(result.message || 'Не удалось изменить избранное', 'error');
                return;
            }
            const item = state.skinItems.find((entry) => entry.id === favorite.dataset.skinFav);
            if (item) {
                item.favorite = result.active;
                if (state.currentSkin && state.currentSkin.id === item.id) state.currentSkin.favorite = result.active;
            }
            renderSkins();
            renderSkinFavorites();
            toast(result.active ? '♥ Добавлено в избранное' : 'Убрано из избранного', 'info');
            return;
        }
        const card = event.target.closest('[data-skin-id]');
        if (card) await selectSkin(card.dataset.skinId);
    }

    async function selectSkin(skinId) {
        const cached = state.skinCache.get(skinId);
        const summary = state.skinItems.find((item) => item.id === skinId);
        if (cached && cached.png) {
            state.currentSkin = Object.assign({}, summary || {}, cached);
            renderSkins();
            renderSkinFavorites();
            renderSkinPreview();
            return;
        }
        $('#skin-status').textContent = 'Загрузка скина…';
        showLoader('Загрузка скина', 'Скачиваю текстуру…', 0);
        try {
            const result = await call('get_skin', skinId);
            hideLoader();
            if (!result.ok) {
                $('#skin-status').textContent = result.message || 'Не удалось загрузить скин.';
                toast(result.message || 'Не удалось загрузить скин', 'error');
                return;
            }
            state.skinCache.set(skinId, result.skin);
            state.currentSkin = result.skin;
            if (summary) {
                if (result.skin.head) skinHeadSrcCache.set(`head:${skinId}`, result.skin.head);
                summary.png = result.skin.png;
                summary.model = result.skin.model;
                summary.legacy = result.skin.legacy;
            }
            renderSkins();
            renderSkinFavorites();
            renderSkinPreview();
        } catch (error) {
            hideLoader();
            $('#skin-status').textContent = 'Ошибка загрузки скина.';
        }
    }

    function renderSkinPreview() {
        const viewer = ensureSkinViewer();
        const skin = state.currentSkin;
        const status = $('#skin-status');
        const applyButton = $('#btn-apply-skin');
        const emptyOverlay = $('#skin-viewer-empty');
        renderSkinServerCommand();
        if (!skin || !skin.png) {
            if (emptyOverlay) emptyOverlay.classList.add('visible');
            status.textContent = skin ? 'Скин ещё загружается…' : 'Скин не выбран';
            applyButton.textContent = 'Применить';
            applyButton.disabled = false;
            applyButton.classList.remove('btn-applied');
            $$('.seg-btn[data-model]').forEach((button) => {
                button.classList.toggle('active', button.dataset.model === 'classic');
                button.setAttribute('aria-checked', String(button.dataset.model === 'classic'));
            });
            return;
        }
        if (emptyOverlay) emptyOverlay.classList.remove('visible');
        if (viewer) {
            try {
                const loading = viewer.loadSkin(`data:image/png;base64,${skin.png}`, {
                    model: skin.model === 'slim' ? 'slim' : 'default',
                });
                if (loading && typeof loading.catch === 'function') {
                    loading.catch((error) => console.error('skinview3d load failed:', error));
                }
            } catch (error) {
                console.error('skinview3d load failed:', error);
            }
        }
        status.textContent = `${skin.name} · ${skin.model === 'slim' ? 'Slim 3px' : 'Classic 4px'}`;
        const applied = state.appliedSkin
            && state.appliedSkin.id === skin.id
            && (state.appliedSkin.model || 'classic') === (skin.model || 'classic');
        applyButton.textContent = applied ? 'Применено ✓' : 'Применить';
        applyButton.disabled = Boolean(applied);
        applyButton.classList.toggle('btn-applied', Boolean(applied));
        $$('.seg-btn[data-model]').forEach((button) => {
            const active = button.dataset.model === (skin.model === 'slim' ? 'slim' : 'classic');
            button.classList.toggle('active', active);
            button.setAttribute('aria-checked', String(active));
            button.disabled = Boolean(skin.legacy) && button.dataset.model === 'slim';
        });
    }

    function skinServerCommand() {
        const skin = state.currentSkin;
        if (!skin) return '';
        const nick = String(skin.nickname || skin.name || '').trim();
        return nick ? `/skin ${nick}` : '';
    }

    function renderSkinServerCommand() {
        const button = $('#btn-skin-server-command');
        const hint = $('#skin-server-hint');
        if (!button) return;
        const command = skinServerCommand();
        const pluginServer = Boolean(state.server && state.server.running && state.server.skins_plugin);
        button.disabled = !command;
        button.textContent = pluginServer
            ? 'Скин на сервере: команда /skin'
            : 'Команда /skin для сервера';
        if (hint) {
            hint.textContent = command
                ? (pluginServer
                    ? `Сервер с SkinsRestorer запущен. Скопируйте «${command}» и вставьте её в чат игры — скин применится сразу.`
                    : `Скопируйте «${command}» и вставьте в чат сервера, где стоит SkinsRestorer (Paper, Purpur или Spigot).`)
                : 'Сначала выберите скин — команда появится здесь.';
        }
    }

    async function onSkinServerCommand() {
        const command = skinServerCommand();
        if (!command) {
            toast('Сначала выберите скин.', 'warning');
            return;
        }
        await copyText(command, 'Команда скопирована — вставьте её в чат сервера');
    }

    function onModelChange(model) {
        if (!state.currentSkin) return;
        if (state.currentSkin.legacy && model === 'slim') {
            toast('У этого скина классическая модель 4px — Slim недоступен.', 'warning');
            return;
        }
        state.currentSkin.model = model;
        state.skinCache.set(state.currentSkin.id, state.currentSkin);
        renderSkinPreview();
    }

    async function applySkin() {
        if (!state.currentSkin) {
            toast('Сначала выберите скин.', 'warning');
            return;
        }
        if (!state.currentSkin.png) {
            toast('Скин ещё загружается…', 'info');
            return;
        }
        const result = await call('apply_skin', state.currentSkin.id);
        if (!result.ok) {
            toast(result.message || 'Не удалось применить скин', 'error', 6000);
            return;
        }
        state.appliedSkin = result.skin;
        state.currentSkin = result.skin;
        state.skinCache.set(result.skin.id, result.skin);
        state.account.avatar = result.avatar || state.account.avatar;
        renderAccount();
        renderSkinPreview();
        toast(result.message || 'Скин применён', 'success');
    }

    async function searchSkins() {
        const query = $('#skins-search').value.trim();
        state.skinQuery = query;
        state.skinCategory = 'Все';
        state.skinOffset = 0;
        state.skinItems = [];
        renderSkinCategories();
        await loadSkins(true);
        if (!query) return;
        if (!state.skinTotal) {
            const valid = /^[A-Za-z0-9_]{3,16}$/.test(query);
            if (!valid) {
                $('#catalog-status').textContent = 'Ничего не найдено. Введите ник игрока или тег: рыцарь, мрачный, 3d.';
                return;
            }
            $('#catalog-status').textContent = `Ищу ${query} в интернете…`;
            showLoader('Поиск скина', `Ищу ${query}…`, 0);
            try {
                const result = await call('fetch_skin', query);
                hideLoader();
                if (!result.ok) {
                    $('#catalog-status').textContent = result.message || 'Скин не найден.';
                    toast(result.message || 'Скин не найден', 'warning');
                    return;
                }
                state.skinCache.set(result.skin.id, result.skin);
                state.currentSkin = result.skin;
                state.skinTotal = 1;
                state.skinItems = [result.skin];
                renderSkins();
                renderSkinFavorites();
                renderSkinPreview();
                $('#catalog-status').textContent = `Найден скин: ${result.skin.name} · добавлен в общий список`;
                toast('Скин найден', 'success');
            } catch (error) {
                hideLoader();
                $('#catalog-status').textContent = 'Не удалось найти скин.';
            }
        }
    }

    async function uploadSkin() {
        const result = await call('upload_skin');
        if (!result.ok) {
            if (result.message && result.message !== 'Файл не выбран.') {
                toast(result.message, 'error', 6000);
            }
            return;
        }
        state.skinCache.set(result.skin.id, result.skin);
        state.currentSkin = result.skin;
        state.skinCategory = 'Все';
        state.skinQuery = '';
        $('#skins-search').value = '';
        state.skinOffset = 0;
        state.skinItems = [];
        renderSkinCategories();
        await loadSkins(true);
        renderSkinPreview();
        toast(result.message || 'Скин добавлен', 'success');
    }

    // ---------------------------------------------------------------- settings

    function renderSettings() {
        const system = state.system || {};
        const settings = state.settings || {};
        const ramMb = system.ram_mb || settings.ram_mb || 4096;
        $('#ram-slider').value = String(ramMb);
        $('#ram-slider').max = String(system.max_ram_mb || 16384);
        $('#ram-value').textContent = ramText(ramMb);
        $('#ram-desc').textContent = `Выделяется для JVM. Всего в системе: ${system.total_ram_mb ? (system.total_ram_mb / 1024).toFixed(0) : '—'} ГБ, рекомендуется ${system.recommended_ram_mb ? (system.recommended_ram_mb / 1024).toFixed(0) : '—'} ГБ.`;
        $('#path-input').value = system.game_dir || settings.game_dir || '';
        $('#path-info').textContent = `Свободно на диске: ${system.free_space || '—'}`;
        $('#path-warning').textContent = (system.drive || '').toUpperCase() === 'C:'
            ? 'Внимание: папка находится на диске C: — она будет занимать место на системном диске.'
            : '';
        const java = system.java;
        $('#java-status').textContent = java ? 'Java готова' : 'Java ещё не установлена — появится при первом запуске.';
        $('#java-status').className = `java-status ${java ? 'ready' : ''}`;
        $('#java-path').textContent = java ? java.path : `${system.game_dir || ''}\\runtime`;
        $('#setting-minimize').checked = Boolean(system.minimize_on_launch);
        $('#setting-skins').checked = Boolean(system.skins_enabled);
        $('#settings-version').textContent = `v${system.app_version || '1.0.7'} · портативная установка · config.json рядом с .exe`;
        renderHome();
    }

    async function applyGameDir() {
        const result = await call('set_game_dir', $('#path-input').value);
        if (!result.ok) {
            $('#path-warning').textContent = result.message || 'Не удалось изменить папку.';
            return;
        }
        applySystemResult(result);
        toast('Папка игры обновлена', 'success');
    }

    function applySystemResult(result) {
        if (result.system) state.system = result.system;
        if (result.profile) state.profile = result.profile;
        if (result.profiles) state.profiles = result.profiles;
        if (result.active_id) state.activeBuildId = result.active_id;
        renderHome();
        renderSettings();
        renderVersions();
        renderSidebar();
        refreshModsForBuild(true);
    }

    // ------------------------------------------------------------------ dialogs

    let modalResolve = null;

    function openModal({ title, body, footer, className = '' }) {
        parkAccountsPane();
        $('#modal-title').textContent = title;
        $('#modal-body').innerHTML = body;
        $('#modal-footer').innerHTML = footer || '';
        $('#modal').className = `modal ${className}`.trim();
        $('#modal-overlay').style.display = 'flex';
    }

    function closeModal() {
        parkAccountsPane();
        $('#modal-overlay').style.display = 'none';
        $('#modal-body').innerHTML = '';
        $('#modal-footer').innerHTML = '';
        if (modalResolve) {
            const resolve = modalResolve;
            modalResolve = null;
            resolve(false);
        }
    }

    function resolveModal(value) {
        parkAccountsPane();
        $('#modal-overlay').style.display = 'none';
        if (modalResolve) {
            const resolve = modalResolve;
            modalResolve = null;
            resolve(value);
        }
    }

    function confirmDialog(title, message) {
        return new Promise((resolve) => {
            modalResolve = resolve;
            openModal({
                title,
                body: `<p class="modal-text">${escapeHtml(message)}</p>`,
                footer: `<button class="btn btn-outline" data-modal="cancel">Отмена</button><button class="btn btn-primary" data-modal="ok">ОК</button>`,
            });
        });
    }

    // Сборка и скачанная версия лежат в разных папках — удаляем по отдельности.
    function chooseBuildDeletion(buildName, versionLabel) {
        return new Promise((resolve) => {
            modalResolve = resolve;
            openModal({
                title: 'Удаление сборки',
                body: `
                    <p class="delete-choice-target"><span>Сборка</span><b>${escapeHtml(buildName)}</b></p>
                    ${versionLabel ? `<p class="delete-choice-target"><span>Версия</span><code>${escapeHtml(versionLabel)}</code></p>` : ''}
                    <p class="modal-text">Выберите, что удалять.</p>
                    <ul class="delete-choice-list">
                        <li>
                            <strong>Только сборку и её моды</strong>
                            <span>Карточка сборки и папка профиля сборки. Скачанная версия останется на диске.</span>
                        </li>
                        <li>
                            <strong>Сборку и файлы версии</strong>
                            <span>Дополнительно удаляется папка версии из .minecraft\\versions.</span>
                        </li>
                    </ul>`,
                footer: `
                    <button class="btn btn-outline" data-modal="cancel">Отмена</button>
                    <button class="btn btn-secondary" id="del-build-only">Удалить только сборку и её моды</button>
                    <button class="btn btn-danger" id="del-build-version">Удалить сборку и файлы версии</button>`,
            });
            $('#del-build-only').addEventListener('click', () => resolveModal('build'));
            $('#del-build-version').addEventListener('click', () => resolveModal('build_version'));
        });
    }

    function chooseVersionDeletion(plan) {
        const builds = (plan.builds || []).map((build) => build.name).filter(Boolean);
        const dependents = plan.dependents || [];
        return new Promise((resolve) => {
            modalResolve = resolve;
            openModal({
                title: 'Удаление версии',
                body: `
                    <p class="delete-choice-target"><span>Версия</span><code>${escapeHtml(plan.installed_id)}</code></p>
                    <p class="modal-text">Папка версии будет полностью удалена из .minecraft\\versions, после чего версия снова станет доступной для установки.</p>
                    ${builds.length ? `<p class="delete-choice-target"><span>Сборки этой версии</span><b>${escapeHtml(builds.join(', '))}</b></p><p class="delete-choice-note">Сборки будут удалены вместе с версией.</p>` : ''}
                    ${dependents.length ? `<p class="delete-choice-target"><span>Профили на этой базе</span><b>${escapeHtml(dependents.join(', '))}</b></p><p class="delete-choice-note">Эти профили ядра будут удалены вместе с базовой версией.</p>` : ''}
                    ${plan.base_orphan ? '<p class="delete-choice-note">Базовая версия Minecraft больше не используется и будет удалена вместе с этой.</p>' : ''}`,
                footer: `
                    <button class="btn btn-outline" data-modal="cancel">Отмена</button>
                    ${builds.length || dependents.length ? '' : '<button class="btn btn-danger" id="del-version-only">Удалить версию</button>'}
                    ${builds.length || dependents.length ? '<button class="btn btn-danger" id="del-version-builds">Удалить версию и связанные сборки</button>' : ''}`,
            });
            const only = $('#del-version-only');
            if (only) only.addEventListener('click', () => resolveModal('version'));
            const withBuilds = $('#del-version-builds');
            if (withBuilds) withBuilds.addEventListener('click', () => resolveModal('version_builds'));
        });
    }

    function showLoader(title, message, percent) {
        const overlay = $('#loader-overlay');
        if (!overlay) return;
        $('#loader-title').textContent = title;
        $('#loader-message').textContent = message;
        const bar = $('#loader-progress');
        bar.style.display = 'block';
        bar.firstElementChild.style.width = `${Math.max(0, Math.min(100, percent || 0))}%`;
        $('#loader-percent').textContent = percent ? `${Math.round(percent)}%` : '';
        overlay.style.display = 'flex';
    }

    function hideLoader() {
        const overlay = $('#loader-overlay');
        if (overlay) overlay.style.display = 'none';
    }

    let lastToastText = '';
    let lastToastNode = null;

    function toast(message, kind = 'info', timeout = 3800) {
        if (!message) return;
        const container = $('#toast-container');
        if (!container) return;
        // Identical consecutive toasts are suppressed instead of stacking.
        if (message === lastToastText && lastToastNode && lastToastNode.isConnected) return;
        lastToastText = message;
        const node = document.createElement('div');
        node.className = `toast ${kind}`;
        node.innerHTML = `<span class="toast-message">${escapeHtml(message)}</span><button class="toast-close" aria-label="Закрыть">×</button>`;
        container.appendChild(node);
        lastToastNode = node;
        const close = () => {
            node.style.opacity = '0';
            node.style.transform = 'translateX(20px)';
            window.setTimeout(() => node.remove(), 220);
        };
        node.querySelector('.toast-close').addEventListener('click', close);
        window.setTimeout(close, timeout);
    }

    async function copyText(text, message) {
        if (!text) return;
        const result = await call('copy_text', text);
        if (result.ok) toast(message || 'Скопировано', 'success');
    }

    // ------------------------------------------------------------------ theme

    const hexToRgb = (hex) => {
        const value = String(hex || '').replace('#', '');
        const full = value.length === 3 ? value.split('').map((ch) => ch + ch).join('') : value;
        const number = parseInt(full.slice(0, 6).padEnd(6, '0'), 16);
        return { r: (number >> 16) & 255, g: (number >> 8) & 255, b: number & 255 };
    };

    const luminance = (hex) => {
        const { r, g, b } = hexToRgb(hex);
        return (0.299 * r + 0.587 * g + 0.114 * b) / 255;
    };

    const mixHex = (a, b, t) => {
        const ca = hexToRgb(a);
        const cb = hexToRgb(b);
        const mix = (x, y) => Math.round(x + (y - x) * Math.max(0, Math.min(1, t)));
        const to = (n) => n.toString(16).padStart(2, '0');
        return `#${to(mix(ca.r, cb.r))}${to(mix(ca.g, cb.g))}${to(mix(ca.b, cb.b))}`;
    };

    const THEME_BASE = {
        dark: { gradient_top: '#0b0b0d', background: '#0b0b0d', accent: '#ffffff', sidebar_bg: '#0f0f11' },
        light: { gradient_top: '#eceef2', background: '#e6e9ef', accent: '#16202e', sidebar_bg: '#eef1f5' },
        custom: { gradient_top: '#0b0b0d', background: '#0b0b0d', accent: '#ffffff', sidebar_bg: '#0f0f11' },
    };

    // A curated palette tints whichever theme (dark / light / custom) is active.
    function themeColors(theme) {
        const name = (theme && theme.name) || 'dark';
        const base = Object.assign({}, THEME_BASE[name] || THEME_BASE.dark);
        if (theme && theme.palette) return Object.assign(base, theme.colors || {});
        return name === 'custom' ? Object.assign(base, theme.colors || {}) : base;
    }

    function applyTheme(theme) {
        if (!theme) return;
        const root = document.documentElement;
        const name = theme.name || 'dark';
        const colors = themeColors(theme);
        const tinted = Boolean(theme.palette);
        root.dataset.theme = name;
        root.dataset.tint = tinted ? '1' : '0';
        const light = luminance(colors.background) > 0.55;
        root.dataset.scheme = light ? 'light' : 'dark';
        const rawAccent = name === 'light' && luminance(colors.accent) > 0.8 ? '#16202E' : colors.accent;
        // On a light backdrop a bright accent reads as a smear: deepen it so the
        // chips, borders and labels keep their contrast.
        const accentColor = light ? mixHex(rawAccent, '#000000', 0.28) : rawAccent;
        const fg = light ? '#16202E' : '#F0F4FA';
        root.style.setProperty('--c-grad', colors.gradient_top);
        root.style.setProperty('--c-bg', colors.background);
        root.style.setProperty('--c-accent', accentColor);
        root.style.setProperty('--theme-fg', fg);
        root.style.setProperty('--sidebar-bg', colors.sidebar_bg || (light ? '#eef1f5' : '#0f0f11'));
        root.style.setProperty('--bg-elevated', light ? mixHex(colors.background, '#ffffff', 0.7) : mixHex(colors.background, '#ffffff', 0.12));
        root.style.setProperty('--theme-fg-muted', mixHex(colors.background, fg, 0.72));
        root.style.setProperty('--theme-fg-dim', mixHex(colors.background, fg, 0.5));
        root.style.setProperty('--theme-card', mixHex(colors.background, light ? '#000000' : '#ffffff', 0.1));
        root.style.setProperty('--theme-card-alt', mixHex(colors.background, light ? '#000000' : '#ffffff', 0.17));
        root.style.setProperty('--theme-card-hover', mixHex(colors.background, light ? '#000000' : '#ffffff', 0.26));
        root.style.setProperty('--theme-border', mixHex(colors.background, fg, 0.24));
        root.style.setProperty('--theme-border-soft', mixHex(colors.background, fg, 0.15));
        root.style.setProperty('--theme-input', light ? mixHex(colors.background, '#ffffff', 0.55) : mixHex(colors.background, '#000000', 0.18));
        root.style.setProperty('--theme-primary', light ? '#16202E' : '#FFFFFF');
        root.style.setProperty('--theme-primary-text', light ? '#FFFFFF' : '#0A0E16');
        root.style.setProperty('--theme-accent-text', luminance(accentColor) > 0.6 ? '#0A0E16' : '#FFFFFF');
    }

    function fillThemeControls() {
        if (!state.theme) return;
        $$('#theme-switch .seg-btn').forEach((item) => {
            item.classList.toggle('active', item.dataset.theme === state.theme.name);
            item.setAttribute('aria-checked', String(item.dataset.theme === state.theme.name));
        });
        $('#custom-theme-row').style.display = state.theme.name === 'custom' ? 'flex' : 'none';
        const colors = state.theme.colors || {};
        $('#theme-c-grad').value = colors.gradient_top || '#0b0b0d';
        $('#theme-c-bg').value = colors.background || '#0b0b0d';
        $('#theme-c-accent').value = colors.accent || '#ffffff';
        $('#theme-c-sidebar').value = colors.sidebar_bg || '#0f0f11';
        updatePaletteControls();
    }

    // ---------------------------------------------------------- accent palette

    const DEFAULT_ACCENT = '#ffffff';

    function hexToHsl(hex) {
        const { r, g, b } = hexToRgb(hex);
        const rn = r / 255;
        const gn = g / 255;
        const bn = b / 255;
        const max = Math.max(rn, gn, bn);
        const min = Math.min(rn, gn, bn);
        const delta = max - min;
        let hue = 0;
        if (delta) {
            if (max === rn) hue = ((gn - bn) / delta) % 6;
            else if (max === gn) hue = (bn - rn) / delta + 2;
            else hue = (rn - gn) / delta + 4;
        }
        hue = Math.round(hue * 60);
        if (hue < 0) hue += 360;
        const l = (max + min) / 2;
        const s = delta ? delta / (1 - Math.abs(2 * l - 1)) : 0;
        return { h: hue, s: Math.round(s * 100), l: Math.round(l * 100) };
    }

    function hslToHex(h, s, l) {
        const sn = Math.max(0, Math.min(100, s)) / 100;
        const ln = Math.max(0, Math.min(100, l)) / 100;
        const c = (1 - Math.abs(2 * ln - 1)) * sn;
        const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
        const m = ln - c / 2;
        let rgb;
        if (h < 60) rgb = [c, x, 0];
        else if (h < 120) rgb = [x, c, 0];
        else if (h < 180) rgb = [0, c, x];
        else if (h < 240) rgb = [0, x, c];
        else if (h < 300) rgb = [x, 0, c];
        else rgb = [c, 0, x];
        return `#${rgb
            .map((v) => Math.round((v + m) * 255).toString(16).padStart(2, '0'))
            .join('')}`;
    }

    function currentAccent() {
        return ((state.theme && state.theme.colors && state.theme.colors.accent) || DEFAULT_ACCENT).toUpperCase();
    }

    function updatePaletteControls() {
        const accent = currentAccent();
        const picker = $('#accent-color');
        const hue = $('#accent-hue');
        const value = $('#accent-value');
        if (picker && picker.value.toUpperCase() !== accent) picker.value = accent;
        if (hue) {
            const hsl = hexToHsl(accent);
            if (document.activeElement !== hue) hue.value = String(hsl.h);
        }
        if (value) value.textContent = accent;
        const palette = String((state.theme && state.theme.palette) || '').toUpperCase();
        $$('#accent-presets .accent-swatch').forEach((btn) => {
            const key = String(btn.dataset.accent || '').toUpperCase();
            btn.classList.toggle('active', palette ? key === palette : key === accent);
        });
    }

    let accentSaveTimer = null;

    function setAccent(hex, persist) {
        const accent = String(hex || '').trim();
        if (!/^#[0-9a-f]{6}$/i.test(accent)) return;
        if (!state.theme) state.theme = { name: 'dark', colors: {} };
        const baseColors = state.theme.palette
            ? themeColors(state.theme)
            : (state.theme.name === 'custom' ? Object.assign({}, THEME_BASE.custom, state.theme.colors || {}) : (THEME_BASE[state.theme.name] || THEME_BASE.dark));
        state.theme.palette = '';
        state.theme.colors = Object.assign({}, baseColors, { accent });
        applyTheme(state.theme);
        updatePaletteControls();
        const accentInput = $('#theme-c-accent');
        if (accentInput) accentInput.value = accent;
        if (!persist) return;
        if (accentSaveTimer) window.clearTimeout(accentSaveTimer);
        accentSaveTimer = window.setTimeout(() => {
            call('set_theme', state.theme.name || 'dark', state.theme.colors, '').catch(() => {});
        }, 350);
    }

    // Ready-made full palettes: a deep tinted backdrop harmonised with the accent.
    // Each preset has a dark (deep) and a light (soft tint) variant.
    const ACCENT_PRESETS = {
        '#FF4D4D': {
            dark: { gradient_top: '#2a1318', background: '#170c0f', accent: '#FF4D4D', sidebar_bg: '#100a0c' },
            light: { gradient_top: '#f9edee', background: '#f5e8e9', accent: '#E5484D', sidebar_bg: '#efe1e3' },
        },
        '#FF9F1C': {
            dark: { gradient_top: '#2a1c0e', background: '#17110a', accent: '#FF9F1C', sidebar_bg: '#100c07' },
            light: { gradient_top: '#faf4ea', background: '#f6efe4', accent: '#D9821A', sidebar_bg: '#f0e7d9' },
        },
        '#FFD60A': {
            dark: { gradient_top: '#262310', background: '#15130a', accent: '#FFD60A', sidebar_bg: '#0f0e07' },
            light: { gradient_top: '#f9f7e9', background: '#f5f3e2', accent: '#C9A400', sidebar_bg: '#efeccf' },
        },
        '#34D399': {
            dark: { gradient_top: '#10241c', background: '#0b1612', accent: '#34D399', sidebar_bg: '#08100d' },
            light: { gradient_top: '#edf5ef', background: '#e6efe9', accent: '#1FA97A', sidebar_bg: '#dfeae3' },
        },
        '#00D4FF': {
            dark: { gradient_top: '#0f2531', background: '#0a151b', accent: '#00D4FF', sidebar_bg: '#071016' },
            light: { gradient_top: '#ebf5f8', background: '#e4eff3', accent: '#0B9FC4', sidebar_bg: '#dbe8ee' },
        },
        '#4C7DFF': {
            dark: { gradient_top: '#141c33', background: '#0d1120', accent: '#4C7DFF', sidebar_bg: '#080b15' },
            light: { gradient_top: '#eef2fa', background: '#e8ecf6', accent: '#3F6EE6', sidebar_bg: '#dfe5f2' },
        },
        '#A855F7': {
            dark: { gradient_top: '#1e1430', background: '#130d1c', accent: '#A855F7', sidebar_bg: '#0c0814' },
            light: { gradient_top: '#f4effa', background: '#efe9f6', accent: '#8E44E0', sidebar_bg: '#e7dff1' },
        },
    };

    function onAccentPreset(event) {
        const swatch = event.target.closest('[data-accent]');
        if (!swatch) return;
        const key = String(swatch.dataset.accent || '').toUpperCase();
        const preset = ACCENT_PRESETS[key];
        if (!preset) {
            setAccent(swatch.dataset.accent, true);
            return;
        }
        const name = (state.theme && state.theme.name) || 'dark';
        const current = themeColors(state.theme);
        // A preset always tints the theme that is active right now: the dark
        // and light tabs stay selected instead of jumping to "Своя палитра".
        const lightNow = luminance(current.background) > 0.55;
        const variant = Object.assign({}, lightNow ? preset.light : preset.dark);
        state.theme = Object.assign({}, state.theme, { name, palette: key, colors: variant });
        applyTheme(state.theme);
        fillThemeControls();
        if (accentSaveTimer) window.clearTimeout(accentSaveTimer);
        call('set_theme', name, variant, key).catch(() => {});
    }

    function onAccentHue(event) {
        const hue = Number(event.target.value) || 0;
        const base = hexToHsl(currentAccent());
        // Keep the palette readable: vivid saturation, mid-high lightness.
        const saturation = Math.max(55, Math.min(base.s, 95));
        const lightness = Math.max(45, Math.min(base.l || 60, 68));
        setAccent(hslToHex(hue, saturation, lightness), true);
    }

    // ---------------------------------------------------------------- language

    function fillLanguageControls() {
        const lang = state.language || 'ru';
        $$('#language-switch .seg-btn').forEach((btn) => {
            const active = btn.dataset.lang === lang;
            btn.classList.toggle('active', active);
            btn.setAttribute('aria-checked', String(active));
        });
    }

    async function onLanguageSwitch(event) {
        const button = event.target.closest('[data-lang]');
        if (!button) return;
        const lang = button.dataset.lang;
        state.language = lang;
        if (window.I18N) window.I18N.set(lang);
        fillLanguageControls();
        renderSidebar();
        renderHome();
        renderVersions();
        renderMods();
        renderSettings();
        renderFriends();
        renderSkinCategories();
        renderSidebarFriends();
        if (state.mods.loaded && state.page === 'chat') renderChatDialogs();
        const result = await call('set_setting', 'language', lang).catch(() => null);
        if (!result || !result.ok) toast('Язык сохранён только до перезапуска', 'info');
    }

    async function onThemeSwitch(event) {
        const button = event.target.closest('[data-theme]');
        if (!button) return;
        const target = button.dataset.theme;
        const palette = (state.theme && state.theme.palette) || '';
        if (target === 'custom') {
            const result = await call('set_theme', 'custom', state.theme && state.theme.colors, palette);
            if (!result.ok) {
                toast(result.message || 'Не удалось сменить тему', 'error');
                return;
            }
            state.theme = result.theme;
            applyTheme(state.theme);
            fillThemeControls();
            renderHome();
            renderVersions();
            return;
        }
        // Switching dark ⇄ light keeps the curated palette, in its matching variant.
        let colors = null;
        if (palette && ACCENT_PRESETS[palette]) {
            colors = Object.assign({}, ACCENT_PRESETS[palette][target === 'light' ? 'light' : 'dark']);
        }
        const result = await call('set_theme', target, colors, colors ? palette : '');
        if (!result.ok) {
            toast(result.message || 'Не удалось сменить тему', 'error');
            return;
        }
        state.theme = result.theme;
        applyTheme(state.theme);
        fillThemeControls();
        renderHome();
        renderVersions();
    }

    // --------------------------------------------------------------- sidebar

    function friendSidebarRowHtml(friend, head) {
        let status = 'В сети';
        if (friend.status === 'hosting') status = 'Создал сервер';
        else if (friend.status === 'playing') status = `Играет: ${friend.game_version || ''}`.trim();
        const avatar = head
            ? `<img class="sf-avatar" src="${head}" alt="" loading="lazy">`
            : `<span class="sf-avatar sf-letter">${escapeHtml((friend.nickname || '?').slice(0, 1).toUpperCase())}</span>`;
        return `<button class="sf-row sf-friend" data-page-link="chat" data-friend-id="${escapeHtml(friend.id)}" title="${escapeHtml(friend.nickname)} · ${escapeHtml(status)} — открыть чат">${avatar}<span class="sf-dot ${friend.status}"></span><span class="sf-info"><span class="sf-name">${escapeHtml(friend.nickname)}</span><span class="sf-status">${escapeHtml(status)}</span></span></button>`;
    }

    function renderSidebarFriends() {
        const wrap = $('#sidebar-friends');
        if (!wrap) return;
        wrap.classList.add('has-items');
        const online = (state.friends.friends || []).filter((friend) => friend.is_online);
        if (!online.length) {
            wrap.innerHTML = `
                <div class="sf-list">
                    <button class="sf-row sf-empty" data-page-link="friends" title="Никого нет в сети · Найти друзей">
                        <span class="sf-avatar sf-letter sf-plus">+</span>
                        <span class="sf-info"><span class="sf-name">Никого нет в сети</span><span class="sf-status">Найти друзей</span></span>
                    </button>
                </div>`;
            return;
        }
        const shown = online.slice(0, 5);
        const extra = online.length - shown.length;
        wrap.innerHTML = `
            <div class="sf-list">${shown.map((friend) => friendSidebarRowHtml(friend, state.friendHeads[friend.nickname])).join('')}</div>
            ${extra > 0 ? `<div class="sf-more">ещё ${extra}</div>` : ''}`;
    }

    async function loadFriendHeads() {
        try {
            const result = await call('get_friend_heads');
            if (result.ok && result.heads) {
                state.friendHeads = result.heads;
                renderSidebarFriends();
            }
        } catch (error) { /* ignore */ }
    }

    // ------------------------------------------------------------------ mods

    const formatCount = (value) => {
        const number = Number(value) || 0;
        if (number >= 1000000) return `${(number / 1000000).toFixed(1)}M`;
        if (number >= 1000) return `${(number / 1000).toFixed(1)}k`;
        return String(number);
    };

    const MODS_CONTENT = {
        mod: { label: 'Моды', folder: 'mods', empty: 'Найдите мод на вкладке «Поиск» и нажмите «Установить» — .jar появится в папке mods.' },
        shader: { label: 'Шейдеры', folder: 'shaderpacks', empty: 'Найдите шейдер и установите его — .zip появится в папке shaderpacks.' },
        resourcepack: { label: 'Текстур-паки', folder: 'resourcepacks', empty: 'Найдите текстур-пак и установите его — .zip появится в папке resourcepacks.' },
        modpack: { label: 'Сборки', folder: 'mods', empty: 'Выберите готовую сборку выше и нажмите «Установить» — лаунчер скачает ядро и моды в новую сборку.' },
    };

    // Слаг(ы) Modrinth → подпись кнопки. Несколько slug через запятую = «ИЛИ» в одной группе фасетов.
    const MODS_CATEGORIES = {
        mod: [
            ['all', 'Все'],
            ['optimization', 'Оптимизация'],
            ['adventure', 'Приключения'],
            ['magic,technology', 'Магия и технологии'],
            ['utility', 'Утилиты'],
            ['worldgen,decoration', 'Мир и декор'],
            ['library', 'Библиотеки'],
        ],
        shader: [
            ['all', 'Все'],
            ['realistic', 'Реалистичные'],
            ['vanilla-like', 'Ванильные'],
            ['fantasy', 'Фэнтези'],
            ['low,potato', 'Лёгкие/FPS'],
            ['shadows,reflections', 'Тени и свет'],
        ],
        resourcepack: [
            ['all', 'Все'],
            ['vanilla-like', 'Улучшенная ваниль'],
            ['realistic', 'Реализм'],
            ['utility', 'PvP/Утилиты'],
            ['simplistic', 'Упрощённые/FPS'],
            ['16x,32x,64x', '16x/32x/64x'],
        ],
        modpack: [
            ['all', 'Все'],
            ['optimization', 'Оптимизация / слабые ПК'],
            ['magic', 'Магия'],
            ['adventure', 'Приключения'],
            ['technology', 'Технологии / индустрия'],
            ['rpg', 'RPG и фэнтези'],
            ['vanilla', 'Ванила+'],
            ['horror', 'Хоррор'],
        ],
    };

    function renderModsCategories() {
        const box = $('#mods-categories');
        if (!box) return;
        const list = MODS_CATEGORIES[state.mods.contentType] || MODS_CATEGORIES.mod;
        if (!list.some((entry) => entry[0] === state.mods.category)) state.mods.category = 'all';
        box.innerHTML = list.map(([slug, label]) => {
            const active = slug === state.mods.category;
            return `<button class="category-pill${active ? ' active' : ''}" type="button" data-category="${escapeHtml(slug)}" aria-pressed="${active}">${label}</button>`;
        }).join('');
    }

    function initModsSelects() {
        const loader = $('#mods-loader');
        const profileLoader = state.profile ? String(state.profile.loader || '').toLowerCase() : '';
        const supported = ['fabric', 'forge', 'neoforge', 'quilt'];
        if (profileLoader) {
            // Forge + OptiFine / Fabric + OptiFine search the catalog through
            // their real loader, the OptiFine side is already a mod file.
            const value = supported.includes(baseLoader(profileLoader)) ? baseLoader(profileLoader) : '';
            loader.value = value;
            state.mods.loader = value;
        } else if (state.mods.contentType === 'modpack') {
            loader.value = '';
            state.mods.loader = '';
        }
        const gv = $('#mods-game-version');
        const releases = state.serverVersions.length
            ? state.serverVersions
            : state.versions.filter((entry) => entry.type === 'release').map((entry) => entry.id);
        const profileVersion = state.profile ? (state.profile.mc_version || state.profile.installed_id || '') : '';
        const unique = Array.from(new Set([profileVersion, ...releases].filter(Boolean)));
        const parts = ['<option value="">Все версии</option>'];
        unique.slice(0, 80).forEach((id) => {
            const label = id === profileVersion && profileVersion ? `${id} · текущая` : id;
            parts.push(`<option value="${escapeHtml(id)}" ${id === (state.mods.gv || profileVersion) ? 'selected' : ''}>${escapeHtml(label)}</option>`);
        });
        gv.innerHTML = parts.join('');
        state.mods.gv = profileVersion || (unique[0] || '');
        if (profileVersion) gv.value = profileVersion;
    }

    function modsContextKey() {
        const profile = state.profile || {};
        return [
            state.activeBuildId || '',
            profile.installed_id || '',
            profile.mc_version || '',
            profile.loader || '',
            profile.loader_version || '',
            state.mods.contentType,
            state.mods.engine,
        ].join('|');
    }

    function syncModsModeButtons() {
        $$('#mods-mode .seg-btn').forEach((item) => {
            const active = item.dataset.mode === state.mods.mode;
            item.classList.toggle('active', active);
            item.setAttribute('aria-checked', String(active));
        });
        renderDownloadsCount();
    }

    function renderDownloadsCount() {
        const badge = $('#mods-downloads-count');
        if (!badge) return;
        const active = state.downloads.filter((item) => item.state === 'active').length;
        badge.textContent = String(active);
        badge.hidden = active === 0;
    }

    function syncModsContext() {
        const content = MODS_CONTENT[state.mods.contentType];
        $$('#mods-content-type .seg-btn').forEach((button) => {
            const active = button.dataset.type === state.mods.contentType;
            button.classList.toggle('active', active);
            button.setAttribute('aria-checked', String(active));
            button.setAttribute('aria-pressed', String(active));
        });
        renderModsCategories();
        $('#mods-loader').disabled = state.mods.contentType !== 'mod' && state.mods.contentType !== 'modpack';
        const search = $('#mods-search');
        const searchButton = $('#btn-mods-search');
        const searching = state.mods.mode === 'search';
        if (search) search.hidden = !searching;
        if (searchButton) searchButton.hidden = !searching;
        const target = $('#mods-target-build');
        const path = $('#mods-target-path');
        const targetName = state.profile ? (state.profile.label || state.profile.installed_id || state.profile.mc_version || 'Текущая сборка') : 'Сборка не выбрана';
        const targetPath = state.activeBuildId ? `profiles\\${state.activeBuildId}\\${content.folder}` : `profiles\\<id>\\${content.folder}`;
        if (target) target.textContent = targetName;
        if (path) path.textContent = targetPath;
        const contextBuild = $('#mods-context-build');
        const contextPath = $('#mods-context-path');
        if (contextBuild) contextBuild.textContent = targetName;
        if (contextPath) contextPath.textContent = targetPath;
        const folderButton = $('#btn-mods-folder');
        if (folderButton) folderButton.textContent = content.folder === 'mods' ? 'Папка mods' : content.folder === 'shaderpacks' ? 'Папка шейдеров' : 'Папка текстур-паков';
        syncModsModeButtons();
        renderModsEnginePanel();
        renderModsCrossHint();
        renderPackTargetSelect();
        renderModsCompat();
        renderModsSummary();
    }

    function renderPackTargetSelect() {
        const select = $('#mods-pack-target');
        const label = $('#mods-pack-target-label');
        if (!select) return;
        const show = state.mods.contentType === 'modpack';
        select.hidden = !show;
        if (label) label.hidden = !show;
        if (!show) return;
        const builds = state.builds || [];
        const parts = ['<option value="">Новая сборка (создать автоматически)</option>'];
        builds.forEach((build) => {
            const name = build.name || build.installed_id || build.mc_version || build.id;
            const version = build.mc_version || build.installed_id || '';
            parts.push(
                `<option value="${escapeHtml(build.id)}">${escapeHtml(name)} · ${escapeHtml(String(version))} ${escapeHtml(loaderLabel(build.loader))}</option>`
            );
        });
        select.innerHTML = parts.join('');
        if (!builds.some((build) => build.id === state.mods.packTarget)) state.mods.packTarget = '';
        select.value = state.mods.packTarget;
    }

    function renderModsSummary() {
        const content = MODS_CONTENT[state.mods.contentType];
        const count = $('#mods-installed-count');
        const detail = $('#mods-installed-detail');
        if (!count || !detail) return;
        const items = state.mods.installed || [];
        const disabled = items.filter((item) => item.disabled).length;
        count.textContent = String(items.length);
        detail.textContent = state.mods.contentType === 'modpack'
            ? `Моды текущей сборки · включено ${items.length - disabled}`
            : `${content.label} · включено ${items.length - disabled} · выключено ${disabled}`;
        const box = $('#mods-installed-breakdown');
        if (box) {
            const summary = state.mods.summary || {};
            box.innerHTML = ['mod', 'shader', 'resourcepack'].map((type) => {
                const info = summary[type] || { total: 0 };
                return `<span class="breakdown-item"><strong>${Number(info.total) || 0}</strong><span>${MODS_CONTENT[type].label.toLowerCase()}</span></span>`;
            }).join('');
        }
    }

    async function refreshBuildContentSummary() {
        const buildId = state.activeBuildId;
        if (!buildId) {
            state.mods.summary = null;
            renderModsSummary();
            return;
        }
        try {
            const result = await call('get_build_content_summary', buildId);
            if (result.ok && state.activeBuildId === buildId) {
                state.mods.summary = result.summary || {};
                renderModsSummary();
            }
        } catch (error) { /* счётчики обновятся при следующем открытии */ }
    }

    function refreshModsForBuild(force = false) {
        const key = modsContextKey();
        if (!force && key === state.mods.contextKey) {
            loadInstalledMods();
            return;
        }
        state.mods.contextKey = key;
        state.mods.requestId += 1;
        state.mods.installedRequestId += 1;
        state.mods.items = [];
        state.mods.installed = [];
        state.mods.installedFiles = [];
        state.mods.icons = {};
        state.mods.summary = null;
        state.mods.compat = null;
        state.mods.compatKey = '';
        state.mods.directory = '';
        state.mods.total = 0;
        state.mods.offset = 0;
        state.mods.error = '';
        state.mods.busy = false;
        state.mods.loaded = false;
        initModsSelects();
        syncModsContext();
        loadInstalledMods();
        if (state.page === 'mods') {
            if (state.mods.mode === 'search') searchMods(true);
            else renderMods();
        }
    }

    function onModsShow() {
        initModsSelects();
        if (!state.mods.contextKey || state.mods.contextKey !== modsContextKey()) refreshModsForBuild(true);
        else {
            syncModsContext();
            loadInstalledMods();
        }
        fillThemeControls();
        if (state.mods.mode === 'search' && !state.mods.items.length && !state.mods.busy) searchMods(true);
        else renderMods();
        refreshModsCompat();
    }

    function onModsMode(event) {
        const button = event.target.closest('[data-mode]');
        if (!button) return;
        state.mods.mode = button.dataset.mode;
        syncModsModeButtons();
        if (state.mods.mode === 'installed') loadInstalledMods();
        else if (state.mods.mode === 'downloads') renderMods();
        else if (!state.mods.items.length) searchMods(true);
        else renderMods();
    }

    function onModsContentType(event) {
        const button = event.target.closest('[data-type]');
        if (!button || button.dataset.type === state.mods.contentType) return;
        state.mods.contentType = button.dataset.type;
        state.mods.engine = 'all';
        state.mods.category = 'all';
        refreshModsForBuild(true);
    }

    function onModsCategory(event) {
        const button = event.target.closest('[data-category]');
        if (!button || button.disabled || button.dataset.category === state.mods.category) return;
        state.mods.category = button.dataset.category;
        syncModsContext();
        if (state.mods.mode === 'search') searchMods(true);
    }

    const MODS_ENGINES = {
        shader: [
            ['all', 'Все (OptiFine / Iris)'],
            ['optifine', 'OptiFine'],
            ['iris', 'Iris / Oculus'],
        ],
        resourcepack: [
            ['all', 'Все ядра'],
            ['universal', 'Универсальные (любое ядро)'],
        ],
    };

    function renderModsEnginePanel() {
        const panel = $('#mods-engine-panel');
        if (!panel) return;
        const options = MODS_ENGINES[state.mods.contentType];
        panel.hidden = !options;
        if (!options) return;
        const title = $('#mods-engine-title');
        if (title) title.textContent = state.mods.contentType === 'shader' ? 'Движок шейдеров' : 'Совместимость';
        const pills = $('#mods-engine-pills');
        if (pills) {
            if (!options.some(([slug]) => slug === state.mods.engine)) state.mods.engine = 'all';
            pills.innerHTML = options.map(([slug, label]) => {
                const active = slug === state.mods.engine;
                return `<button class="category-pill${active ? ' active' : ''}" type="button" data-engine="${slug}" aria-pressed="${active}">${label}</button>`;
            }).join('');
        }
        const note = $('#mods-engine-note');
        if (note) {
            note.textContent = state.mods.contentType === 'shader'
                ? 'OptiFine шейдеры ставят в OptiFine-сборку, Iris — в Fabric с модом Oculus.'
                : 'Универсальные текстур-паки работают на любом ядре без оптимизационных модов.';
        }
    }

    function renderModsCrossHint() {
        const box = $('#mods-cross-hint');
        if (!box) return;
        const optifine = state.mods.contentType === 'mod'
            && state.profile
            && String(state.profile.loader || '').toLowerCase() === 'optifine';
        box.hidden = !optifine;
        if (!optifine) return;
        const text = $('#mods-cross-text');
        if (text) text.textContent = 'Это OptiFine-сборка: шейдеры и текстур-паки лежат в ней же, но ищутся по другим фильтрам.';
    }

    function onModsEngine(event) {
        const button = event.target.closest('[data-engine]');
        if (!button || button.dataset.engine === state.mods.engine) return;
        state.mods.engine = button.dataset.engine;
        renderModsEnginePanel();
        if (state.mods.mode === 'search') searchMods(true);
    }

    function onModsCrossHint(event) {
        const button = event.target.closest('[data-cross-type]');
        if (!button) return;
        state.mods.contentType = button.dataset.crossType;
        state.mods.engine = 'all';
        state.mods.category = 'all';
        refreshModsForBuild(true);
    }

    // ------------------------------------------------------- mods: packs

    function packCardHtml(item) {
        const lang = state.language === 'ru' ? 'ru' : 'en';
        const tag = lang === 'ru' ? item.tag_ru : item.tag_en;
        const ram = lang === 'ru' ? item.ram_ru : item.ram_en;
        const desc = (lang === 'ru' ? item.description_ru : item.description_en) || item.description || '';
        const letter = escapeHtml((item.title || '?').slice(0, 1).toUpperCase());
        const cover = item.icon_url
            ? `<img class="pack-cover" src="${escapeHtml(item.icon_url)}" alt="" loading="lazy" decoding="async">`
            : `<div class="pack-cover pack-cover-letter">${letter}</div>`;
        const loader = item.loader ? loaderLabel(item.loader) : '';
        const versions = (item.game_versions || []).slice(0, 3).join(', ');
        return `<article class="pack-card" data-pack="${escapeHtml(item.project_id)}">
            <div class="pack-cover-wrap">
                ${cover}
                ${item.curated ? '<span class="pack-verified">Проверено</span>' : ''}
            </div>
            <div class="pack-body">
                <div class="pack-head">
                    <h3 class="pack-title">${escapeHtml(item.title)}</h3>
                    <span class="mod-downloads" title="Скачивания">⬇ ${formatCount(item.downloads)}</span>
                </div>
                <p class="pack-desc">${escapeHtml(desc)}</p>
                <div class="pack-tags">
                    ${tag ? `<span class="pack-badge pack-badge-tag">${escapeHtml(tag)}</span>` : ''}
                    ${ram ? `<span class="pack-badge pack-badge-ram">${escapeHtml(ram)}</span>` : ''}
                    ${loader ? `<span class="pack-badge pack-badge-loader">${loader}</span>` : ''}
                    ${item.version ? `<span class="pack-badge pack-badge-mc">${escapeHtml(item.version)}</span>` : ''}
                </div>
                <div class="pack-actions">
                    <div class="pack-install">
                        ${item.installed && item.build_id
                            ? `<span class="mod-installed" title="Сборка «${escapeHtml(item.build_name || item.title)}» уже создана">Установлено</span>
                               <button class="btn btn-danger btn-sm" type="button" data-remove-pack="${escapeHtml(item.build_id)}" data-remove-title="${escapeHtml(item.build_name || item.title)}">Удалить</button>`
                            : `<button class="btn btn-primary btn-sm" type="button" data-install-pack="${escapeHtml(item.project_id)}" data-pack-loader="${escapeHtml(item.loader || '')}">Установить</button>`}
                    </div>
                    <span class="pack-versions" title="Поддерживаемые версии игры">${escapeHtml(versions)}</span>
                </div>
                ${cardProgressHtml(`pack:${item.project_id}`)}
            </div>
        </article>`;
    }

    async function installModpack(projectId, loader, button) {
        const original = button.textContent;
        button.disabled = true;
        button.textContent = 'Готовим…';
        try {
            const result = await call('install_modpack', projectId, state.mods.gv, loader || state.mods.loader, state.mods.packTarget);
            if (result.ok) {
                state.mods.installing = { key: `pack:${projectId}` };
                renderMods();
                toast(result.message || 'Установка сборки началась', 'success', 6000);
            } else {
                button.disabled = false;
                button.textContent = original;
                toast(result.message || 'Не удалось установить сборку', 'error', 7000);
            }
        } catch (error) {
            button.disabled = false;
            button.textContent = original;
            toast((error && error.message) || 'Не удалось установить сборку', 'error', 7000);
        }
    }

    // -------------------------------------------------- mods: compatibility

    async function refreshModsCompat() {
        const panel = $('#mods-compat-panel');
        if (!panel) return;
        const applicable = state.mods.contentType === 'mod';
        panel.hidden = !applicable;
        if (!applicable) return;
        const env = $('#mods-compat-env');
        const buildId = state.activeBuildId || '';
        if (!buildId) {
            state.mods.compat = null;
            if (env) env.innerHTML = '<div class="compat-loading">Сначала создайте или выберите сборку.</div>';
            renderModsCompat();
            return;
        }
        const key = `${buildId}|${(state.mods.installed || []).map((item) => item.file).join(',')}`;
        if (key === state.mods.compatKey) {
            renderModsCompat();
            return;
        }
        state.mods.compatKey = key;
        if (env) env.innerHTML = '<div class="compat-loading">Проверяем сборку…</div>';
        try {
            const result = await call('get_mods_compat', buildId);
            if (buildId !== state.activeBuildId) return;
            if (result.ok && result.compat) {
                state.mods.compat = result.compat;
                renderModsCompat();
            } else if (env) {
                env.innerHTML = `<div class="compat-error">${escapeHtml(result.message || 'Не удалось проверить сборку')}</div>`;
            }
        } catch (error) {
            if (buildId !== state.activeBuildId) return;
            if (env) env.innerHTML = `<div class="compat-error">${escapeHtml((error && error.message) || 'Не удалось проверить сборку')}</div>`;
        }
    }

    function renderModsCompat() {
        const env = $('#mods-compat-env');
        const alerts = $('#mods-compat-alerts');
        const fix = $('#btn-mods-install-missing');
        if (!env || !alerts || !fix) return;
        const report = state.mods.compat;
        if (state.mods.contentType !== 'mod' || !report) {
            alerts.innerHTML = '';
            fix.hidden = true;
            if (state.mods.contentType === 'mod' && !report) {
                env.innerHTML = '<div class="compat-loading">Проверяем сборку…</div>';
            }
            return;
        }
        const lang = state.language === 'ru' ? 'ru' : 'en';
        const loadLabel = lang === 'ru' ? report.load_ru : report.load_en;
        env.innerHTML = `
            <div class="compat-env-row">
                <span class="compat-env-core">${escapeHtml(report.loader_name || 'Vanilla')} · ${escapeHtml(report.mc_version || '—')}</span>
                <span class="compat-load compat-load-${escapeHtml(report.load || 'light')}">${escapeHtml(loadLabel || '')}</span>
            </div>
            <div class="compat-env-row compat-env-sub">
                <span>Модов: ${Number(report.mod_count) || 0}${report.disabled_count ? ` · выключено ${Number(report.disabled_count)}` : ''}</span>
                <span>Опознано: ${Number(report.checked) || 0}/${Number(report.mod_count) || 0}</span>
            </div>`;
        const rows = [];
        (report.missing || []).forEach((dep) => {
            const needed = (dep.required_by || []).slice(0, 3).join(', ');
            rows.push(`<div class="compat-alert compat-alert-warn">
                <div class="compat-alert-text">${lang === 'ru' ? `Не хватает: ${escapeHtml(dep.title)}` : `Missing: ${escapeHtml(dep.title)}`}</div>
                ${needed ? `<div class="compat-alert-sub">${lang === 'ru' ? 'Нужен для' : 'Required by'}: ${escapeHtml(needed)}</div>` : ''}
            </div>`);
        });
        (report.conflicts || []).forEach((conflict) => {
            const severity = conflict.severity === 'error' ? 'error' : 'warn';
            rows.push(`<div class="compat-alert compat-alert-${severity}">
                <div class="compat-alert-text">${escapeHtml(lang === 'ru' ? conflict.text_ru : conflict.text_en)}</div>
            </div>`);
        });
        alerts.innerHTML = rows.length
            ? rows.join('')
            : `<div class="compat-alert compat-alert-ok">${lang === 'ru' ? 'Проблем не найдено — можно играть.' : 'No issues found.'}</div>`;
        fix.hidden = !(report.missing && report.missing.length);
    }

    async function installMissingDeps() {
        const button = $('#btn-mods-install-missing');
        if (!button || state.mods.compatBusy) return;
        const original = button.textContent;
        state.mods.compatBusy = true;
        button.disabled = true;
        button.textContent = 'Устанавливаю…';
        try {
            const result = await call('install_missing_deps', state.activeBuildId);
            if (result.ok) {
                toast(result.message || 'Зависимости установлены', 'success', 6000);
                if (result.compat) {
                    state.mods.compat = result.compat;
                    state.mods.compatKey = `${state.activeBuildId}|${(state.mods.installed || []).map((item) => item.file).join(',')}`;
                }
                state.mods.installedRequestId += 1;
                loadInstalledMods();
            } else {
                toast(result.message || 'Не удалось установить зависимости', 'error', 7000);
            }
        } catch (error) {
            toast((error && error.message) || 'Не удалось установить зависимости', 'error', 7000);
        } finally {
            state.mods.compatBusy = false;
            button.disabled = false;
            button.textContent = original;
        }
    }

    async function searchMods(reset = false) {
        const requestId = ++state.mods.requestId;
        const contextKey = modsContextKey();
        const buildId = state.activeBuildId;
        if (reset) {
            state.mods.offset = 0;
            state.mods.items = [];
            state.mods.total = 0;
            state.mods.error = '';
        }
        state.mods.query = $('#mods-search').value.trim();
        state.mods.busy = true;
        $('#mods-hint').textContent = 'Ищу на Modrinth…';
        try {
            const result = await withTimeout(
                call('search_mods', state.mods.query, state.mods.loader, state.mods.gv, state.mods.offset, 20, state.mods.contentType, state.mods.category, buildId, state.mods.engine),
                25000,
                'Modrinth не ответил за 25 секунд. Проверьте интернет и повторите поиск.'
            );
            if (requestId !== state.mods.requestId || contextKey !== modsContextKey()) return;
            if (!result.ok) throw new Error(result.message || 'Не удалось выполнить поиск.');
            if (result.build_id && result.build_id !== state.activeBuildId) {
                // The build changed while we were searching: keep the results
                // and follow the launcher instead of dropping them.
                state.activeBuildId = result.build_id;
                state.mods.contextKey = '';
            }
            state.mods.error = '';
            if (Array.isArray(result.installed_files)) {
                const alive = new Set(result.installed_files.map((name) => String(name).toLowerCase()));
                state.mods.installedFiles = Array.from(alive);
                state.mods.icons = Object.fromEntries(
                    Object.entries(state.mods.icons || {}).filter(([file]) => alive.has(String(file).toLowerCase()))
                );
            }
            const known = new Set(state.mods.items.map((item) => item.project_id));
            (result.items || []).forEach((item) => {
                if (!known.has(item.project_id)) state.mods.items.push(item);
            });
            state.mods.total = result.total || state.mods.items.length;
            state.mods.offset = state.mods.items.length;
            $('#mods-hint').textContent = '';
            renderMods();
        } catch (error) {
            if (requestId !== state.mods.requestId || contextKey !== modsContextKey()) return;
            state.mods.error = error && error.message ? String(error.message) : 'Поиск не удался.';
            $('#mods-hint').textContent = state.mods.error;
            renderMods();
        } finally {
            if (requestId === state.mods.requestId) state.mods.busy = false;
        }
    }

    function clearInstalledModsState() {
        state.mods.installed = [];
        state.mods.installedFiles = [];
        state.mods.icons = {};
        state.mods.directory = '';
        state.mods.loaded = false;
    }

    async function loadInstalledMods() {
        const requestId = ++state.mods.installedRequestId;
        // Под «Сборками» вкладка «Установленные» показывает список сборок,
        // а не файлы: папку mods читает другой тип контента.
        if (state.mods.contentType === 'modpack') {
            clearInstalledModsState();
            renderMods();
            return;
        }
        const contextKey = modsContextKey();
        const buildId = state.activeBuildId;
        try {
            const result = await call('list_mods', state.mods.contentType, buildId);
            if (requestId !== state.mods.installedRequestId || contextKey !== modsContextKey()) return;
            if (!result.ok) {
                clearInstalledModsState();
                if (/активная сборка изменилась/i.test(result.message || '')) refreshBuildsUi();
                if (state.mods.mode === 'installed') {
                    state.mods.error = result.message || 'Не удалось прочитать папку сборки.';
                    renderMods();
                } else {
                    renderModsSummary();
                }
                return;
            }
            if (result.build_id !== buildId) {
                clearInstalledModsState();
                refreshBuildsUi();
                renderMods();
                return;
            }
            state.mods.installed = result.items || [];
            state.mods.directory = result.directory || '';
            state.mods.installedFiles = state.mods.installed.map((item) => String(item.file || '').toLowerCase());
            state.mods.loaded = true;
            renderMods();
            refreshBuildContentSummary();
            refreshModsCompat();
            enrichModIcons(requestId, contextKey);
        } catch (error) {
            if (requestId !== state.mods.installedRequestId || contextKey !== modsContextKey()) return;
            clearInstalledModsState();
            if (state.mods.mode === 'installed') {
                state.mods.error = 'Не удалось прочитать папку сборки.';
                renderMods();
            } else {
                renderModsSummary();
            }
        }
    }

    async function enrichModIcons(requestId, contextKey) {
        const files = (state.mods.installed || []).map((item) => item.file);
        const buildId = state.activeBuildId;
        if (!files.length) {
            state.mods.icons = {};
            renderMods();
            return;
        }
        try {
            const result = await call('identify_mods', files, state.mods.contentType, buildId);
            if (requestId !== state.mods.installedRequestId || contextKey !== modsContextKey()) return;
            if (result.ok && result.items && result.build_id === buildId) {
                // identify_mods only answers for files present on disk, so replacing the
                // map is what keeps «Установлено» from surviving a deleted .jar.
                state.mods.icons = Object.assign({}, result.items);
                renderMods();
            }
        } catch (error) { /* icons are cosmetic */ }
    }

    function modInstallState(item) {
        if (item && typeof item.installed === 'boolean') {
            return { installed: item.installed, file: item.installed_file || '' };
        }
        const projectId = String((item && item.project_id) || '');
        if (projectId) {
            const entry = Object.entries(state.mods.icons || []).find(([, info]) => info && info.project_id === projectId);
            if (entry) return { installed: true, file: entry[0] };
        }
        const slug = String((item && item.slug) || '').toLowerCase();
        const title = String((item && item.title) || '').toLowerCase().replace(/\s+/g, '-');
        const match = (state.mods.installedFiles || []).find((raw) => {
            const base = String(raw).toLowerCase().replace(/\.(jar|zip)(\.disabled)?$/, '');
            return (slug && base.startsWith(slug)) || (title && base.startsWith(title));
        });
        return { installed: Boolean(match), file: match || '' };
    }

    function modIconHtml(src, letter) {
        const safe = escapeHtml((letter || '?').slice(0, 1).toUpperCase());
        if (!src) return `<span class="mod-icon mod-icon-letter">${safe}</span>`;
        return `<img class="mod-icon" src="${escapeHtml(src)}" alt="" loading="lazy" decoding="async" data-letter="${safe}"`
            + ` onerror='this.replaceWith(Object.assign(document.createElement("span"), {className: "mod-icon mod-icon-letter", textContent: this.dataset.letter}))'>`;
    }

    // Живой прогресс установки прямо в карточке: активна всегда одна задача,
    // поэтому шкала берётся из текущего элемента «Загрузок».
    function cardProgressHtml(key) {
        if (!state.mods.installing || state.mods.installing.key !== key) return '';
        return `<div class="card-progress" data-card-progress="${escapeHtml(key)}">
            <span class="card-progress-label">Подготовка…</span>
            <div class="card-progress-bar"><span class="card-progress-fill"></span></div>
        </div>`;
    }

    function updateInstallProgress() {
        const nodes = $$('[data-card-progress]');
        if (!nodes.length) return;
        const item = state.activeDownload;
        const percent = item ? Math.round(Math.max(0, Math.min(1, Number(item.percent) || 0)) * 100) : 0;
        const stage = (item && item.stage) || 'Подготовка…';
        nodes.forEach((node) => {
            const label = node.querySelector('.card-progress-label');
            const fill = node.querySelector('.card-progress-fill');
            if (label) label.textContent = item && item.maximum > 0 ? `${stage} · ${percent}%` : stage;
            if (fill) fill.style.width = `${percent}%`;
        });
    }

    function modCardHtml(item) {
        const content = MODS_CONTENT[state.mods.contentType];
        const icon = modIconHtml(item.icon_url, item.title);
        const install = modInstallState(item);
        const removeFile = escapeHtml(install.file);
        const installing = state.mods.installing && state.mods.installing.key === `mod:${item.project_id}`;
        const action = installing
            ? '<button class="btn btn-primary btn-sm" type="button" disabled>Устанавливаю…</button>'
            : install.installed
            ? `<span class="mod-installed" title="Файл лежит в папке ${content.folder}: ${escapeHtml(install.file || item.title)}">Установлено</span>`
                + (install.file
                    ? `<button class="btn btn-danger btn-sm" type="button" data-remove-mod="${removeFile}" data-remove-project="${escapeHtml(item.project_id)}" data-remove-title="${escapeHtml(item.title || '')}">Удалить</button>`
                    : '')
            : `<button class="btn btn-primary btn-sm" data-install-mod="${escapeHtml(item.project_id)}">Установить</button>`;
        return `<div class="mod-card">
            ${icon}
            <div class="mod-info">
                <div class="mod-name">${escapeHtml(item.title)}<span class="mod-downloads" title="Скачивания">⬇ ${formatCount(item.downloads)}</span></div>
                <div class="mod-desc">${escapeHtml(item.description || '')}</div>
                ${cardProgressHtml(`mod:${item.project_id}`)}
            </div>
            <div class="mod-actions">${action}</div>
        </div>`;
    }

    function modRowHtml(item) {
        const sizeKb = item.size ? `${(item.size / 1024).toFixed(0)} КБ` : '';
        const iconInfo = state.mods.icons[item.file];
        const iconSource = iconInfo && (iconInfo.icon_data || iconInfo.icon_url);
        const icon = modIconHtml(iconSource, item.name);
        return `<div class="mod-card ${item.disabled ? 'disabled' : ''}">
            ${icon}
            <div class="mod-info">
                <div class="mod-name">${escapeHtml(item.name)}${item.disabled ? '<span class="chip chip-warning">выключен</span>' : ''}</div>
                <div class="mod-desc">${escapeHtml(item.file)}${item.version ? ` · ${escapeHtml(item.version)}` : ''}${sizeKb ? ` · ${sizeKb}` : ''}</div>
            </div>
            <div class="mod-actions">
                <button class="btn btn-secondary btn-sm" data-toggle-mod="${escapeHtml(item.file)}">${item.disabled ? 'Включить' : 'Выключить'}</button>
                <button class="btn btn-danger btn-sm" data-delete-mod="${escapeHtml(item.file)}">Удалить</button>
            </div>
        </div>`;
    }

    const DOWNLOAD_STATE_LABELS = {
        done: 'Готово',
        error: 'Ошибка',
        cancelled: 'Отменено',
    };

    function downloadPercentOf(item) {
        if (item.state === 'done') return 100;
        return Math.round(Math.max(0, Math.min(1, Number(item.percent) || 0)) * 100);
    }

    function downloadRowHtml(item) {
        const active = item.state === 'active';
        const percent = downloadPercentOf(item);
        const stage = active
            ? (item.stage || 'Загрузка…')
            : (item.message || item.stage || '');
        return `<div class="download-row ${active ? 'is-active' : ''} state-${escapeHtml(item.state)}">
            <div class="download-name">${escapeHtml(item.label || 'Загрузка')}</div>
            <div class="download-meta">
                ${active
                    ? `<span class="download-percent">${percent}%</span><button class="btn btn-danger btn-sm" type="button" data-cancel-download="1">Отменить</button>`
                    : `<span class="download-state">${escapeHtml(DOWNLOAD_STATE_LABELS[item.state] || item.state)}</span>`}
            </div>
            <div class="download-stage">${escapeHtml(stage)}</div>
            <div class="download-bar"><span class="download-fill" style="width:${percent}%"></span></div>
        </div>`;
    }

    function renderDownloadsList(list, count, more) {
        if (more) more.style.display = 'none';
        const items = state.downloads || [];
        const active = items.filter((item) => item.state === 'active');
        const finished = items.filter((item) => item.state !== 'active');
        count.textContent = active.length
            ? `Активных загрузок: ${active.length}`
            : (finished.length ? `Готово загрузок: ${finished.length}` : 'Загрузок нет');
        if (!items.length) {
            list.innerHTML = `<div class="empty-state"><div class="empty-icon">⇩</div><div class="empty-title">Активных загрузок нет</div><div class="empty-text">Установите мод, шейдер, текстур-пак или готовую сборку — задача появится здесь с живым прогрессом и кнопкой «Отменить».</div></div>`;
            return;
        }
        const parts = [];
        if (active.length) {
            parts.push('<div class="download-section-title">Скачивается сейчас</div>', active.map(downloadRowHtml).join(''));
        }
        if (finished.length) {
            parts.push('<div class="download-section-title">Завершённые</div>', finished.map(downloadRowHtml).join(''));
        }
        list.innerHTML = `<div class="download-list">${parts.join('')}</div>`;
    }

    function installedBuildRowHtml(build) {
        const isActive = build.id === state.activeBuildId;
        const loader = build.loader_name || loaderLabel(build.loader);
        return `<div class="mod-card${isActive ? ' active' : ''}">
            ${modIconHtml(build.cover_url || '', build.name)}
            <div class="mod-info">
                <div class="mod-name">${escapeHtml(build.name || '')}${isActive ? '<span class="chip chip-success">активна</span>' : ''}</div>
                <div class="mod-desc">Minecraft ${escapeHtml(build.mc_version || '')} · ${escapeHtml(loader)} · ${build.installed ? 'установлена' : 'будет установлена при запуске'}</div>
            </div>
            <div class="mod-actions">
                <button class="btn btn-secondary btn-sm" type="button" data-select-build="${escapeHtml(build.id || '')}">Выбрать</button>
                <button class="btn btn-danger btn-sm" type="button" data-delete-build="${escapeHtml(build.id || '')}" data-delete-build-name="${escapeHtml(build.name || '')}">Удалить</button>
            </div>
        </div>`;
    }

    function renderInstalledBuilds(list, count, more) {
        if (more) more.style.display = 'none';
        const builds = state.builds || [];
        count.textContent = `Установленные сборки: ${builds.length}`;
        list.innerHTML = builds.length
            ? builds.map(installedBuildRowHtml).join('')
            : `<div class="empty-state"><div class="empty-icon">◇</div><div class="empty-title">Сборок пока нет</div><div class="empty-text">Установите готовую сборку на вкладке «Поиск» или создайте свою на «Главной».</div></div>`;
    }

    async function removeBuild(buildId, buildName) {
        const build = (state.builds || []).find((item) => item.id === buildId) || {};
        const versionLabel = build.installed_id || build.mc_version || '';
        const choice = await chooseBuildDeletion(buildName, versionLabel);
        if (!choice) return;
        const result = await call('delete_build', buildId, choice === 'build_version');
        if (!result.ok) {
            toast(result.message || 'Не удалось удалить', 'error');
            return;
        }
        toast(result.removed_version ? 'Сборка и файлы версии удалены' : 'Сборка удалена', 'success');
        if (result.version_note) toast(result.version_note, 'info', 5200);
        applyProfileResult(result);
        refreshBuildsUi();
    }

    function renderMods() {
        const list = $('#mods-list');
        if (!list) return;
        syncModsContext();
        const more = $('#btn-mods-more');
        const count = $('#mods-count');
        const content = MODS_CONTENT[state.mods.contentType];
        if (state.mods.mode === 'downloads') {
            renderDownloadsList(list, count, more);
            return;
        }
        if (state.mods.contentType === 'modpack' && state.mods.mode === 'installed') {
            renderInstalledBuilds(list, count, more);
            return;
        }
        if (state.mods.mode === 'installed') {
            const targetName = state.profile ? (state.profile.label || state.profile.installed_id || state.profile.mc_version || 'Текущая сборка') : 'Сборка не выбрана';
            count.textContent = `${content.label}: ${state.mods.installed.length} · ${targetName}`;
            more.style.display = 'none';
            list.innerHTML = state.mods.installed.length
                ? state.mods.installed.map(modRowHtml).join('')
                : `<div class="empty-state"><div class="empty-icon">◇</div><div class="empty-title">${content.label}: пока пусто</div><div class="empty-text">${content.empty}</div></div>`;
            return;
        }
        if (state.mods.contentType === 'modpack') {
            const packs = state.mods.items || [];
            count.textContent = state.mods.error
                ? 'Ошибка поиска'
                : packs.length
                    ? `Сборки: найдено ${state.mods.total} · показано ${packs.length}`
                    : 'Сборок не найдено';
            more.style.display = packs.length < state.mods.total ? '' : 'none';
            list.innerHTML = packs.length
                ? `<div class="pack-grid">${packs.map(packCardHtml).join('')}</div>`
                : state.mods.error
                    ? `<div class="empty-state"><div class="empty-icon">⚠</div><div class="empty-title">Modrinth недоступен</div><div class="empty-text">${escapeHtml(state.mods.error)}</div></div>`
                    : `<div class="empty-state"><div class="empty-icon">◌</div><div class="empty-title">Сборок не найдено</div><div class="empty-text">Смените категорию, ядро или версию игры.</div></div>`;
            return;
        }
        count.textContent = state.mods.error
            ? 'Ошибка поиска'
            : state.mods.total
                ? `Найдено: ${state.mods.total} · показано ${state.mods.items.length}`
                : 'Ничего не найдено';
        more.style.display = state.mods.items.length < state.mods.total ? '' : 'none';
        list.innerHTML = state.mods.items.length
            ? state.mods.items.map(modCardHtml).join('')
            : state.mods.error
                ? `<div class="empty-state"><div class="empty-icon">⚠</div><div class="empty-title">Modrinth недоступен</div><div class="empty-text">${escapeHtml(state.mods.error)}</div></div>`
                : `<div class="empty-state"><div class="empty-icon">◌</div><div class="empty-title">Ничего не найдено</div><div class="empty-text">Измените запрос${state.mods.contentType === 'mod' ? ', загрузчик' : ''} или версию игры.</div></div>`;
    }

    async function installMod(projectId, button) {
        const original = button.textContent;
        const contextKey = modsContextKey();
        const buildId = state.activeBuildId;
        const contentType = state.mods.contentType;
        const loader = state.mods.loader;
        const gameVersion = state.mods.gv;
        button.disabled = true;
        button.textContent = 'Устанавливаю…';
        state.mods.installing = { key: `mod:${projectId}` };
        renderMods();
        try {
            const result = await call('install_mod', projectId, loader, gameVersion, contentType === 'mod', contentType, buildId);
            if (result.ok) {
                state.mods.installedRequestId += 1;
                markContentInstalled(projectId, result.files || []);
                if (contextKey === modsContextKey()) {
                    loadInstalledMods();
                    renderMods();
                } else {
                    refreshModsForBuild(true);
                }
                toast(result.message || 'Контент установлен', 'success');
            } else {
                button.disabled = false;
                button.textContent = original;
                toast(result.message || 'Не удалось установить контент', 'error', 6000);
            }
        } catch (error) {
            button.disabled = false;
            button.textContent = original;
            toast((error && error.message) || 'Не удалось установить контент', 'error', 6000);
        } finally {
            state.mods.installing = null;
            renderMods();
        }
    }

    function markContentInstalled(projectId, files) {
        const file = (files || [])[0] || '';
        state.mods.items = (state.mods.items || []).map((item) => (
            item.project_id === projectId
                ? Object.assign({}, item, { installed: true, installed_file: item.installed_file || file })
                : item
        ));
        renderMods();
    }

    function markContentUninstalled(projectId, file) {
        state.mods.items = (state.mods.items || []).map((item) => {
            const same = (projectId && item.project_id === projectId) || (file && item.installed_file === file);
            return same ? Object.assign({}, item, { installed: false, installed_file: '' }) : item;
        });
        if (file) {
            delete state.mods.icons[file];
            state.mods.installed = (state.mods.installed || []).filter((item) => item.file !== file);
            state.mods.installedFiles = (state.mods.installedFiles || []).filter((name) => name !== String(file).toLowerCase());
        }
        renderMods();
        renderModsSummary();
    }

    async function onModsClick(event) {
        const selectRow = event.target.closest('[data-select-build]');
        if (selectRow) {
            await selectBuild(selectRow.dataset.selectBuild);
            return;
        }
        const deleteRow = event.target.closest('[data-delete-build]');
        if (deleteRow) {
            await removeBuild(deleteRow.dataset.deleteBuild, deleteRow.dataset.deleteBuildName || '');
            return;
        }
        const cancel = event.target.closest('[data-cancel-download]');
        if (cancel) {
            onCancelTask();
            return;
        }
        const pack = event.target.closest('[data-install-pack]');
        if (pack) {
            installModpack(pack.dataset.installPack, pack.dataset.packLoader || '', pack);
            return;
        }
        const install = event.target.closest('[data-install-mod]');
        if (install) {
            installMod(install.dataset.installMod, install);
            return;
        }
        const toggle = event.target.closest('[data-toggle-mod]');
        if (toggle) {
            const contextKey = modsContextKey();
            const buildId = state.activeBuildId;
            try {
                const result = await call('toggle_mod', toggle.dataset.toggleMod, state.mods.contentType, buildId);
                if (!result.ok) toast(result.message || 'Не удалось переключить файл', 'error');
                else if (result.build_id === buildId) {
                    state.mods.installedRequestId += 1;
                    if (contextKey === modsContextKey()) loadInstalledMods();
                }
            } catch (error) {
                toast((error && error.message) || 'Не удалось переключить файл', 'error');
            }
            return;
        }
        const removeHit = event.target.closest('[data-remove-mod]');
        if (removeHit) {
            const content = MODS_CONTENT[state.mods.contentType];
            const file = removeHit.dataset.removeMod || '';
            if (!file) return;
            const confirmed = await confirmDialog(
                `Удалить ${content.label.toLowerCase()}`,
                `Файл ${file} удалится из папки ${content.folder} текущей сборки.`,
            );
            if (!confirmed) return;
            const contextKey = modsContextKey();
            const buildId = state.activeBuildId;
            removeHit.disabled = true;
            try {
                const result = await call('delete_mod', file, state.mods.contentType, buildId);
                if (!result.ok) {
                    removeHit.disabled = false;
                    toast(result.message || 'Не удалось удалить файл', 'error');
                    return;
                }
                markContentUninstalled(removeHit.dataset.removeProject || '', file);
                toast(`${content.label}: ${file} удалён`, 'success');
                if (result.build_id === buildId && contextKey === modsContextKey()) loadInstalledMods();
            } catch (error) {
                removeHit.disabled = false;
                toast((error && error.message) || 'Ошибка удаления', 'error');
            }
            return;
        }
        const removePack = event.target.closest('[data-remove-pack]');
        if (removePack) {
            const buildId = removePack.dataset.removePack || '';
            if (!buildId) return;
            if (state.busy || state.gameRunning) {
                toast('Дождитесь завершения текущей задачи.', 'warning');
                return;
            }
            const title = removePack.dataset.removeTitle || 'сборку';
            const confirmed = await confirmDialog('Удалить сборку', `«${title}» удалится вместе с папкой сборки и файлами версии.`);
            if (!confirmed) return;
            removePack.disabled = true;
            try {
                const result = await call('delete_build', buildId, true);
                if (!result.ok) {
                    removePack.disabled = false;
                    toast(result.message || 'Не удалось удалить сборку', 'error');
                    return;
                }
                toast(result.removed_version ? 'Сборка и файлы версии удалены' : 'Сборка удалена', 'success');
                if (result.version_note) toast(result.version_note, 'info', 5200);
                state.mods.items = (state.mods.items || []).map((item) => (
                    item.build_id === buildId ? Object.assign({}, item, { installed: false, build_id: '', build_name: '' }) : item
                ));
                applyProfileResult(result);
                refreshBuildsUi();
                renderMods();
                refreshBuildContentSummary();
            } catch (error) {
                removePack.disabled = false;
                toast((error && error.message) || 'Не удалось удалить сборку', 'error');
            }
            return;
        }
        const remove = event.target.closest('[data-delete-mod]');
        if (remove) {
            const content = MODS_CONTENT[state.mods.contentType];
            const confirmed = await confirmDialog(`Удалить ${content.label.toLowerCase()}`, `Удалить ${remove.dataset.deleteMod}?`);
            if (!confirmed) return;
            const contextKey = modsContextKey();
            const buildId = state.activeBuildId;
            try {
                const result = await call('delete_mod', remove.dataset.deleteMod, state.mods.contentType, buildId);
                toast(result.ok ? `${content.label}: файл удалён` : (result.message || 'Ошибка'), result.ok ? 'success' : 'error');
                if (result.ok && result.build_id === buildId) {
                    state.mods.installedRequestId += 1;
                    if (contextKey === modsContextKey()) loadInstalledMods();
                }
            } catch (error) {
                toast((error && error.message) || 'Ошибка удаления', 'error');
            }
        }
    }

    // ------------------------------------------------------------------ chat

    const chatAvatarFor = (nickname) => state.friendHeads[nickname] || '';

    const chatTime = (iso) => {
        const date = new Date(iso);
        if (Number.isNaN(date.getTime())) return '';
        return date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
    };

    const chatFullStamp = (iso) => {
        const date = new Date(iso);
        if (Number.isNaN(date.getTime())) return '';
        const pad = (value) => String(value).padStart(2, '0');
        return `${pad(date.getDate())}.${pad(date.getMonth() + 1)}.${date.getFullYear()}, ${pad(date.getHours())}:${pad(date.getMinutes())}`;
    };

    const chatDayKey = (iso) => {
        const date = new Date(iso);
        if (Number.isNaN(date.getTime())) return '';
        const pad = (value) => String(value).padStart(2, '0');
        return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
    };

    const chatDayLabel = (iso) => {
        const date = new Date(iso);
        if (Number.isNaN(date.getTime())) return '';
        const localKey = (d) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
        const today = new Date();
        const yesterday = new Date();
        yesterday.setDate(yesterday.getDate() - 1);
        if (localKey(date) === localKey(today)) return 'Сегодня';
        if (localKey(date) === localKey(yesterday)) return 'Вчера';
        let label = date.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });
        if (date.getFullYear() !== today.getFullYear()) label += ` ${date.getFullYear()}`;
        return label;
    };

    async function onChatShow() {
        if (!state.chat.loaded) {
            await pollChat(true);
        }
        if (!state.chat.selected && state.chat.dialogs.length) {
            state.chat.selected = state.chat.dialogs[0].key;
        }
        renderChatDialogs();
        if (state.chat.selected) {
            await openChatConversation();
        } else {
            renderChatMessages();
        }
        startChatPolling();
    }

    function startChatPolling() {
        if (state.chat.pollTimer) return;
        const loop = async () => {
            if (state.ready) {
                const interval = state.page === 'chat' ? 5000 : 8000;
                try {
                    await pollChat(false);
                } catch (error) { /* ignore */ }
                state.chat.pollTimer = window.setTimeout(loop, interval);
            } else {
                state.chat.pollTimer = window.setTimeout(loop, 5000);
            }
        };
        state.chat.pollTimer = window.setTimeout(loop, 1500);
    }

    async function pollChat(full = false) {
        if (!state.ready || state.chat.busy) return;
        if (!state.friends.configured) {
            $('#chat-hint').textContent = 'Чат работает через Supabase — подключите его во вкладке «Друзья».';
            return;
        }
        state.chat.busy = true;
        try {
            const result = await call('poll_chat');
            if (!result.ok) {
                if (state.page === 'chat') {
                    $('#chat-hint').textContent = result.message || 'Чат недоступен.';
                    if (/schema|нет функций|SQL/i.test(result.message || '')) {
                        toast('Выполните supabase_chat.sql в Supabase SQL Editor (кнопка «Открыть SQL-схему чата»)', 'warning', 8000);
                    }
                }
                return;
            }
            $('#chat-hint').textContent = '';
            // The SQL button only matters while the chat RPCs are missing.
            const sqlButton = $('#btn-chat-sql');
            if (sqlButton) sqlButton.style.display = 'none';
            state.chat.dialogs = result.conversations || [];
            state.chat.unread = result.unread || {};
            state.chat.unreadTotal = result.unread_total || 0;
            const newMessages = result.new_messages || [];
            let openedChanged = false;
            for (const message of newMessages) {
                state.chat.lastMsg[message.conversation] = message;
                const list = state.chat.messages[message.conversation];
                if (list && !list.some((item) => item.id === message.id)) {
                    list.push(message);
                    if (message.conversation === state.chat.selected) openedChanged = true;
                }
            }
            const previous = state.chat.selected;
            if (!state.chat.dialogs.some((dialog) => dialog.key === state.chat.selected)) {
                state.chat.selected = state.chat.dialogs.length ? state.chat.dialogs[0].key : '';
            }
            const selectionChanged = previous !== state.chat.selected;
            updateChatBadge();
            // Новое сообщение от друга — уведомление, только когда пользователь
            // не сам в чате; свои сообщения и первая загрузка молчат.
            const incoming = newMessages.filter((message) => !message.mine);
            if (state.seenMessageIds !== null && incoming.length && state.page !== 'chat') {
                const names = [...new Set(incoming.map((message) => message.sender_nickname).filter(Boolean))];
                const who = names.length === 1 ? ` от ${names[0]}` : '';
                toast(`Новое сообщение${who}`, 'info', 5200);
            }
            state.seenMessageIds = true;
            if (state.page === 'chat') {
                renderChatDialogs();
                if (openedChanged || full || selectionChanged) renderChatMessages();
                if (selectionChanged && state.chat.selected) openChatConversation();
            }
        } finally {
            state.chat.busy = false;
        }
    }

    async function openChatConversation() {
        state.chat.loaded = true;
        renderChatDialogs();
        const key = state.chat.selected;
        const result = await call('get_chat_messages', key);
        if (result.ok) {
            state.chat.messages[key] = result.messages || [];
            state.chat.unread = result.unread || {};
            updateChatBadge();
            renderChatDialogs();
            renderChatMessages();
        } else {
            toast(result.message || 'Не удалось открыть диалог', 'error', 6000);
            if (/schema|нет функций|SQL/i.test(result.message || '')) {
                toast('Выполните supabase_chat.sql в Supabase SQL Editor', 'warning', 8000);
            }
        }
    }

    function updateChatBadge() {
        const badge = $('#chat-badge');
        if (!badge) return;
        const total = Object.values(state.chat.unread).reduce((sum, value) => sum + Number(value || 0), 0);
        if (total > 0) {
            badge.hidden = false;
            badge.textContent = total > 99 ? '99+' : String(total);
        } else {
            badge.hidden = true;
            badge.textContent = '';
        }
    }

    function renderChatDialogs() {
        const list = $('#chat-dialog-list');
        if (!list) return;
        const dialogs = state.chat.dialogs;
        if (!dialogs.length) {
            list.innerHTML = '<div class="chat-dialogs-empty">Пока нет личных диалогов.<br>Добавьте друга во вкладке «Друзья», и переписка появится здесь.</div>';
            const name = $('#chat-peer-name');
            const status = $('#chat-peer-status');
            if (name) name.textContent = 'Выберите друга';
            if (status) status.textContent = 'Личная переписка';
            const peerAvatar = $('#chat-peer-avatar');
            if (peerAvatar) {
                peerAvatar.textContent = '?';
                peerAvatar.style.backgroundImage = '';
                peerAvatar.classList.remove('has-image');
            }
            return;
        }
        list.innerHTML = dialogs.map((dialog) => {
            const unread = Number(state.chat.unread[dialog.key] || 0);
            const last = state.chat.lastMsg[dialog.key];
            const preview = last ? `${escapeHtml(last.sender_nickname)}: ${escapeHtml(last.body.slice(0, 42))}` : 'Сообщений пока нет';
            const avatar = chatAvatarFor(dialog.title)
                ? `<img class="cd-avatar" src="${chatAvatarFor(dialog.title)}" alt="">`
                : `<span class="cd-avatar cd-letter">${escapeHtml((dialog.title || '?').slice(0, 1).toUpperCase())}</span>`;
            return `<button class="chat-dialog ${dialog.key === state.chat.selected ? 'active' : ''}" data-conversation="${escapeHtml(dialog.key)}">
                ${avatar}
                <span class="cd-info"><span class="cd-name">${escapeHtml(dialog.title)}</span><span class="cd-preview">${preview}</span></span>
                ${unread ? `<span class="cd-unread">${unread}</span>` : ''}
            </button>`;
        }).join('');
        const peer = dialogs.find((dialog) => dialog.key === state.chat.selected);
        if (peer) {
            $('#chat-peer-name').textContent = peer.title;
            $('#chat-peer-status').textContent = 'Личная переписка';
            const peerAvatar = $('#chat-peer-avatar');
            if (chatAvatarFor(peer.title)) {
                peerAvatar.textContent = '';
                peerAvatar.style.backgroundImage = `url("${chatAvatarFor(peer.title)}")`;
                peerAvatar.classList.add('has-image');
            } else {
                peerAvatar.textContent = (peer.title || '?').slice(0, 1).toUpperCase();
                peerAvatar.style.backgroundImage = '';
                peerAvatar.classList.remove('has-image');
            }
        }
    }

    function renderChatMessages() {
        const wrap = $('#chat-messages');
        if (!wrap) return;
        if (!state.chat.selected) {
            wrap.innerHTML = '<div class="chat-empty">Выберите диалог слева — или добавьте друга во вкладке «Друзья».</div>';
            return;
        }
        const messages = state.chat.messages[state.chat.selected] || [];
        if (!messages.length) {
            wrap.innerHTML = '<div class="chat-empty">Сообщений пока нет — напишите первым!</div>';
            return;
        }
        let html = '';
        let prevDay = '';
        for (const message of messages) {
            const day = chatDayKey(message.created_at);
            if (day && day !== prevDay) {
                html += `<div class="chat-day-sep"><span>${escapeHtml(chatDayLabel(message.created_at))}</span></div>`;
                prevDay = day;
            }
            const mine = message.mine;
            const avatar = mine
                ? (state.account.avatar
                    ? `<img class="cm-avatar" src="${state.account.avatar}" alt="">`
                    : `<span class="cm-avatar cm-letter">${escapeHtml((state.account.nickname || '?').slice(0, 1).toUpperCase())}</span>`)
                : (chatAvatarFor(message.sender_nickname)
                    ? `<img class="cm-avatar" src="${chatAvatarFor(message.sender_nickname)}" alt="" loading="lazy">`
                    : `<span class="cm-avatar cm-letter">${escapeHtml((message.sender_nickname || '?').slice(0, 1).toUpperCase())}</span>`);
            html += `<div class="chat-msg ${mine ? 'mine' : 'other'}">
                ${avatar}
                <div class="cm-bubble">
                    <div class="cm-head"><span class="cm-nick">${escapeHtml(message.sender_nickname)}</span><span class="cm-time" title="${chatFullStamp(message.created_at)}">${chatTime(message.created_at)}</span></div>
                    <div class="cm-body">${escapeHtml(message.body)}</div>
                </div>
            </div>`;
        }
        wrap.innerHTML = html;
        wrap.scrollTop = wrap.scrollHeight;
    }

    async function sendChatMessage() {
        const input = $('#chat-input');
        const body = (input.value || '').trim();
        if (!body || state.chat.busy) return;
        if (!String(state.chat.selected || '').startsWith('dm:')) {
            toast('Выберите личный диалог с другом.', 'warning');
            return;
        }
        if (!state.friends.configured) {
            toast('Подключите Supabase во вкладке «Друзья».', 'warning');
            return;
        }
        // Light anti-spam: no more than one message per 2 seconds.
        const now = Date.now();
        if (now - (state.chat.lastSend || 0) < 2000) {
            toast('Слишком часто — не чаще одного сообщения в 2 секунды.', 'warning');
            return;
        }
        state.chat.busy = true;
        input.disabled = true;
        try {
            const result = await call('send_chat_message', state.chat.selected, body);
            if (!result.ok) {
                toast(result.message || 'Не удалось отправить сообщение', 'error', 6000);
                return;
            }
            state.chat.lastSend = Date.now();
            input.value = '';
            const message = result.message;
            const list = state.chat.messages[message.conversation] || (state.chat.messages[message.conversation] = []);
            if (!list.some((item) => item.id === message.id)) list.push(message);
            state.chat.lastMsg[message.conversation] = message;
            renderChatMessages();
            renderChatDialogs();
        } finally {
            state.chat.busy = false;
            input.disabled = false;
            input.focus();
        }
    }

    // -------------------------------------------------------------------- init

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
