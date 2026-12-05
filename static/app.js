// 比赛录入：这里只做即时反馈，最终点数校验仍由后端负责。
const scoreInputs = document.querySelectorAll(".score-input");
const scoreTotal = document.querySelector("#score-total");
const scoreMeter = document.querySelector(".score-meter");
const matchForm = document.querySelector("[data-score-total]");

function refreshScoreTotal() {
  if (!scoreInputs.length || !scoreTotal || !matchForm) return;
  const target = Number(matchForm.dataset.scoreTotal);
  const total = Array.from(scoreInputs).reduce((sum, input) => sum + Number(input.value || 0), 0);
  scoreTotal.textContent = total.toLocaleString();
  scoreMeter.classList.toggle("invalid", total !== target);
}

scoreInputs.forEach((input) => input.addEventListener("input", refreshScoreTotal));
refreshScoreTotal();

// 留言板发布表单：选图后就地预览，方便发布前确认是哪张大牌。
const boardFileInput = document.querySelector("[data-image-preview]");

boardFileInput?.addEventListener("change", () => {
  const preview = document.getElementById(boardFileInput.dataset.imagePreview);
  const file = boardFileInput.files?.[0];
  if (!preview || !file || !file.type.startsWith("image/")) return;
  const url = URL.createObjectURL(file);
  const image = new Image();
  image.onload = () => URL.revokeObjectURL(url);
  image.alt = "";
  image.src = url;
  preview.replaceChildren(image);
});

// 提示消息淡出后仍保留在 DOM 中，避免读屏软件在读取过程中节点突然消失。
document.querySelectorAll(".flash").forEach((flash) => {
  setTimeout(() => {
    flash.style.opacity = "0";
    flash.style.transform = "translateY(-6px)";
  }, 4200);
});

// 移动端导航：全高抽屉需要同步视觉状态、aria-expanded、背景滚动锁与焦点顺序。
// 调研报告 · 移动端专项 1 / P1-10：「打开不锁滚动」「关闭时 9 个链接仍在 Tab 顺序里」。
const menuToggle = document.querySelector(".menu-toggle");
const mobileMenu = document.querySelector(".mobile-menu");
const menuClose = document.querySelector(".menu-close");
const pageShell = document.querySelector(".site-shell");
const shellBackground = document.querySelectorAll(".main, .sidebar");
const mqMobileNav = window.matchMedia("(max-width: 960px)");
let lastFocused = null;

function setMobileMenu(open, { restoreFocus = false } = {}) {
  if (!menuToggle || !mobileMenu) return;
  const shouldOpen = Boolean(open) && mqMobileNav.matches;
  menuToggle.classList.toggle("is-open", shouldOpen);
  mobileMenu.classList.toggle("is-open", shouldOpen);
  menuToggle.setAttribute("aria-expanded", String(shouldOpen));
  // 抽屉打开时锁住背景滚动，并把背景内容移出焦点顺序（inert）。
  document.body.classList.toggle("menu-open", shouldOpen);
  mobileMenu.inert = !shouldOpen;
  shellBackground.forEach((node) => {
    node.inert = shouldOpen;
  });
  if (shouldOpen) {
    lastFocused = document.activeElement;
    mobileMenu.querySelector("a, button")?.focus({ preventScroll: true });
  } else if (restoreFocus && lastFocused instanceof HTMLElement) {
    lastFocused.focus({ preventScroll: true });
    lastFocused = null;
  }
}

// 初始状态：抽屉不参与交互，也不占据 Tab 顺序（仅 CSS opacity:0 时仍可聚焦）。
if (mobileMenu) mobileMenu.inert = !mobileMenu.classList.contains("is-open");

menuToggle?.addEventListener("click", () => {
  setMobileMenu(!mobileMenu.classList.contains("is-open"));
});

menuClose?.addEventListener("click", () => setMobileMenu(false, { restoreFocus: true }));

mobileMenu?.querySelectorAll("a").forEach((link) => {
  link.addEventListener("click", () => setMobileMenu(false));
});

// 点击抽屉外的区域也能关闭。
pageShell?.addEventListener("click", (event) => {
  if (!document.body.classList.contains("menu-open")) return;
  if (mobileMenu?.contains(event.target)) return;
  setMobileMenu(false);
}, true);

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && document.body.classList.contains("menu-open")) {
    setMobileMenu(false, { restoreFocus: true });
  }
});

