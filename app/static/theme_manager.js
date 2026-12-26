// Smart Home UI/UX V2.1 — Dynamic Multi-Theme & Immersive Background Manager
// Persists user preference in localStorage, supports 4 curated themes, follow-system
// light/dark mode, client-compressed custom photo backgrounds with auto-contrast scrim,
// restrained device ambient lighting, and extensible time/room/scene auto-theme hooks.

(function initSmartHomeThemeSystem() {
  const win = typeof window !== "undefined" ? window : globalThis;
  if (typeof document === "undefined" || !document.documentElement) return;
  const STORAGE_KEY = "smartHomeThemeV21";
  const CUSTOM_BG_KEY = "smartHomeCustomBgV21";

  const THEMES = {
    sage: {
      id: "sage",
      name: "自然轻奢",
      desc: "鼠尾草绿 · 柔和网格光影",
      themeColor: "#edf4f0",
      dark: false,
    },
    glacier: {
      id: "glacier",
      name: "冰川科技",
      desc: "冰川雾霾蓝 · 通透空间质感",
      themeColor: "#ddebf7",
      dark: false,
    },
    "warm-home": {
      id: "warm-home",
      name: "温暖家居",
      desc: "现代极简客厅 · 暖光磨砂层次",
      themeColor: "#efe8de",
      dark: false,
    },
    midnight: {
      id: "midnight",
      name: "静谧夜色",
      desc: "墨绿极光 · 舒适夜间护眼",
      themeColor: "#0b1413",
      dark: true,
    },
  };

  const DEFAULT_PREFS = {
    theme: "sage",
    lightTheme: "sage",
    followSystem: false,
    customTone: "light",
    hasCustomBg: false,
  };

  const contextPolicies = [];
  const darkMedia = typeof win.matchMedia === "function"
    ? win.matchMedia("(prefers-color-scheme: dark)")
    : null;

  function loadPrefs() {
    try {
      const raw = win.localStorage?.getItem(STORAGE_KEY);
      if (!raw) return { ...DEFAULT_PREFS };
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object") return { ...DEFAULT_PREFS };
      const theme = THEMES[parsed.theme] ? parsed.theme : DEFAULT_PREFS.theme;
      const lightTheme = THEMES[parsed.lightTheme] && !THEMES[parsed.lightTheme].dark
        ? parsed.lightTheme
        : (THEMES[theme] && !THEMES[theme].dark ? theme : "sage");
      return {
        theme,
        lightTheme,
        followSystem: Boolean(parsed.followSystem),
        customTone: parsed.customTone === "dark" ? "dark" : "light",
        hasCustomBg: Boolean(parsed.hasCustomBg),
      };
    } catch {
      return { ...DEFAULT_PREFS };
    }
  }

  function savePrefs(next) {
    try {
      win.localStorage?.setItem(STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage quota errors in restricted browsing modes.
    }
  }

  function loadCustomBg() {
    try {
      return win.localStorage?.getItem(CUSTOM_BG_KEY) || "";
    } catch {
      return "";
    }
  }

  let prefs = loadPrefs();
  let customBgDataUrl = prefs.hasCustomBg ? loadCustomBg() : "";
  if (prefs.hasCustomBg && !customBgDataUrl) {
    prefs.hasCustomBg = false;
  }

  function resolveActiveThemeId() {
    if (prefs.followSystem && darkMedia) {
      return darkMedia.matches ? "midnight" : (prefs.lightTheme || "sage");
    }
    return THEMES[prefs.theme] ? prefs.theme : "sage";
  }

  function updateMetaThemeColor(hex) {
    const metas = document.querySelectorAll('meta[name="theme-color"]');
    if (metas.length) {
      metas.forEach((m) => {
        m.removeAttribute("media");
        m.setAttribute("content", hex);
      });
    } else if (document.head) {
      const meta = document.createElement("meta");
      meta.name = "theme-color";
      meta.content = hex;
      document.head.appendChild(meta);
    }
  }

  function applyTheme() {
    const activeId = resolveActiveThemeId();
    const meta = THEMES[activeId] || THEMES.sage;
    const root = document.documentElement;
    root.dataset.theme = activeId;
    root.dataset.colorScheme = meta.dark ? "dark" : "light";

    if (prefs.hasCustomBg && customBgDataUrl) {
      root.dataset.customBg = "true";
      root.dataset.customTone = meta.dark ? "dark" : (prefs.customTone || "light");
      root.style.setProperty("--bg-custom-photo", `url("${customBgDataUrl}")`);
    } else {
      delete root.dataset.customBg;
      delete root.dataset.customTone;
      root.style.removeProperty("--bg-custom-photo");
    }

    updateMetaThemeColor(meta.themeColor);
    syncSettingsUi();
  }

  function setTheme(themeId) {
    if (!THEMES[themeId]) return;
    prefs.theme = themeId;
    if (!THEMES[themeId].dark) {
      prefs.lightTheme = themeId;
    }
    if (prefs.followSystem && THEMES[themeId].dark) {
      prefs.followSystem = false;
    }
    savePrefs(prefs);
    applyTheme();
  }

  function setFollowSystem(enabled) {
    prefs.followSystem = Boolean(enabled);
    if (!prefs.followSystem) {
      prefs.theme = resolveActiveThemeId();
    }
    savePrefs(prefs);
    applyTheme();
  }

  function setAmbient(ambientKey) {
    if (!document.body) return;
    if (!ambientKey) {
      delete document.body.dataset.ambient;
    } else {
      document.body.dataset.ambient = String(ambientKey);
    }
  }

  function compressImageToDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("读取图片失败"));
      reader.onload = () => {
        const img = new Image();
        img.onerror = () => reject(new Error("不支持的图片格式"));
        img.onload = () => {
          const maxSide = 1080;
          let w = img.naturalWidth || img.width;
          let h = img.naturalHeight || img.height;
          if (w > maxSide || h > maxSide) {
            const scale = maxSide / Math.max(w, h);
            w = Math.max(1, Math.round(w * scale));
            h = Math.max(1, Math.round(h * scale));
          }
          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext("2d");
          if (!ctx) {
            reject(new Error("浏览器不支持图片处理"));
            return;
          }
          ctx.drawImage(img, 0, 0, w, h);

          // Estimate average luminance to pick optimal readability scrim tone
          let tone = "light";
          try {
            const sample = ctx.getImageData(0, 0, Math.min(w, 64), Math.min(h, 64)).data;
            let lumSum = 0;
            const px = sample.length / 4;
            for (let i = 0; i < sample.length; i += 4) {
              lumSum += 0.299 * sample[i] + 0.587 * sample[i + 1] + 0.114 * sample[i + 2];
            }
            if (px > 0 && lumSum / px < 110) tone = "dark";
          } catch {
            tone = "light";
          }

          let dataUrl = canvas.toDataURL("image/webp", 0.78);
          if (!dataUrl.startsWith("data:image/webp")) {
            dataUrl = canvas.toDataURL("image/jpeg", 0.78);
          }
          resolve({ dataUrl, tone });
        };
        img.src = String(reader.result || "");
      };
      reader.readAsDataURL(file);
    });
  }

  async function setCustomBackground(file) {
    const { dataUrl, tone } = await compressImageToDataUrl(file);
    try {
      win.localStorage?.setItem(CUSTOM_BG_KEY, dataUrl);
    } catch {
      throw new Error("图片过大，超出浏览器本地存储上限，请换一张较小图片");
    }
    customBgDataUrl = dataUrl;
    prefs.hasCustomBg = true;
    prefs.customTone = tone;
    savePrefs(prefs);
    applyTheme();
  }

  function clearCustomBackground() {
    try {
      win.localStorage?.removeItem(CUSTOM_BG_KEY);
    } catch {
      // ignore
    }
    customBgDataUrl = "";
    prefs.hasCustomBg = false;
    savePrefs(prefs);
    applyTheme();
  }

  function resetDefault() {
    clearCustomBackground();
    prefs = { ...DEFAULT_PREFS };
    savePrefs(prefs);
    applyTheme();
  }

  // Extensible policy hook for future time/room/scene auto-theme rules.
  // Never overrides user selection unless a policy explicitly returns a valid theme id.
  function registerContextPolicy(policyFn) {
    if (typeof policyFn === "function") contextPolicies.push(policyFn);
  }

  function evaluateContext(context) {
    for (const policy of contextPolicies) {
      try {
        const suggested = policy(context, { ...prefs, activeTheme: resolveActiveThemeId() });
        if (suggested && THEMES[suggested]) {
          return suggested;
        }
      } catch {
        // ignore faulty policy
      }
    }
    return null;
  }

  function syncSettingsUi() {
    const activeId = resolveActiveThemeId();
    const activeMeta = THEMES[activeId] || THEMES.sage;

    const authVal = document.querySelector("#authThemeValue");
    if (authVal) {
      authVal.textContent = prefs.hasCustomBg
        ? `${activeMeta.name} · 自定义背景`
        : (prefs.followSystem ? `${activeMeta.name} · 跟随系统` : activeMeta.name);
    }

    const dialog = document.querySelector("#themeDialog");
    if (!dialog) return;

    dialog.querySelectorAll("[data-pick-theme]").forEach((btn) => {
      const id = btn.getAttribute("data-pick-theme");
      const isSelected = id === activeId;
      btn.classList.toggle("is-active", isSelected);
      btn.setAttribute("aria-pressed", isSelected ? "true" : "false");
    });

    const followToggle = dialog.querySelector("#themeFollowSystem");
    if (followToggle) followToggle.checked = prefs.followSystem;

    const clearBtn = dialog.querySelector("#themeResetBgBtn");
    if (clearBtn) clearBtn.disabled = !prefs.hasCustomBg && activeId === "sage" && !prefs.followSystem;

    const statusEl = dialog.querySelector("#themeCustomStatus");
    if (statusEl) {
      statusEl.textContent = prefs.hasCustomBg
        ? "已启用自定义背景图片（已自动适配前景对比度遮罩）"
        : "支持从相册选择照片作为全局背景，自动压缩并本地持久化保存";
    }
  }

  function notifyToast(msg) {
    if (typeof showToast === "function") {
      showToast(msg);
      return;
    }
    const toast = document.querySelector("#toast");
    if (!toast) return;
    toast.textContent = msg;
    toast.classList.add("show");
    clearTimeout(toast.__t);
    toast.__t = setTimeout(() => toast.classList.remove("show"), 2400);
  }

  function openSettings() {
    const dialog = document.querySelector("#themeDialog");
    if (!dialog) return;
    syncSettingsUi();
    if (!dialog.open && typeof dialog.showModal === "function") {
      dialog.showModal();
    }
  }

  function closeSettings() {
    const dialog = document.querySelector("#themeDialog");
    if (dialog && dialog.open) dialog.close();
  }

  function bindUi() {
    document.querySelector("#themeButton")?.addEventListener("click", openSettings);
    document.querySelector("#openThemeFromAuth")?.addEventListener("click", () => {
      const authDlg = document.querySelector("#authDialog");
      if (authDlg && authDlg.open) authDlg.close();
      openSettings();
    });

    const dialog = document.querySelector("#themeDialog");
    if (!dialog) return;

    dialog.querySelector("#closeThemeDialog")?.addEventListener("click", closeSettings);
    dialog.addEventListener("click", (e) => {
      if (e.target === dialog) closeSettings();
    });

    dialog.querySelectorAll("[data-pick-theme]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.getAttribute("data-pick-theme");
        setTheme(id);
        notifyToast(`已切换为「${THEMES[id]?.name || id}」主题`);
      });
    });

    dialog.querySelector("#themeFollowSystem")?.addEventListener("change", (e) => {
      setFollowSystem(e.target.checked);
      notifyToast(e.target.checked ? "已开启跟随系统深浅色模式" : "已切换为手动主题模式");
    });

    const fileInput = dialog.querySelector("#themeCustomFileInput");
    dialog.querySelector("#themeUploadBgBtn")?.addEventListener("click", () => {
      fileInput?.click();
    });

    fileInput?.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      e.target.value = "";
      if (!file) return;
      try {
        await setCustomBackground(file);
        notifyToast("自定义背景已应用并保存");
      } catch (err) {
        notifyToast(err?.message || "设置自定义背景失败");
      }
    });

    dialog.querySelector("#themeResetBgBtn")?.addEventListener("click", () => {
      if (prefs.hasCustomBg) {
        clearCustomBackground();
        notifyToast("已恢复当前主题默认背景");
      } else {
        resetDefault();
        notifyToast("已恢复默认「自然轻奢」主题");
      }
    });

    syncSettingsUi();
  }

  if (darkMedia && typeof darkMedia.addEventListener === "function") {
    darkMedia.addEventListener("change", () => {
      if (prefs.followSystem) applyTheme();
    });
  }

  // Apply immediately on script load
  applyTheme();

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindUi);
  } else {
    bindUi();
  }

  win.smartHomeTheme = {
    THEMES,
    getState: () => ({ ...prefs, activeTheme: resolveActiveThemeId() }),
    setTheme,
    setFollowSystem,
    setCustomBackground,
    clearCustomBackground,
    resetDefault,
    setAmbient,
    openSettings,
    closeSettings,
    registerContextPolicy,
    evaluateContext,
  };
})();