// 视口跨过移动断点时复位，避免桌面端残留 body 锁定。
mqMobileNav.addEventListener("change", (event) => {
  if (!event.matches) setMobileMenu(false);
});

// 顶部统计卡片在桌面完整展示；移动端首次进入时收起，减少纵向占用。
const mobileDetailsQuery = window.matchMedia("(max-width: 960px)");
const reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
const mobileCollapsibleDetails = Array.from(document.querySelectorAll("details[data-mobile-collapsible]"));
const mobileDetailsStates = new WeakMap();

function finishDetailsAnimation(details, state) {
  state.sizeAnimation = null;
  state.contentAnimation?.cancel();
  state.contentAnimation = null;
  details.open = state.expanded;
  details.style.removeProperty("height");
  details.style.removeProperty("overflow");
}

function setResponsiveDetails(details, open, animate = false) {
  const state = mobileDetailsStates.get(details);
  const summary = details.querySelector(":scope > summary");
  const content = details.querySelector(":scope > .player-metric-grid");
  if (!state || !summary || !content) return;

  state.sizeAnimation?.cancel();
  state.contentAnimation?.cancel();
  state.sizeAnimation = null;
  state.contentAnimation = null;
  state.expanded = open;

  if (!animate || reducedMotionQuery.matches) {
    details.open = open;
    details.style.removeProperty("height");
    details.style.removeProperty("overflow");
    return;
  }

  const startHeight = details.getBoundingClientRect().height;
  if (open) details.open = true;
  const borderHeight = details.offsetHeight - details.clientHeight;
  const endHeight = open ? details.scrollHeight : summary.offsetHeight + borderHeight;

  details.style.height = `${startHeight}px`;
  details.style.overflow = "hidden";
  state.sizeAnimation = details.animate(
    { height: [`${startHeight}px`, `${endHeight}px`] },
    { duration: open ? 340 : 240, easing: "cubic-bezier(0.32, 0.72, 0, 1)" },
  );
  state.contentAnimation = content.animate(
    open
      ? [
          { opacity: 0, transform: "translateY(-10px) scale(0.985)" },
          { opacity: 1, transform: "translateY(0) scale(1)" },
        ]
      : [
          { opacity: 1, transform: "translateY(0) scale(1)" },
          { opacity: 0, transform: "translateY(-8px) scale(0.99)" },
        ],
    { duration: open ? 300 : 180, easing: "cubic-bezier(0.32, 0.72, 0, 1)", fill: "both" },
  );
  state.sizeAnimation.onfinish = () => finishDetailsAnimation(details, state);
}

mobileCollapsibleDetails.forEach((details) => {
  const state = { expanded: details.open, sizeAnimation: null, contentAnimation: null };
  mobileDetailsStates.set(details, state);
  details.querySelector(":scope > summary")?.addEventListener("click", (event) => {
    if (!mobileDetailsQuery.matches) return;
    event.preventDefault();
    setResponsiveDetails(details, !state.expanded, true);
  });
});

function syncResponsiveDetails(event) {
  mobileCollapsibleDetails.forEach((details) => {
    setResponsiveDetails(details, !event.matches);
  });
}

syncResponsiveDetails(mobileDetailsQuery);
mobileDetailsQuery.addEventListener?.("change", syncResponsiveDetails);

// 所有破坏性操作通过 data-confirm 复用同一套二次确认逻辑（表单监听 submit，按钮/链接监听 click）。
document.querySelectorAll("[data-confirm]").forEach((el) => {
  const eventName = el.tagName === "FORM" ? "submit" : "click";
  el.addEventListener(eventName, (event) => {
    if (!window.confirm(el.dataset.confirm)) {
      event.preventDefault();
    }
  });
});

/*
 * 可搜索下拉框保留原生 select 作为提交数据的唯一来源，自定义输入框只代理交互。
 * 因此 choose/input 两条路径都必须同步 select.value；required 校验则转移到可见输入框，
 * 否则浏览器会尝试聚焦已隐藏的原生控件。
 */
document.querySelectorAll("select[data-filterable-select]").forEach((select) => {
  const originalOptions = Array.from(select.options).filter((option) => option.value);
  const placeholder = select.options[0]?.textContent.trim() || "";
  const searchPlaceholder = select.dataset.searchPlaceholder || placeholder;
  const listLabel = select.dataset.listLabel || "List";
  const emptyText = select.dataset.emptyText || "No results";
  const requiredText = select.dataset.requiredText || placeholder;
  const wasRequired = select.required;
  const listId = `${select.id}-search-list`;
  let activeIndex = -1;

  const wrapper = document.createElement("div");
  wrapper.className = "searchable-select";

  const controls = document.createElement("div");
  controls.className = "searchable-select-controls";

  const input = document.createElement("input");
  input.type = "search";
  input.className = "searchable-select-input";
  input.placeholder = searchPlaceholder;
  input.autocomplete = "off";
  input.spellcheck = false;
  input.enterKeyHint = "search";
  input.required = wasRequired;
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-expanded", "false");
  input.setAttribute("aria-controls", listId);

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "searchable-select-toggle";
  toggle.setAttribute("aria-controls", listId);
  toggle.setAttribute("aria-expanded", "false");
  toggle.setAttribute("aria-label", listLabel);

  const toggleLabel = document.createElement("span");
  toggleLabel.className = "searchable-select-toggle-label";
  toggleLabel.textContent = listLabel;

  const toggleIcon = document.createElement("span");
  toggleIcon.className = "searchable-select-toggle-icon";
  toggleIcon.setAttribute("aria-hidden", "true");
  toggle.append(toggleLabel, toggleIcon);

  const list = document.createElement("div");
  list.className = "searchable-select-list";
  list.id = listId;
  list.setAttribute("role", "listbox");
  list.hidden = true;

  select.parentNode.insertBefore(wrapper, select);
  controls.append(input, toggle);
  wrapper.append(controls, select, list);
  select.classList.add("searchable-select-native");
  select.required = false;

  // NFKC 让全角/半角字符以相同形式参与筛选，方便中英文混合的玩家名称。
  const normalize = (value) => value.normalize("NFKC").toLocaleLowerCase();
  const selectedOption = () => originalOptions.find((option) => option.value === select.value);

  function closeList() {
    list.hidden = true;
    wrapper.classList.remove("is-open");
    input.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    activeIndex = -1;
  }

  function setActive(index) {
    const items = Array.from(list.querySelectorAll("[role='option']"));
    if (!items.length) return;
    activeIndex = (index + items.length) % items.length;
    items.forEach((item, itemIndex) => item.classList.toggle("is-active", itemIndex === activeIndex));
    const active = items[activeIndex];
    input.setAttribute("aria-activedescendant", active.id);
    active.scrollIntoView({ block: "nearest" });
  }

  function choose(option) {
    select.value = option.value;
    input.value = option.textContent.trim();
    input.setCustomValidity("");
    select.dispatchEvent(new Event("change", { bubbles: true }));
    closeList();
  }

  function renderOptions(keyword = "") {
    const normalizedKeyword = normalize(keyword.trim());
    const matches = originalOptions.filter((option) => normalize(option.textContent).includes(normalizedKeyword));
    list.replaceChildren();
    activeIndex = -1;

    if (!matches.length) {
      const empty = document.createElement("div");
      empty.className = "searchable-select-empty";
      empty.textContent = emptyText;
      list.append(empty);
      return;
    }

    matches.forEach((option, index) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "searchable-select-option";
      item.id = `${listId}-option-${index}`;
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", String(option.value === select.value));
      item.textContent = option.textContent.trim();
      item.addEventListener("mousedown", (event) => event.preventDefault());
      item.addEventListener("click", () => choose(option));
      list.append(item);
    });
  }

  /*
   * 移动端吸底总分条和提交按钮常驻视口底部，列表默认向下展开会被整块遮住。
   * 展开前量一次可用空间，下方放不下且上方更宽裕时改为向上展开。
   */
  function viewportLimits() {
    let top = 0;
    const bar = document.querySelector(".mobile-topbar");
    if (bar) {
      const style = getComputedStyle(bar);
      if (style.position === "fixed" || style.position === "sticky") {
        const rect = bar.getBoundingClientRect();
        if (rect.bottom > 0) top = rect.bottom;
      }
    }
    let bottom = window.innerHeight - 12;
    document.querySelectorAll(".score-meter, .sticky-save").forEach((el) => {
      const rect = el.getBoundingClientRect();
      if (rect.top > 0 && rect.top < bottom) bottom = rect.top - 8;
    });
    return { top, bottom };
  }

  function positionList() {
    if (list.hidden) return;
    list.classList.remove("is-flipped");
    list.style.maxHeight = "";
    list.style.bottom = "";
    const controlsRect = controls.getBoundingClientRect();
    const { top: safeTop, bottom: safeBottom } = viewportLimits();
    const contentHeight = list.scrollHeight;
    const spaceBelow = safeBottom - controlsRect.bottom - 7;
    const spaceAbove = controlsRect.top - safeTop - 12;
    // 控件已经滚出视口时不判断方向，否则会把屏幕下方的卡片也翻上去。
    const visible = controlsRect.top < window.innerHeight && controlsRect.bottom > 0;
    const flipped = visible && contentHeight > spaceBelow && spaceAbove > spaceBelow;
    // 控件本身可能已落在吸底条区域内，向上展开时底边要再让出这一段。
    const overlap = flipped ? Math.max(0, controlsRect.top - 7 - safeBottom) : 0;
    list.classList.toggle("is-flipped", flipped);
    if (overlap > 0) list.style.bottom = `calc(100% + ${7 + overlap}px)`;
    const available = Math.max(120, flipped ? spaceAbove - overlap : spaceBelow);
    list.style.maxHeight = `${Math.min(250, available)}px`;
  }

  let positionFrame = 0;
  function schedulePositionList() {
    if (list.hidden || positionFrame) return;
    positionFrame = requestAnimationFrame(() => {
      positionFrame = 0;
      positionList();
    });
  }

  // 键盘弹出与页面滚动都会改变可用高度，列表开着时重算展开方向。
  window.addEventListener("scroll", schedulePositionList, { passive: true });
  window.addEventListener("resize", schedulePositionList);

  function openList(showAll = false) {
    renderOptions(showAll ? "" : input.value);
    list.hidden = false;
    wrapper.classList.add("is-open");
    positionList();
    input.setAttribute("aria-expanded", "true");
    toggle.setAttribute("aria-expanded", "true");
  }

  const initialSelection = selectedOption();
  input.value = initialSelection ? initialSelection.textContent.trim() : "";
  input.setCustomValidity(wasRequired && !initialSelection ? requiredText : "");

  input.addEventListener("input", () => {
    select.value = "";
    input.setCustomValidity(wasRequired ? requiredText : "");
    openList(false);
  });
  toggle.addEventListener("click", () => {
    if (list.hidden) {
      openList(true);
    } else {
      closeList();
    }
  });
  input.addEventListener("keydown", (event) => {
    const items = Array.from(list.querySelectorAll("[role='option']"));
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.hidden) openList(true);
      setActive(activeIndex + (event.key === "ArrowDown" ? 1 : -1));
    } else if (event.key === "Enter" && !list.hidden && activeIndex >= 0) {
      event.preventDefault();
      items[activeIndex]?.click();
    } else if (event.key === "Escape") {
      closeList();
    } else if (event.key === "Tab") {
      closeList();
    }
  });

  // 每个控件监听一次全局点击；页面上的控件数量较少，保持实现简单且相互独立。
  document.addEventListener("pointerdown", (event) => {
    if (!wrapper.contains(event.target)) closeList();
  });
});

// A 规则只控制相关字段的可见状态，字段值始终随表单提交并由后端解析。
const aRulesToggle = document.querySelector("[data-a-rules-toggle]");
const aRulesForm = aRulesToggle?.closest(".rule-form");

function refreshARulesState() {
  if (!aRulesToggle || !aRulesForm) return;
  aRulesForm.classList.toggle("is-a-rules-enabled", aRulesToggle.checked);
}

aRulesToggle?.addEventListener("change", refreshARulesState);
refreshARulesState();

// 记账表单：根据收入/支出切换可用分类，支出时禁用会员关联。
document.querySelectorAll("[data-finance-kind]").forEach((kindSelect) => {
  const form = kindSelect.closest("form");
  const categorySelect = form?.querySelector("[data-finance-category]");
  const memberSelect = form?.querySelector("[data-finance-member]");

  function refreshFinanceFields() {
    const isIncome = kindSelect.value === "income";
    if (categorySelect) {
      let firstVisible = "";
      Array.from(categorySelect.options).forEach((option) => {
        const set = option.dataset.catset;
        const visible = set === "both" || set === kindSelect.value;
        option.hidden = !visible;
        if (visible && !firstVisible) firstVisible = option.value;
      });
      if (!Array.from(categorySelect.options).some((option) => !option.hidden && option.selected)) {
        categorySelect.value = firstVisible;
      }
    }
    if (memberSelect) memberSelect.disabled = !isIncome;
  }

  kindSelect.addEventListener("change", refreshFinanceFields);
  refreshFinanceFields();
});

// 公告展开/收起：切换 line-clamp 并更新按钮文案。
document.querySelectorAll("[data-expand-target]").forEach((button) => {
  const target = document.getElementById(button.dataset.expandTarget);
  if (!target) return;
  const expandLabel = button.dataset.labelExpand;
  const collapseLabel = button.dataset.labelCollapse;
  button.addEventListener("click", () => {
    const expanded = target.classList.toggle("is-expanded");
    button.textContent = expanded ? collapseLabel : expandLabel;
  });
});

/*
 * Plan B：数据叙事动效。
 * 两件事：把模板里的 data-vt 转成跨页面共享元素名；把标记过的数字滚到目标值。
 * 服务端渲染的文本始终是最终值，脚本未执行或被降级时页面照常显示。
 */
(() => {
  // 共享元素命名集中在脚本里控制，模板只声明“哪个节点参与转场”。
  document.querySelectorAll("[data-vt]").forEach((el) => {
    el.style.viewTransitionName = el.dataset.vt;
  });

  const countUpTargets = Array.from(document.querySelectorAll("[data-countup]"));
  if (!countUpTargets.length) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  // 前缀/数值/后缀三段式：A$1,234.56、12.3%、-320 都能就地还原。
  const numberPattern = /^(\D*?)(-?[\d,]+(?:\.\d+)?)(\D*)$/;

  function formatNumber(value, decimals, grouped) {
    let text = value.toFixed(decimals);
    if (grouped) {
      const [whole, fraction] = text.split(".");
      text = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (fraction ? `.${fraction}` : "");
    }
    return text;
  }

  function roll(el) {
    const original = el.textContent.trim();
    const parts = original.match(numberPattern);
    if (!parts) return;

    const [, prefix, raw, suffix] = parts;
    const target = Number(raw.replace(/,/g, ""));
    if (!Number.isFinite(target) || target === 0) return;

    const decimals = (raw.split(".")[1] || "").length;
    const grouped = raw.includes(",");
    const negative = target < 0;
    const magnitude = Math.abs(target);
    const duration = 700;

    // 延后一点再起步，让整页转场的首帧截到的是服务端的最终值而不是中途数字。
    window.setTimeout(() => {
      const start = performance.now();

      function frame(now) {
        const progress = Math.min(1, (now - start) / duration);
        const eased = 1 - Math.pow(1 - progress, 3);
        const shown = formatNumber(magnitude * eased, decimals, grouped);
        el.textContent = `${prefix}${negative ? "-" : ""}${shown}${suffix}`;
        if (progress < 1) {
          requestAnimationFrame(frame);
        } else {
          el.textContent = original; // 收尾回到服务端原文，避免任何格式误差
        }
      }

      requestAnimationFrame(frame);
    }, 120);
  }

  if (!("IntersectionObserver" in window)) {
    countUpTargets.forEach(roll);
    return;
  }

  // 只在数字进入视口时滚动一次，长页面下半部分不会在加载时就白白播完。
  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        observer.unobserve(entry.target);
        roll(entry.target);
      });
    },
    { rootMargin: "0px 0px -12% 0px" }
  );

  countUpTargets.forEach((el) => observer.observe(el));
})();

// ---------------------------------------------------------------------------
// 评审修复（P1-4）：保住用户在页面里的位置
// 1) 点赞改为局部更新：不整页刷新、不跳回顶部，失败时回滚并提示。
// 2) 页内「返回…」链接优先走 history.back()，复用浏览器滚动恢复。
// ---------------------------------------------------------------------------

document.querySelectorAll("form[data-like-form]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    const button = form.querySelector(".board-like");
    const counter = form.querySelector(".board-like-count");
    if (!button || !counter) return;
    event.preventDefault();
    const previousLiked = button.classList.contains("is-liked");
    const previousCount = Number(counter.textContent || "0");
    // 先做乐观更新，失败再回滚。
    const optimisticLiked = !previousLiked;
    const optimisticCount = Math.max(previousCount + (optimisticLiked ? 1 : -1), 0);
    button.classList.toggle("is-liked", optimisticLiked);
    button.setAttribute("aria-pressed", String(optimisticLiked));
    counter.textContent = String(optimisticCount);
    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: { "X-Requested-With": "fetch" },
        credentials: "same-origin",
      });
      if (!response.ok) throw new Error("request failed");
      const data = await response.json();
      button.classList.toggle("is-liked", Boolean(data.liked));
      button.setAttribute("aria-pressed", String(Boolean(data.liked)));
      counter.textContent = String(data.count);
    } catch (error) {
      button.classList.toggle("is-liked", previousLiked);
      button.setAttribute("aria-pressed", String(previousLiked));
      counter.textContent = String(previousCount);
      button.animate(
        [{ transform: "translateX(0)" }, { transform: "translateX(-3px)" }, { transform: "translateX(3px)" }, { transform: "translateX(0)" }],
        { duration: 220, easing: "ease-in-out" },
      );
    }
  });
});

// 页内返回：有来源页时用 history.back()，能恢复原来的滚动位置；否则走 href。
// 带 data-back-exact 的链接（例如详情页的「返回最近对局」）要求来源地址与目标地址
// 完全一致（同源、同路径、同查询串）才回退，否则按 href 直达目标页，避免从首页、
// 玩家页或其它详情页进入后「返回」落回无关的上一页。
document.querySelectorAll("[data-back]").forEach((link) => {
  link.addEventListener("click", (event) => {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (window.history.length <= 1 || !document.referrer) return;
    if (link.hasAttribute("data-back-exact")) {
      let target;
      let referrer;
      try {
        target = new URL(link.href, window.location.href);
        referrer = new URL(document.referrer);
      } catch (error) {
        return;
      }
      if (
        referrer.origin !== target.origin ||
        referrer.pathname !== target.pathname ||
        referrer.search !== target.search
      ) {
        return;
      }
    }
    event.preventDefault();
    window.history.back();
  });
});


// 规则页：移动端「英文术语」开关（默认收起，展开后记住本次会话的选择）。
(() => {
  const toggle = document.querySelector("[data-terms-toggle]");
  if (!toggle) return;
  const STORAGE_KEY = "brml-rules-en-terms";
  const apply = (on) => {
    document.body.classList.toggle("show-en-terms", on);
    toggle.setAttribute("aria-pressed", String(on));
  };
  let stored = false;
  try {
    stored = sessionStorage.getItem(STORAGE_KEY) === "1";
  } catch (error) {
    stored = false;
  }
  apply(stored);
  toggle.addEventListener("click", () => {
    const next = !document.body.classList.contains("show-en-terms");
    apply(next);
    try {
      sessionStorage.setItem(STORAGE_KEY, next ? "1" : "0");
    } catch (error) {
      /* 隐私模式忽略 */
    }
  });
})();

// 规则页与赛季详情页：目录滚动高亮、平滑定位与「回到顶部」按钮。
(() => {
  const page = document.querySelector(".rules-page");
  if (!page) return;
  const toc = page.querySelector(".rules-toc");
  const tocTrack = page.querySelector(".rules-toc__items");
  const links = Array.from(page.querySelectorAll('.rules-toc a[href^="#rule-"]'));
  const sections = links
    .map((link) => document.getElementById(link.getAttribute("href").slice(1)))
    .filter(Boolean);
  const backtop = page.querySelector("[data-rules-backtop]");
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let activeId = null;
  let ticking = false;

  function isCompact() {
    return window.matchMedia("(max-width: 960px)").matches;
  }

  function setActive(id) {
    if (!id || id === activeId) return;
    activeId = id;
    links.forEach((link) => {
      const on = link.getAttribute("href") === `#${id}`;
      link.classList.toggle("is-active", on);
      if (on) {
        link.setAttribute("aria-current", "true");
      } else {
        link.removeAttribute("aria-current");
      }
    });
    if (isCompact() && tocTrack) {
      const current = tocTrack.querySelector("a.is-active");
      if (current) {
        const trackBox = tocTrack.getBoundingClientRect();
        const currentBox = current.getBoundingClientRect();
        const left = tocTrack.scrollLeft + (currentBox.left - trackBox.left)
          - (tocTrack.clientWidth - currentBox.width) / 2;
        tocTrack.scrollTo({ left: Math.max(0, left), behavior: reduce ? "auto" : "smooth" });
      }
    }
  }

  function updateActive() {
    if (!sections.length) return;
    const threshold = isCompact()
      ? Math.max(toc ? toc.getBoundingClientRect().bottom + 16 : 0, window.innerHeight * 0.33)
      : Math.min(window.innerHeight * 0.3, 280);
    let current = sections[0].id;
    for (let i = 0; i < sections.length; i += 1) {
      if (sections[i].getBoundingClientRect().top <= threshold) {
        current = sections[i].id;
      } else {
        break;
      }
    }
    setActive(current);
  }

  function onScroll() {
    if (ticking) return;
    ticking = true;
    window.requestAnimationFrame(() => {
      ticking = false;
      updateActive();
      if (backtop) {
        backtop.classList.toggle("is-visible", window.scrollY > 720);
      }
    });
  }

  links.forEach((link) => {
    link.addEventListener("click", (event) => {
      const target = document.getElementById(link.getAttribute("href").slice(1));
      if (!target) return;
      event.preventDefault();
      target.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
      if (window.history && window.history.replaceState) {
        window.history.replaceState(null, "", link.getAttribute("href"));
      }
      setActive(target.id);
    });
  });

  if (backtop) {
    backtop.addEventListener("click", () => {
      window.scrollTo({ top: 0, behavior: reduce ? "auto" : "smooth" });
      if (links[0]) links[0].focus({ preventScroll: true });
    });
  }

  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", onScroll);
  updateActive();
  onScroll();
})();

// 登录与注册页共用的前端字段校验：由各页传入表单 id 与字段规则/本地化提示。
window.BRMLAuthForm = function initAuthForm(formId, rules) {
  const form = document.getElementById(formId);
  if (!form) return;
  const emailPattern = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

  const fieldOf = (input) => input.closest(".auth-field");
  function errorNode(input) {
    const field = fieldOf(input);
    if (!field) return null;
    let node = field.querySelector(".r-field-error");
    if (node) return node;
    node = document.createElement("p");
    node.className = "r-field-error";
    node.id = `${input.id}-error`;
    const hint = field.querySelector(".auth-field-hint");
    field.insertBefore(node, hint || null);
    return node;
  }
  function showError(input, message) {
    input.classList.add("r-field-invalid");
    input.setAttribute("aria-invalid", "true");
    const node = errorNode(input);
    if (node) node.textContent = message;
  }
  function clearError(input) {
    input.classList.remove("r-field-invalid");
    input.removeAttribute("aria-invalid");
    const node = fieldOf(input)?.querySelector(".r-field-error");
    if (node) node.remove();
  }

  const fields = rules.map((rule) => ({ rule, input: form.elements[rule.name] })).filter((item) => item.input);

  form.addEventListener("submit", (event) => {
    let firstInvalid = null;
    fields.forEach(({ rule, input }) => {
      clearError(input);
      const val = rule.trim === false ? input.value : input.value.trim();
      let message = "";
      if (!val) {
        message = rule.required;
      } else if (rule.email && !emailPattern.test(val)) {
        message = rule.email;
      } else if (rule.minLength && val.length < rule.minLength) {
        message = rule.minLengthMessage;
      }
      if (message) {
        showError(input, message);
        firstInvalid = firstInvalid || input;
      }
    });
    if (firstInvalid) {
      event.preventDefault();
      firstInvalid.focus();
    }
  });

  fields.forEach(({ input }) => {
    input.addEventListener("input", () => clearError(input));
  });
};
