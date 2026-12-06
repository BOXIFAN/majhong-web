/* ==========================================================================
   BRML Season Almanac & Personal Recap — Interactive Motion, Charts & Poster
   Zero external dependencies · Pure SVG / Canvas / rAF · GPU-composited
   ========================================================================== */
(() => {
  const root = document.querySelector("[data-recap-page]");
  if (!root) return;

  const reducedMotion =
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const locale = root.dataset.locale === "en" ? "en" : "zh";
  const isEn = locale === "en";

  const L = (zh, en) => (isEn ? en : zh);

  // Mark JS active for progressive reveal (never leaves anything stuck hidden)
  document.documentElement.classList.add("recap-js");

  // Parse bootstrap JSON
  let bootstrap = {};
  const bootEl = document.getElementById("recap-bootstrap");
  if (bootEl && bootEl.textContent) {
    try {
      bootstrap = JSON.parse(bootEl.textContent);
    } catch (err) {
      bootstrap = {};
    }
  }

  let radarMedianBoot = bootstrap.radar_median || null;
  const rmEl = document.getElementById("recap-radar-median");
  if (!radarMedianBoot && rmEl && rmEl.textContent) {
    try {
      radarMedianBoot = JSON.parse(rmEl.textContent);
    } catch (err) {
      radarMedianBoot = null;
    }
  }

  const state = {
    season: bootstrap.season || null,
    race: bootstrap.almanac_race || null,
    personal: bootstrap.personal || null,
    radarMedian: radarMedianBoot,
    urls: bootstrap.urls || {},
    posterSkin: "press",
    raceAnimatedOnce: false,
    switching: false,
  };

  // Preset avatars mirror brml/avatars.py so AJAX switches & Canvas poster stay 100% consistent
  const AVATAR_PRESETS = {
    dragon: ["🀄", "#c0392b"],
    cat: ["🐱", "#e67e22"],
    fox: ["🦊", "#d35400"],
    panda: ["🐼", "#2c3e50"],
    tiger: ["🐯", "#e67e22"],
    rabbit: ["🐰", "#e91e63"],
    penguin: ["🐧", "#1f4e79"],
    frog: ["🐸", "#1e8449"],
    koala: ["🐨", "#6c5ce7"],
    paw: ["🐾", "#8e44ad"],
    flower: ["🌸", "#c2185b"],
    star: ["⭐", "#b7950b"],
  };

  // ------------------------------------------------------------------------
  // Utilities
  // ------------------------------------------------------------------------
  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtPt(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    const n = Number(val);
    return `${n > 0 ? "+" : ""}${n.toFixed(1)}`;
  }

  function fmtInt(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    return Math.round(Number(val)).toLocaleString("en-US");
  }

  function fmtPct(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    return `${Number(val).toFixed(1)}%`;
  }

  function streakVal(item) {
    if (item && typeof item === "object") {
      return Number(item.count ?? item.length ?? item.value ?? 0);
    }
    return Number(item ?? 0);
  }

  function playerUrl(userId) {
    if (state.urls.player_url_template) {
      return state.urls.player_url_template
        .replace("__USER_ID__", String(userId))
        .replace("{user_id}", String(userId))
        .replace("0", String(userId));
    }
    return `/players/${encodeURIComponent(userId)}`;
  }

  function matchUrl(matchId) {
    if (state.urls.match_url_template) {
      return state.urls.match_url_template
        .replace("__MATCH_ID__", String(matchId))
        .replace("{match_id}", String(matchId))
        .replace("0", String(matchId));
    }
    return `/matches/${encodeURIComponent(matchId)}`;
  }

  function apiPlayerUrl(userId) {
    const tpl = state.urls.player_api_template || state.urls.api_player_template;
    if (tpl) {
      return tpl
        .replace("__USER_ID__", String(userId))
        .replace("{user_id}", String(userId))
        .replace(/\/0(\?|$)/, `/${userId}$1`);
    }
    const sid = state.season?.id;
    return `/api/seasons/${encodeURIComponent(sid)}/recap/player/${encodeURIComponent(userId)}`;
  }

  function getAvatarMeta(item) {
    if (!item) return { kind: "initial", letter: "?" };
    if (item.avatar === "upload" && item.avatar_upload) {
      return { kind: "upload", src: `/avatars/${encodeURIComponent(item.avatar_upload)}` };
    }
    if (item.avatar && AVATAR_PRESETS[item.avatar]) {
      const [emoji, bg] = AVATAR_PRESETS[item.avatar];
      return { kind: "preset", emoji, bg };
    }
    return { kind: "initial", letter: String(item.display_name || "?").slice(0, 1) };
  }

  function renderAvatarHtml(item, cls = "recap-avatar is-sm", href = null) {
    const meta = getAvatarMeta(item);
    const tag = href ? "a" : "span";
    const hrefAttr = href ? ` href="${esc(href)}"` : "";
    const styleAttr = meta.kind === "preset" ? ` style="background:${esc(meta.bg)}"` : "";
    let inner = esc(meta.letter || "?");
    if (meta.kind === "upload") {
      inner = `<img src="${esc(meta.src)}" alt="" loading="lazy">`;
    } else if (meta.kind === "preset") {
      inner = esc(meta.emoji);
    }
    return `<${tag} class="${esc(cls)}"${hrefAttr}${styleAttr}>${inner}</${tag}>`;
  }

  function seatGlyphHtml(seat) {
    if (seat === "east") return `<img src="/static/mj-east.svg" alt="" class="recap-seat-svg">`;
    if (seat === "south") return `<img src="/static/mj-south.svg" alt="" class="recap-seat-svg">`;
    if (seat === "west" || seat === "north") {
      const ch = seat === "west" ? "西" : "北";
      return `<svg class="recap-seat-svg is-glyph" viewBox="0 0 36 44" aria-hidden="true"><text x="18" y="30" text-anchor="middle" font-family="'Songti SC','Noto Serif SC',serif" font-size="24" font-weight="800" fill="currentColor">${ch}</text></svg>`;
    }
    return `<span class="recap-seat-char">?</span>`;
  }

  function getSeriesColors() {
    const cs = getComputedStyle(root);
    return [
      cs.getPropertyValue("--rc-s0").trim() || "#0f766e",
      cs.getPropertyValue("--rc-s1").trim() || "#c27803",
      cs.getPropertyValue("--rc-s2").trim() || "#2563eb",
      cs.getPropertyValue("--rc-s3").trim() || "#7c3aed",
      cs.getPropertyValue("--rc-s4").trim() || "#c23a16",
    ];
  }

  // ------------------------------------------------------------------------
  // 1. Safe Scroll Reveal & Seal Stamp
  // ------------------------------------------------------------------------
  function revealElement(el) {
    el.classList.add("is-revealed");
  }

  function initScrollReveals(scope = root) {
    const targets = Array.from(scope.querySelectorAll("[data-reveal], [data-reveal-item]"));
    if (!targets.length) return;

    if (reducedMotion || !("IntersectionObserver" in window)) {
      targets.forEach(revealElement);
      return;
    }

    const vh = window.innerHeight || 900;
    const pending = [];
    targets.forEach((el) => {
      const rect = el.getBoundingClientRect();
      if (rect.top < vh * 0.96) {
        revealElement(el);
      } else {
        pending.push(el);
      }
    });

    if (pending.length) {
      const io = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            revealElement(entry.target);
            io.unobserve(entry.target);
          });
        },
        { rootMargin: "0px 0px -6% 0px", threshold: 0.04 },
      );
      pending.forEach((el) => io.observe(el));

      // Failsafe: never allow anything to remain hidden
      window.setTimeout(() => {
        pending.forEach(revealElement);
      }, 2200);
    }
  }

  const sealEl = root.querySelector("[data-recap-seal]");
  if (sealEl && !reducedMotion) {
    requestAnimationFrame(() => sealEl.classList.add("is-stamped"));
  }

  // ------------------------------------------------------------------------
  // 2. Smooth rAF Count-Up
  // ------------------------------------------------------------------------
  const numPattern = /^(\D*?)([+-]?[\d,]+(?:\.\d+)?)(\D*)$/;

  function animateCountUp(el) {
    if (reducedMotion || el.dataset.counted === "1") return;
    const original = el.textContent.trim();
    const parts = original.match(numPattern);
    if (!parts) return;
    const [, prefix, raw, suffix] = parts;
    const hasPlus = raw.startsWith("+");
    const target = Number(raw.replace(/,/g, ""));
    if (!Number.isFinite(target) || target === 0) return;

    el.dataset.counted = "1";
    const decimals = (raw.split(".")[1] || "").length;
    const grouped = raw.includes(",");
    const negative = target < 0;
    const mag = Math.abs(target);
    const duration = 760;
    const start = performance.now();

    function format(val) {
      let s = val.toFixed(decimals);
      if (grouped) {
        const [w, f] = s.split(".");
        s = w.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (f ? `.${f}` : "");
      }
      return s;
    }

    function step(now) {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const sign = negative ? "-" : hasPlus && eased > 0 ? "+" : "";
      el.textContent = `${prefix}${sign}${format(mag * eased)}${suffix}`;
      if (t < 1) {
        requestAnimationFrame(step);
      } else {
        el.textContent = original;
      }
    }
    requestAnimationFrame(step);
  }

  function initCountUps(scope = root) {
    const els = Array.from(scope.querySelectorAll("[data-recap-countup]"));
    if (!els.length || reducedMotion) return;
    if (!("IntersectionObserver" in window)) {
      els.forEach(animateCountUp);
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          io.unobserve(entry.target);
          animateCountUp(entry.target);
        });
      },
      { rootMargin: "0px 0px -8% 0px" },
    );
    els.forEach((el) => io.observe(el));
  }

  // ------------------------------------------------------------------------
  // 3. Trophy Confetti Canvas & Yakitori Wobble
  // ------------------------------------------------------------------------
  function fireGoldConfetti(card) {
    if (reducedMotion || !card) return;
    const canvas = card.querySelector("[data-confetti-canvas]");
    if (!canvas) return;
    const rect = card.getBoundingClientRect();
    if (!rect.width || !rect.height) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(dpr, dpr);

    const isPress = document.documentElement.dataset.theme === "press";
    const palette = isPress
      ? ["#c23a16", "#16130f", "#b6862c", "#d8a848", "#8f2a10"]
      : ["#d4af37", "#f2cf66", "#0f766e", "#b8860b", "#c23a16"];

    const pieces = Array.from({ length: 34 }, () => {
      const angle = -Math.PI / 2 + (Math.random() - 0.5) * 1.5;
      const speed = 2.6 + Math.random() * 4.4;
      return {
        x: rect.width * (0.35 + Math.random() * 0.45),
        y: rect.height * 0.35,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - 1.2,
        w: 5 + Math.random() * 5,
        h: 3 + Math.random() * 3.5,
        color: palette[Math.floor(Math.random() * palette.length)],
        rot: Math.random() * Math.PI * 2,
        vrot: (Math.random() - 0.5) * 0.22,
        phase: Math.random() * Math.PI * 2,
        life: 1,
      };
    });

    card.classList.remove("is-celebrating");
    void card.offsetWidth;
    card.classList.add("is-celebrating");

    function frame() {
      ctx.clearRect(0, 0, rect.width, rect.height);
      let alive = 0;
      for (const p of pieces) {
        p.vy += 0.14;
        p.vx *= 0.985;
        p.x += p.vx;
        p.y += p.vy;
        p.rot += p.vrot;
        p.phase += 0.18;
        p.life -= 0.012;
        if (p.life <= 0 || p.y > rect.height + 16) continue;
        alive += 1;
        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate(p.rot);
        ctx.scale(Math.cos(p.phase), 1);
        ctx.globalAlpha = Math.max(0, Math.min(1, p.life * 1.4));
        ctx.fillStyle = p.color;
        ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
        ctx.restore();
      }
      if (alive > 0) {
        requestAnimationFrame(frame);
      } else {
        ctx.clearRect(0, 0, rect.width, rect.height);
      }
    }
    requestAnimationFrame(frame);
  }

  function initTrophyEffects() {
    const champCard = root.querySelector("[data-confetti-card]");
    const yakiCard = root.querySelector("[data-yakitori-card]");
    if (!reducedMotion && "IntersectionObserver" in window) {
      if (champCard) {
        const io = new IntersectionObserver(
          (entries) => {
            if (entries[0]?.isIntersecting) {
              io.disconnect();
              fireGoldConfetti(champCard);
            }
          },
          { threshold: 0.35 },
        );
        io.observe(champCard);
        champCard.addEventListener("click", (e) => {
          if (e.target.closest("a")) return;
          fireGoldConfetti(champCard);
        });
      }
      if (yakiCard) {
        const io2 = new IntersectionObserver(
          (entries) => {
            if (entries[0]?.isIntersecting) {
              io2.disconnect();
              yakiCard.classList.add("is-wobbling");
            }
          },
          { threshold: 0.35 },
        );
        io2.observe(yakiCard);
      }
    }
  }

  // ------------------------------------------------------------------------
  // 4. Act 2 — Interactive Animated Season Race Chart
  // ------------------------------------------------------------------------
  function renderRaceChart(animate = false) {
    const svg = root.querySelector("[data-race-svg]");
    const stage = root.querySelector("[data-race-stage]");
    const tooltip = root.querySelector("[data-race-tooltip]");
    const race = state.race;
    if (!svg || !stage || !race || !Array.isArray(race.series) || !race.series.length) return;

    const W = 920;
    const H = 380;
    const pad = { top: 24, right: 164, bottom: 38, left: 56 };
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;

    const totalGames = Math.max(1, Number(race.total_games || 1));
    let minY = Number(race.min_y ?? -50);
    let maxY = Number(race.max_y ?? 50);
    if (minY === maxY) {
      minY -= 30;
      maxY += 30;
    }
    const yPad = (maxY - minY) * 0.1;
    minY = Math.min(minY - yPad, 0);
    maxY = Math.max(maxY + yPad, 0);

    const xOf = (seq) => pad.left + (seq / totalGames) * plotW;
    const yOf = (val) => pad.top + ((maxY - val) / (maxY - minY)) * plotH;

    const colors = getSeriesColors();
    const colorFor = (s, idx) => {
      if (s.color_slot === "selected") return colors[4];
      const slot = Number(s.color_slot);
      if (Number.isFinite(slot) && colors[slot]) return colors[slot];
      return colors[idx % colors.length];
    };

    const NS = "http://www.w3.org/2000/svg";
    const el = (tag, attrs = {}, text = null) => {
      const node = document.createElementNS(NS, tag);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
      if (text !== null) node.textContent = text;
      return node;
    };

    svg.replaceChildren();

    // Gridlines (5 horizontal levels)
    const ticks = 4;
    for (let i = 0; i <= ticks; i += 1) {
      const val = minY + ((maxY - minY) * i) / ticks;
      const y = yOf(val);
      svg.appendChild(el("line", { class: "recap-svg-grid", x1: pad.left, y1: y, x2: W - pad.right, y2: y }));
      svg.appendChild(
        el(
          "text",
          { class: "recap-svg-axis-text", x: pad.left - 8, y: y + 4, "text-anchor": "end" },
          `${val > 0 ? "+" : ""}${Math.round(val)}`,
        ),
      );
    }

    // Zero baseline
    const zeroY = yOf(0);
    svg.appendChild(el("line", { class: "recap-svg-zero", x1: pad.left, y1: zeroY, x2: W - pad.right, y2: zeroY }));

    // X-axis milestones
    const xTicks = Math.min(6, totalGames);
    for (let i = 0; i <= xTicks; i += 1) {
      const seq = Math.round((totalGames * i) / xTicks);
      const x = xOf(seq);
      svg.appendChild(
        el("text", { class: "recap-svg-axis-text", x, y: H - 12, "text-anchor": "middle" }, seq === 0 ? "Start" : `G${seq}`),
      );
    }

    // Sort so selected series renders on top
    const ordered = [...race.series].sort((a, b) => Number(Boolean(a.is_selected)) - Number(Boolean(b.is_selected)));
    const paths = [];
    const endLabelNodes = [];

    ordered.forEach((s, idx) => {
      const col = colorFor(s, idx);
      const pts = Array.isArray(s.points) ? s.points : [];
      if (!pts.length) return;
      const d = pts.map((pt, i) => `${i === 0 ? "M" : "L"}${xOf(pt.seq).toFixed(1)},${yOf(pt.value).toFixed(1)}`).join(" ");

      // Soft halo for selected player
      if (s.is_selected) {
        svg.appendChild(
          el("path", {
            d,
            fill: "none",
            stroke: col,
            "stroke-width": 8,
            "stroke-opacity": 0.18,
            "stroke-linecap": "round",
            "stroke-linejoin": "round",
          }),
        );
      }

      const path = el("path", {
        class: "recap-race-path",
        d,
        stroke: col,
        "stroke-width": s.is_selected ? 3.5 : s.rank === 1 ? 2.8 : 2.1,
        "stroke-opacity": s.is_selected || s.rank === 1 ? 1 : 0.78,
        "data-series-uid": s.user_id,
      });
      svg.appendChild(path);
      paths.push({ path, series: s, col });

      const last = pts[pts.length - 1];
      const lx = xOf(last.seq);
      const ly = yOf(last.value);
      svg.appendChild(el("circle", { cx: lx, cy: ly, r: s.is_selected ? 5 : 3.5, fill: col }));
      const shortName = s.display_name.length > 12 ? `${s.display_name.slice(0, 11)}…` : s.display_name;
      endLabelNodes.push({ y: ly, x: lx + 8, col, text: `${shortName} ${fmtPt(s.final_points)}`, bold: Boolean(s.is_selected) });
    });

    // De-collide end labels vertically
    endLabelNodes.sort((a, b) => a.y - b.y);
    for (let i = 1; i < endLabelNodes.length; i += 1) {
      if (endLabelNodes[i].y - endLabelNodes[i - 1].y < 15) {
        endLabelNodes[i].y = endLabelNodes[i - 1].y + 15;
      }
    }
    endLabelNodes.forEach((lbl) => {
      svg.appendChild(
        el(
          "text",
          {
            class: "recap-race-end-label",
            x: Math.min(lbl.x, W - pad.right + 8),
            y: Math.max(pad.top + 10, Math.min(H - pad.bottom, lbl.y + 4)),
            fill: lbl.col,
            "font-weight": lbl.bold ? "900" : "700",
          },
          lbl.text,
        ),
      );
    });

    // Interactive crosshair group
    const crossLine = el("line", { class: "recap-crosshair", x1: pad.left, y1: pad.top, x2: pad.left, y2: H - pad.bottom, visibility: "hidden" });
    const hoverDotsG = el("g", { visibility: "hidden" });
    svg.appendChild(crossLine);
    svg.appendChild(hoverDotsG);

    // Animate stroke draw left-to-right
    if (animate && !reducedMotion) {
      paths.forEach(({ path }, idx) => {
        const len = path.getTotalLength();
        path.style.transition = "none";
        path.style.strokeDasharray = `${len}`;
        path.style.strokeDashoffset = `${len}`;
        path.getBoundingClientRect();
        const delay = idx * 120;
        path.style.transition = `stroke-dashoffset 1250ms cubic-bezier(0.22, 1, 0.36, 1) ${delay}ms`;
        path.style.strokeDashoffset = "0";
      });
    }

    // Helper: lookup value at seq for a series (step/last point <= seq)
    function valueAtSeq(series, seq) {
      const pts = series.points || [];
      let found = pts[0] || { seq: 0, value: 0, date: "" };
      for (let i = 0; i < pts.length; i += 1) {
        if (pts[i].seq <= seq) found = pts[i];
        else break;
      }
      return found;
    }

    function updateScrub(clientX) {
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const relX = ((clientX - rect.left) / rect.width) * W;
      const clampedX = Math.max(pad.left, Math.min(W - pad.right, relX));
      const seq = Math.max(0, Math.min(totalGames, Math.round(((clampedX - pad.left) / plotW) * totalGames)));
      const snapX = xOf(seq);

      crossLine.setAttribute("x1", snapX.toFixed(1));
      crossLine.setAttribute("x2", snapX.toFixed(1));
      crossLine.setAttribute("visibility", "visible");

      hoverDotsG.replaceChildren();
      hoverDotsG.setAttribute("visibility", "visible");

      const rows = ordered.map((s, idx) => {
        const pt = valueAtSeq(s, seq);
        const col = colorFor(s, idx);
        hoverDotsG.appendChild(
          el("circle", { cx: snapX, cy: yOf(pt.value), r: s.is_selected ? 5.5 : 4, fill: col, stroke: "#fff", "stroke-width": 1.5 }),
        );
        return { name: s.display_name, value: pt.value, date: pt.date || "", col, isSelected: s.is_selected };
      });
      rows.sort((a, b) => b.value - a.value);

      const dateStr = rows.find((r) => r.date)?.date || "";
      if (tooltip) {
        tooltip.innerHTML =
          `<div class="recap-tt-head"><span>${seq === 0 ? L("开赛起点", "Start") : `${L("第", "Game #")}${seq}${L("局", "")}`}</span><span>${esc(dateStr)}</span></div>` +
          rows
            .map(
              (r) =>
                `<div class="recap-tt-row"><span class="recap-tt-name"><i class="recap-tt-dot" style="background:${esc(r.col)}"></i>${r.isSelected ? "<b>" : ""}${esc(r.name)}${r.isSelected ? "</b>" : ""}</span><strong>${esc(fmtPt(r.value))}</strong></div>`,
            )
            .join("");
        tooltip.classList.toggle("is-right", relX < W * 0.45);
        tooltip.hidden = false;
      }
    }

    function hideScrub() {
      crossLine.setAttribute("visibility", "hidden");
      hoverDotsG.setAttribute("visibility", "hidden");
      if (tooltip) tooltip.hidden = true;
    }

    // Bind pointer scrub cleanly (replace listeners via clone or single handler on stage)
    stage.onpointermove = (e) => updateScrub(e.clientX);
    stage.onpointerdown = (e) => updateScrub(e.clientX);
    stage.onpointerleave = () => hideScrub();

    // Update legend buttons
    const legend = root.querySelector("[data-race-legend]");
    if (legend) {
      legend.innerHTML = race.series
        .map(
          (s) =>
            `<button type="button" class="recap-race-chip is-slot-${esc(s.color_slot)}${s.is_selected ? " is-selected" : ""}" data-race-series-btn="${esc(s.user_id)}" role="listitem">` +
            `<i class="recap-race-swatch" aria-hidden="true"></i>` +
            `<span class="recap-race-chip-rank">#${esc(s.rank)}</span>` +
            `<strong>${esc(s.display_name)}</strong>` +
            `<span class="recap-race-chip-pt">${esc(fmtPt(s.final_points))}</span>` +
            `</button>`,
        )
        .join("");
    }
  }

  function initRaceSection() {
    const raceAct = root.querySelector("#season-race");
    if (!raceAct || !state.race) return;

    renderRaceChart(false);

    if (!reducedMotion && "IntersectionObserver" in window) {
      const io = new IntersectionObserver(
        (entries) => {
          if (entries[0]?.isIntersecting && !state.raceAnimatedOnce) {
            state.raceAnimatedOnce = true;
            io.disconnect();
            renderRaceChart(true);
          }
        },
        { threshold: 0.2 },
      );
      io.observe(raceAct);
    }

    const replayBtn = root.querySelector("[data-replay-race]");
    replayBtn?.addEventListener("click", () => {
      state.raceAnimatedOnce = true;
      renderRaceChart(true);
    });
  }

  // ------------------------------------------------------------------------
  // 5. Act 4c — Personal Cumulative Rollercoaster Curve
  // ------------------------------------------------------------------------
  function renderPersonalCurve(animate = true) {
    const svg = root.querySelector("[data-personal-curve-svg]");
    const stage = root.querySelector("[data-personal-curve-stage]");
    const tooltip = root.querySelector("[data-personal-curve-tooltip]");
    const curve = state.personal?.curve;
    if (!svg || !stage || !curve || !Array.isArray(curve.points) || !curve.points.length) return;

    const pts = curve.points;
    const W = 860;
    const H = 310;
    const pad = { top: 40, right: 44, bottom: 34, left: 54 };
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;

    let minY = Number(curve.min_y ?? -30);
    let maxY = Number(curve.max_y ?? 30);
    if (minY === maxY) {
      minY -= 25;
      maxY += 25;
    }
    const yPad = (maxY - minY) * 0.14;
    minY = Math.min(minY - yPad, 0);
    maxY = Math.max(maxY + yPad, 0);

    const maxGame = Math.max(1, pts.length);
    const xOfIdx = (idx) => (pts.length === 1 ? pad.left + plotW / 2 : pad.left + (idx / (pts.length - 1)) * plotW);
    const yOf = (val) => pad.top + ((maxY - val) / (maxY - minY)) * plotH;
    const zeroY = yOf(0);

    const cs = getComputedStyle(root);
    const posCol = cs.getPropertyValue("--rc-pos").trim() || "#0f766e";
    const negCol = cs.getPropertyValue("--rc-neg").trim() || "#b42318";
    const finalVal = pts[pts.length - 1].cumulative;
    const mainCol = finalVal >= 0 ? posCol : negCol;

    const NS = "http://www.w3.org/2000/svg";
    const el = (tag, attrs = {}, text = null) => {
      const node = document.createElementNS(NS, tag);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
      if (text !== null) node.textContent = text;
      return node;
    };

    svg.replaceChildren();

    // Gradient defs
    const defs = el("defs");
    const grad = el("linearGradient", { id: "recap-curve-grad", x1: "0", y1: "0", x2: "0", y2: "1" });
    grad.appendChild(el("stop", { offset: "0%", "stop-color": mainCol, "stop-opacity": "0.26" }));
    grad.appendChild(el("stop", { offset: "100%", "stop-color": mainCol, "stop-opacity": "0.02" }));
    defs.appendChild(grad);
    svg.appendChild(defs);

    // Horizontal grid & labels
    for (let i = 0; i <= 4; i += 1) {
      const val = minY + ((maxY - minY) * i) / 4;
      const y = yOf(val);
      svg.appendChild(el("line", { class: "recap-svg-grid", x1: pad.left, y1: y, x2: W - pad.right, y2: y }));
      svg.appendChild(
        el("text", { class: "recap-svg-axis-text", x: pad.left - 8, y: y + 4, "text-anchor": "end" }, `${val > 0 ? "+" : ""}${Math.round(val)}`),
      );
    }

    // Zero baseline
    svg.appendChild(el("line", { class: "recap-svg-zero", x1: pad.left, y1: zeroY, x2: W - pad.right, y2: zeroY }));

    // X-axis labels
    const step = Math.max(1, Math.ceil(maxGame / 6));
    pts.forEach((pt, idx) => {
      if (idx === 0 || idx === pts.length - 1 || idx % step === 0) {
        svg.appendChild(
          el("text", { class: "recap-svg-axis-text", x: xOfIdx(idx), y: H - 10, "text-anchor": "middle" }, `#${pt.game_no}`),
        );
      }
    });

    // Area + Line
    const coords = pts.map((pt, idx) => ({ x: xOfIdx(idx), y: yOf(pt.cumulative), pt }));
    const lineD = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
    const areaD =
      `${lineD} L${coords[coords.length - 1].x.toFixed(1)},${zeroY.toFixed(1)} L${coords[0].x.toFixed(1)},${zeroY.toFixed(1)} Z`;

    svg.appendChild(el("path", { d: areaD, fill: "url(#recap-curve-grad)" }));
    const linePath = el("path", {
      d: lineD,
      fill: "none",
      stroke: mainCol,
      "stroke-width": 3,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
    });
    svg.appendChild(linePath);

    // Subtle game dots (if <= 40 games)
    if (pts.length <= 45) {
      coords.forEach((c) => {
        svg.appendChild(
          el("circle", {
            cx: c.x,
            cy: c.y,
            r: 2.8,
            fill: c.pt.delta >= 0 ? posCol : negCol,
            opacity: 0.72,
          }),
        );
      });
    }

    // 3 Auto-Annotated Callout Pins (Peak, Trough, Final)
    const anchors = curve.anchors || {};
    const pinSpecs = [];
    if (anchors.peak) {
      const idx = pts.findIndex((p) => p.game_no === anchors.peak.game_no);
      if (idx >= 0) {
        pinSpecs.push({
          idx,
          kind: "is-peak",
          label: `${L("最高峰", "Peak")} ${fmtPt(anchors.peak.cumulative)} (#${anchors.peak.game_no})`,
          above: true,
        });
      }
    }
    if (anchors.trough && (!anchors.peak || anchors.trough.game_no !== anchors.peak.game_no)) {
      const idx = pts.findIndex((p) => p.game_no === anchors.trough.game_no);
      if (idx >= 0) {
        pinSpecs.push({
          idx,
          kind: "is-trough",
          label: `${L("最低谷", "Trough")} ${fmtPt(anchors.trough.cumulative)} (#${anchors.trough.game_no})`,
          above: false,
        });
      }
    }
    if (anchors.final) {
      const idx = pts.length - 1;
      const dup = pinSpecs.some((p) => p.idx === idx);
      if (!dup) {
        pinSpecs.push({
          idx,
          kind: "is-final",
          label: `${L("终局", "Final")} ${fmtPt(anchors.final.cumulative)}`,
          above: anchors.final.cumulative >= 0,
        });
      }
    }

    pinSpecs.forEach((spec) => {
      const c = coords[spec.idx];
      if (!c) return;
      const pinG = el("g");
      pinG.appendChild(el("circle", { cx: c.x, cy: c.y, r: 6, fill: spec.kind === "is-peak" ? posCol : spec.kind === "is-trough" ? negCol : "#16130f", stroke: "#fff", "stroke-width": 2 }));

      const pillW = Math.max(96, spec.label.length * 7.2 + 16);
      const pillH = 22;
      const clampedX = Math.max(pad.left + pillW / 2, Math.min(W - pad.right - pillW / 2, c.x));
      let pillY = spec.above ? c.y - 32 : c.y + 12;
      if (pillY < 4) pillY = c.y + 12;
      if (pillY + pillH > H - 28) pillY = c.y - 32;

      pinG.appendChild(
        el("rect", {
          class: `recap-curve-pin-bg ${spec.kind}`,
          x: clampedX - pillW / 2,
          y: pillY,
          width: pillW,
          height: pillH,
          rx: document.documentElement.dataset.theme === "press" ? 0 : 6,
        }),
      );
      pinG.appendChild(
        el(
          "text",
          { class: "recap-curve-pin-text", x: clampedX, y: pillY + 14.5, "text-anchor": "middle" },
          spec.label,
        ),
      );
      svg.appendChild(pinG);
    });

    // Interactive hover dot + crosshair
    const cross = el("line", { class: "recap-crosshair", x1: 0, y1: pad.top, x2: 0, y2: H - pad.bottom, visibility: "hidden" });
    const activeDot = el("circle", { cx: 0, cy: 0, r: 6.5, fill: mainCol, stroke: "#fff", "stroke-width": 2.2, visibility: "hidden" });
    svg.appendChild(cross);
    svg.appendChild(activeDot);

    if (animate && !reducedMotion) {
      const len = linePath.getTotalLength();
      linePath.style.transition = "none";
      linePath.style.strokeDasharray = `${len}`;
      linePath.style.strokeDashoffset = `${len}`;
      linePath.getBoundingClientRect();
      linePath.style.transition = "stroke-dashoffset 1100ms cubic-bezier(0.22, 1, 0.36, 1)";
      linePath.style.strokeDashoffset = "0";
    }

    function scrub(clientX) {
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const relX = ((clientX - rect.left) / rect.width) * W;
      let best = coords[0];
      let bestDist = Infinity;
      for (const c of coords) {
        const d = Math.abs(c.x - relX);
        if (d < bestDist) {
          bestDist = d;
          best = c;
        }
      }
      cross.setAttribute("x1", best.x.toFixed(1));
      cross.setAttribute("x2", best.x.toFixed(1));
      cross.setAttribute("visibility", "visible");
      activeDot.setAttribute("cx", best.x.toFixed(1));
      activeDot.setAttribute("cy", best.y.toFixed(1));
      activeDot.setAttribute("visibility", "visible");

      if (tooltip) {
        const p = best.pt;
        tooltip.innerHTML =
          `<div class="recap-tt-head"><span>${L("第", "Game #")}${p.game_no}${L("局", "")}</span><span>${esc((p.played_at || "").slice(0, 10))}</span></div>` +
          `<div class="recap-tt-row"><span>${L("顺位 / 终局点", "Place / Score")}</span><strong>${Math.round(p.placement)}${L("位", "")} · ${esc(fmtInt(p.final_score))}</strong></div>` +
          `<div class="recap-tt-row"><span>${L("单局增减", "Game Delta")}</span><strong class="${p.delta >= 0 ? "is-pos" : "is-neg"}">${esc(fmtPt(p.delta))} pt</strong></div>` +
          `<div class="recap-tt-row"><span>${L("累计总分", "Cumulative")}</span><strong>${esc(fmtPt(p.cumulative))} pt</strong></div>`;
        tooltip.classList.toggle("is-right", best.x < W * 0.45);
        tooltip.hidden = false;
      }
    }

    stage.onpointermove = (e) => scrub(e.clientX);
    stage.onpointerdown = (e) => scrub(e.clientX);
    stage.onpointerleave = () => {
      cross.setAttribute("visibility", "hidden");
      activeDot.setAttribute("visibility", "hidden");
      if (tooltip) tooltip.hidden = true;
    };
  }

  // ------------------------------------------------------------------------
  // 6. Act 4b — 3D Mahjong Flip Tiles & Act 4f — Radar Bloom
  // ------------------------------------------------------------------------
  function initFlipCards(scope = root) {
    const group = scope.querySelector("[data-flip-group]");
    if (!group) return;
    const cards = Array.from(group.querySelectorAll("[data-flip-card]"));
    const flipAllBtn = group.querySelector("[data-flip-all]");

    const setFlipped = (card, flipped) => {
      card.classList.toggle("is-flipped", flipped);
      card.setAttribute("aria-pressed", String(flipped));
    };

    cards.forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("a")) return;
        setFlipped(card, !card.classList.contains("is-flipped"));
      });
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          setFlipped(card, !card.classList.contains("is-flipped"));
        }
      });
    });

    flipAllBtn?.addEventListener("click", () => {
      const anyClosed = cards.some((c) => !c.classList.contains("is-flipped"));
      cards.forEach((c, idx) => {
        window.setTimeout(() => setFlipped(c, anyClosed), reducedMotion ? 0 : idx * 90);
      });
    });

    if (reducedMotion || !("IntersectionObserver" in window)) {
      cards.forEach((c) => setFlipped(c, true));
      return;
    }

    // Auto staggered flip per card once scrolled into view (works reliably on both desktop 3-col and mobile stacked layout)
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          const card = entry.target;
          io.unobserve(card);
          const idx = cards.indexOf(card);
          const delay = window.innerWidth <= 680 ? 120 : 160 + Math.max(0, idx) * 200;
          window.setTimeout(() => setFlipped(card, true), delay);
        });
      },
      { threshold: 0.18 },
    );
    cards.forEach((card) => io.observe(card));
  }

  function initRadarBloom(scope = root) {
    const card = scope.querySelector("[data-radar-bloom]");
    if (!card) return;
    if (reducedMotion || !("IntersectionObserver" in window)) {
      card.classList.add("is-bloomed");
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        if (!entries[0]?.isIntersecting) return;
        io.disconnect();
        card.classList.add("is-bloomed");
      },
      { threshold: 0.25 },
    );
    io.observe(card);
  }

  // ------------------------------------------------------------------------
  // 7. Dynamic AJAX Player Switching & Personal Section Renderer
  // ------------------------------------------------------------------------
  function renderPersonalHtml(personal) {
    const pp = personal.player || {};
    const ps = personal.summary || {};
    const pv = personal.volatility || {};
    const pd = personal.days || {};
    const pst = personal.streaks || {};
    const psf = personal.seat_fate || {};
    const pex = personal.extremes || {};
    const prel = personal.relationships || {};
    const prad = personal.radar || {};
    const pstm = personal.stamina || null;
    const median = state.radarMedian;

    const pUrl = pp.profile_url || playerUrl(pp.user_id);
    const hb = Number(pv.heartbeat_score ?? 0);

    // Seat fate HTML
    let seatHtml = `<div class="recap-tile-empty"><p>${esc(L("本季尚无记录起家方位的数据", "No seat-order data recorded this season"))}</p></div>`;
    if (psf && psf.has_data) {
      const lucky = psf.lucky_seat;
      const cursed = psf.cursed_seat;
      const lSeat = lucky && typeof lucky === "object" ? lucky.seat : lucky;
      const cSeat = cursed && typeof cursed === "object" ? cursed.seat : cursed;
      const luckyBox = lucky
        ? `<div class="recap-seat-box is-lucky"><span class="recap-seat-badge">${esc(L("天选起家", "Lucky Seat"))}</span><div class="recap-seat-tile">${seatGlyphHtml(lSeat)}</div><strong>${esc(typeof lucky === "object" ? lucky.label || lSeat : lSeat)}</strong>${typeof lucky === "object" && lucky.avg_points != null ? `<small>${esc(fmtPt(lucky.avg_points))} pt</small>` : ""}</div>`
        : "";
      const cursedBox = cursed
        ? `<div class="recap-seat-box is-cursed"><span class="recap-seat-badge">${esc(L("受难席位", "Cursed Seat"))}</span><div class="recap-seat-tile">${seatGlyphHtml(cSeat)}</div><strong>${esc(typeof cursed === "object" ? cursed.label || cSeat : cSeat)}</strong>${typeof cursed === "object" && cursed.avg_points != null ? `<small>${esc(fmtPt(cursed.avg_points))} pt</small>` : ""}</div>`
        : "";
      const rowsHtml = (psf.rows || [])
        .map(
          (r) =>
            `<div class="recap-seat-mini"><span>${esc(r.label || r.seat)}</span><b>${r.games ? esc(fmtPt(r.avg_points)) : "—"}</b><small>${esc(r.games)}${esc(L("局", "g"))}</small></div>`,
        )
        .join("");
      seatHtml = `<div class="recap-seat-duel">${luckyBox}${cursedBox}</div><div class="recap-seat-mini-grid">${rowsHtml}</div>`;
    }

    // Session Stamina HTML
    let staminaHtml = `<div class="recap-tile-empty"><p>${esc(L("暂无日内耐力数据", "No session stamina data yet"))}</p></div>`;
    if (pstm) {
      const hasFollow = Boolean(pstm.has_followup);
      const ringPct = hasFollow ? Number(pstm.stamina_score ?? 0) : Number(pstm.first_positive_rate ?? 0);
      const ringMain = hasFollow ? `${Math.round(ringPct)}` : `${Math.round(ringPct)}%`;
      const ringSub = hasFollow ? L("耐力值", "STAMINA") : L("首局正分", "G1 POS");
      const kvRight = hasFollow
        ? `<span>${esc(L("续战均PT", "Game 2+ avg"))} <b>${esc(fmtPt(pstm.later_avg_points))}</b></span>`
        : `<span>${esc(L("出勤日", "Play days"))} <b>${esc(pstm.total_days ?? 0)}</b></span>`;
      const foot = hasFollow
        ? `<p class="recap-tile-footnote">${esc(L("单日最多", "Max / day"))} ${esc(pstm.max_day_games)} ${esc(L("半庄", "hanchan"))} · ${esc(pstm.multi_game_days)} ${esc(L("个连战日", "multi-game days"))}</p>`
        : "";
      staminaHtml =
        `<div class="recap-hb-wrap"><svg class="recap-ring-svg" viewBox="0 0 100 100" aria-hidden="true"><circle class="recap-ring-track" cx="50" cy="50" r="40"></circle><circle class="recap-ring-fill is-sim" cx="50" cy="50" r="40" style="--ring-pct:${Math.min(ringPct, 100)}"></circle></svg><div class="recap-ring-center"><strong>${esc(ringMain)}</strong><small>${esc(ringSub)}</small></div></div>` +
        `<h4 class="recap-tile-title">${esc(pstm.archetype_title || "—")}</h4>` +
        `<p class="recap-tile-desc">${esc(pstm.archetype_tagline || "")}</p>` +
        `<div class="recap-tile-kv"><span>${esc(L("首局均PT", "Game 1 avg"))} <b>${esc(fmtPt(pstm.first_avg_points))}</b></span>${kvRight}</div>${foot}`;
    }

    // Curve anchors legend
    const anc = personal.curve?.anchors || {};
    const ancHtml =
      (anc.peak ? `<span class="recap-anchor-pill is-peak">${esc(L("最高峰", "Peak"))}: ${esc(fmtPt(anc.peak.cumulative))} (#${esc(anc.peak.game_no)})</span>` : "") +
      (anc.trough ? `<span class="recap-anchor-pill is-trough">${esc(L("最低谷", "Trough"))}: ${esc(fmtPt(anc.trough.cumulative))} (#${esc(anc.trough.game_no)})</span>` : "");

    // Days helper
    const dayCardHtml = (day, isBest) => {
      const kicker = isBest ? L("最爽的一天", "BEST MATCH DAY") : L("最痛的一天", "TOUGHEST MATCH DAY");
      if (!day) {
        return `<article class="panel recap-day-card ${isBest ? "is-best" : "is-worst"}"><div class="recap-day-head"><span class="recap-day-kicker">${esc(kicker)}</span><span class="recap-day-date">—</span></div><p class="recap-empty-inline">${esc(L("暂无单日数据", "No day record"))}</p></article>`;
      }
      const extra = isBest
        ? (day.firsts != null ? ` · ${day.firsts} ${L("次一位", "wins")}` : "") + (day.best_score != null ? ` · ${L("最高", "High")} ${fmtInt(day.best_score)}` : "")
        : (day.fourths != null ? ` · ${day.fourths} ${L("次四位", "4ths")}` : "") + (day.worst_score != null ? ` · ${L("最低", "Low")} ${fmtInt(day.worst_score)}` : "");
      const fmtPl = (v) => {
        const n = Number(v);
        if (!Number.isFinite(n)) return String(v);
        const s = Number.isInteger(n) ? String(n) : n.toFixed(1);
        return isEn ? s : `${s}位`;
      };
      const chips = Array.isArray(day.placements)
        ? `<div class="recap-place-chips">${day.placements.map((pl) => `<span class="recap-pl-chip is-p${Math.floor(Number(pl) || 0)}">${esc(fmtPl(pl))}</span>`).join("")}</div>`
        : "";
      return (
        `<article class="panel recap-day-card ${isBest ? "is-best" : "is-worst"}">` +
        `<div class="recap-day-head"><span class="recap-day-kicker">${esc(kicker)}</span><span class="recap-day-date">${esc(day.date || "—")}</span></div>` +
        `<div class="recap-day-score ${day.net_points >= 0 ? "is-pos" : "is-neg"}">${esc(fmtPt(day.net_points))} <small>pt</small></div>` +
        `<p class="recap-day-meta">${esc(day.games)} ${esc(L("半庄", "hanchan"))}${esc(extra)}</p>${chips}</article>`
      );
    };

    // Radar SVG HTML
    let radarHtml = `<p class="recap-empty-inline">${esc(L("对局样本不足，暂无法绘制雷达图", "Not enough matches yet to plot radar."))}</p>`;
    if (prad && prad.has_data) {
      const gridPolys = (prad.grid_polygons || []).map((p) => `<polygon class="recap-radar-grid" points="${esc(p)}"></polygon>`).join("");
      const axes = (prad.metrics || []).map((m) => `<line class="recap-radar-axis" x1="${prad.center_x}" y1="${prad.center_y}" x2="${m.axis_x}" y2="${m.axis_y}"></line>`).join("");
      const medPoly = median && median.has_data ? `<polygon class="recap-radar-median" points="${esc(median.points)}"></polygon>` : "";
      const nodes = (prad.metrics || [])
        .map((m) => {
          const cx = m.normalized >= 100 ? m.axis_x : prad.center_x + ((m.axis_x - prad.center_x) * m.normalized) / 100;
          const cy = m.normalized >= 100 ? m.axis_y : prad.center_y + ((m.axis_y - prad.center_y) * m.normalized) / 100;
          return `<circle class="recap-radar-node" cx="${cx}" cy="${cy}" r="4"></circle>`;
        })
        .join("");
      const labels = (prad.metrics || [])
        .map((m) => {
          const lines = (m.label_lines || [])
            .map((line, i) => `<tspan class="recap-radar-label-line" x="${m.label_x}" dy="${i === 0 ? 0 : 13}">${esc(line)}</tspan>`)
            .join("");
          return `<text class="recap-radar-label" x="${m.label_x}" y="${m.label_y}" text-anchor="${esc(m.anchor)}">${lines}<tspan class="recap-radar-label-val" x="${m.label_x}" dy="15">${esc(m.value)}</tspan></text>`;
        })
        .join("");
      radarHtml =
        `<div class="recap-radar-wrap"><svg class="recap-radar-svg" viewBox="0 0 360 332" role="img" aria-label="${esc(L("个人六维能力雷达图", "Six-axis player radar"))}">${gridPolys}${axes}${medPoly}<g class="recap-radar-bloom-group" style="transform-origin:${prad.center_x}px ${prad.center_y}px;"><polygon class="recap-radar-data" points="${esc(prad.data_points)}"></polygon>${nodes}</g>${labels}</svg></div>` +
        (prad.tobi_note ? `<p class="recap-radar-note">${esc(prad.tobi_note)}</p>` : "");
    }

    // Relationships HTML
    let relHtml = `<p class="recap-empty-inline">${esc(L("与同桌牌手交手满一定局数后，这里将解锁你的铁搭子与本季天敌。", "Play more shared tables to unlock your Best Partner, Nemesis, Lucky Charm, and Rival."))}</p>`;
    if (prel && prel.has_data) {
      const specs = [
        ["best_partner", L("铁搭子", "Best Partner"), L("同桌最多次", "Most shared games"), "is-partner"],
        ["nemesis", L("本季天敌", "Season Nemesis"), L("同桌场均最低", "Lowest avg vs"), "is-nemesis"],
        ["lucky_charm", L("本季福星", "Lucky Charm"), L("同桌场均最高", "Highest avg vs"), "is-charm"],
        ["best_rival", L("最佳宿敌", "Best Rival"), L("势均力敌交锋", "Closest H2H"), "is-rival"],
      ];
      relHtml =
        `<div class="recap-rel-grid">` +
        specs
          .map(([k, label, sub, cls]) => {
            const item = prel[k];
            if (!item) {
              return `<div class="recap-rel-card ${cls}"><div class="recap-rel-top"><span class="recap-rel-role">${esc(label)}</span><small>${esc(sub)}</small></div><p class="recap-empty-inline">${esc(L("样本不足", "Not enough shared games"))}</p></div>`;
            }
            const avgPt = Number(item.my_avg_points ?? 0);
            const barPct = Math.min((Math.abs(avgPt) / 45) * 50, 50).toFixed(1);
            const href = playerUrl(item.user_id);
            return (
              `<div class="recap-rel-card ${cls}">` +
              `<div class="recap-rel-top"><span class="recap-rel-role">${esc(label)}</span><small>${esc(sub)}</small></div>` +
              `<div class="recap-rel-person">${renderAvatarHtml(item, "recap-avatar is-sm", href)}<div class="recap-rel-copy"><a href="${esc(href)}">${esc(item.display_name)}</a><small>${esc(item.shared_games)} ${esc(L("局同桌", "shared"))} · ${esc(L("我胜", "W"))} ${esc(item.my_beats)} / ${esc(L("负", "L"))} ${esc(item.their_beats)}</small></div></div>` +
              `<div class="recap-diverge-wrap"><div class="recap-diverge-track" aria-hidden="true"><span class="recap-diverge-mid"></span><span class="recap-diverge-bar ${avgPt >= 0 ? "is-pos" : "is-neg"}" style="--bar-w:${barPct}%"></span></div><span class="recap-diverge-val ${avgPt >= 0 ? "is-pos" : "is-neg"}">${esc(fmtPt(avgPt))} pt/${esc(L("局", "g"))}</span></div>` +
              `</div>`
            );
          })
          .join("") +
        `</div>`;
    }

    // Extremes & Penalty Bill
    const nw = pex.narrowest_win;
    const ne = pex.narrowest_escape;
    const hg = pex.highest_game;
    const lg = pex.lowest_game;
    const pb = pex.penalty_bill;

    const penaltyHtml =
      !pb || pb.clean_record || !pb.count
        ? `<div class="recap-clean-stamp"><div class="recap-ink-stamp"><span>CLEAN RECORD</span><strong>${esc(L("零罚分 · 模范牌手", "ZERO PENALTIES"))}</strong><small>${esc(L("全季零错和 · 零违规", "Spotless table etiquette"))}</small></div></div>`
        : `<ul class="recap-receipt-items">${(pb.items || [])
            .map(
              (it) =>
                `<li><div><a href="${esc(matchUrl(it.match_id))}">${esc(it.reason || L("裁定罚分", "Penalty"))}</a><small>${esc((it.played_at || "").slice(0, 10))}</small></div><strong class="is-neg">${esc(fmtPt(it.points))} pt</strong></li>`,
            )
            .join("")}</ul><div class="recap-receipt-total"><span>${esc(L("累计学费", "Total Tuition"))} (${esc(pb.count)})</span><strong class="is-neg">${esc(fmtPt(pb.total_points))} pt</strong></div>`;

    return `
      <article class="panel recap-p-banner">
        <div class="recap-p-banner-top">
          <div class="recap-p-id">
            ${renderAvatarHtml(pp, "recap-avatar is-xl", pUrl)}
            <div class="recap-p-meta">
              <div class="recap-p-badges">
                <span class="recap-rank-pill">#${esc(pp.rank)} / ${esc(pp.total_players)}</span>
                ${pp.percentile != null ? `<span class="recap-pct-pill">${esc(L("超越本季", "Beat"))} ${Math.round(pp.percentile)}% ${esc(L("牌手", "of players"))}</span>` : ""}
                ${pp.finals_qualified ? `<span class="r-status is-open">${esc(L("晋级决赛线", "Finals Qualified"))}</span>` : ""}
                ${pp.title_text ? `<span class="r-title" title="${esc(pp.title_desc || "")}">${esc(pp.title_text)}</span>` : ""}
              </div>
              <h3 class="recap-p-name"><a href="${esc(pUrl)}">${esc(pp.display_name)}</a></h3>
              <p class="recap-p-quickstats">
                <span>${esc(ps.matches)} ${esc(L("半庄", "hanchan"))}</span>
                <span aria-hidden="true">·</span>
                <span>${esc(L("平均顺位", "Avg Place"))} <b>${ps.avg_place != null ? Number(ps.avg_place).toFixed(2) : "—"}</b></span>
                <span aria-hidden="true">·</span>
                <span>${esc(L("均点", "Avg Score"))} <b>${esc(fmtInt(ps.avg_score))}</b></span>
                <span aria-hidden="true">·</span>
                <a class="r-link" href="${esc(pUrl)}">${esc(L("完整档案", "Full Profile"))} →</a>
              </p>
            </div>
          </div>
          <div class="recap-p-total">
            <span class="recap-p-total-label">${esc(L("本季总积分", "Season Total"))}</span>
            <strong class="recap-p-total-val ${ps.total_points >= 0 ? "is-pos" : "is-neg"}" data-recap-countup>${esc(fmtPt(ps.total_points))}</strong>
            <span class="recap-p-total-unit">RANK POINTS</span>
          </div>
        </div>
        <div class="recap-place-bar-wrap">
          <div class="recap-place-bar">
            <span class="recap-place-seg is-p1" style="width:${Number(ps.first_rate || 0)}%"></span>
            <span class="recap-place-seg is-p2" style="width:${Number(ps.second_rate || 0)}%"></span>
            <span class="recap-place-seg is-p3" style="width:${Number(ps.third_rate || 0)}%"></span>
            <span class="recap-place-seg is-p4" style="width:${Number(ps.fourth_rate || 0)}%"></span>
          </div>
          <div class="recap-place-legend">
            <span><i class="is-p1"></i>1${esc(L("位", "st"))} <b>${esc(ps.first_count)}</b> (${esc(fmtPct(ps.first_rate))})</span>
            <span><i class="is-p2"></i>2${esc(L("位", "nd"))} <b>${esc(ps.second_count)}</b> (${esc(fmtPct(ps.second_rate))})</span>
            <span><i class="is-p3"></i>3${esc(L("位", "rd"))} <b>${esc(ps.third_count)}</b> (${esc(fmtPct(ps.third_rate))})</span>
            <span><i class="is-p4"></i>4${esc(L("位", "th"))} <b>${esc(ps.fourth_count)}</b> (${esc(fmtPct(ps.fourth_rate))})</span>
          </div>
        </div>
        ${pv.verdict ? `<blockquote class="recap-verdict"><span class="recap-verdict-mark" aria-hidden="true">“</span><p>${esc(pv.verdict)}</p></blockquote>` : ""}
      </article>

      <div class="recap-flip-section" data-flip-group>
        <div class="recap-subhead">
          <div>
            <p class="eyebrow">${esc(L("三张赛季密牌", "THREE REVEAL TILES"))}</p>
            <h3>${esc(L("翻牌揭晓：牌风 · 方位 · 日内耐力", "Flip to Reveal: Style · Seat Fate · Stamina"))}</h3>
          </div>
          <button type="button" class="secondary-button recap-flip-all-btn" data-flip-all>${esc(L("全部翻开 / 复位", "Flip All Tiles"))}</button>
        </div>
        <div class="recap-flip-grid">
          <div class="recap-flip-card" data-flip-card tabindex="0" role="button" aria-pressed="false">
            <div class="recap-flip-inner">
              <div class="recap-flip-face recap-flip-back">
                <span class="recap-tile-corner">I · STYLE</span>
                <div class="recap-tile-emblem" aria-hidden="true">發</div>
                <strong>${esc(L("心跳指数 & 牌风人格", "Heartbeat & Archetype"))}</strong>
                <span class="recap-tile-tap">${esc(L("点击翻开", "Tap to reveal"))}</span>
              </div>
              <div class="recap-flip-face recap-flip-front">
                <div class="recap-tile-head"><span>01 · ${esc(L("牌风人格", "PLAYSTYLE"))}</span><span class="recap-tile-hint">${esc(L("点击翻转", "Flip"))}</span></div>
                <div class="recap-hb-wrap">
                  <svg class="recap-ring-svg" viewBox="0 0 100 100" aria-hidden="true"><circle class="recap-ring-track" cx="50" cy="50" r="40"></circle><circle class="recap-ring-fill is-hb" cx="50" cy="50" r="40" style="--ring-pct:${Math.min(hb, 100)}"></circle></svg>
                  <div class="recap-ring-center"><strong>${Math.round(hb)}</strong><small>BPM</small></div>
                </div>
                <h4 class="recap-tile-title">${esc(pv.archetype_title || "—")}</h4>
                <p class="recap-tile-desc">${esc(pv.archetype_tagline || "")}</p>
                <div class="recap-tile-kv"><span>${esc(L("得点波动", "Score σ"))} <b>${esc(fmtInt(pv.score_std))}</b></span><span>${esc(L("PT波动", "PT σ"))} <b>${pv.points_std != null ? Number(pv.points_std).toFixed(1) : "—"}</b></span></div>
              </div>
            </div>
          </div>

          <div class="recap-flip-card" data-flip-card tabindex="0" role="button" aria-pressed="false">
            <div class="recap-flip-inner">
              <div class="recap-flip-face recap-flip-back">
                <span class="recap-tile-corner">II · WIND</span>
                <div class="recap-tile-emblem" aria-hidden="true">東</div>
                <strong>${esc(L("玄学起家方位", "Seat Fate"))}</strong>
                <span class="recap-tile-tap">${esc(L("点击翻开", "Tap to reveal"))}</span>
              </div>
              <div class="recap-flip-face recap-flip-front">
                <div class="recap-tile-head"><span>02 · ${esc(L("玄学起家", "SEAT FATE"))}</span><span class="recap-tile-hint">${esc(L("点击翻转", "Flip"))}</span></div>
                ${seatHtml}
              </div>
            </div>
          </div>

          <div class="recap-flip-card" data-flip-card tabindex="0" role="button" aria-pressed="false">
            <div class="recap-flip-inner">
              <div class="recap-flip-face recap-flip-back">
                <span class="recap-tile-corner">III · STAMINA</span>
                <div class="recap-tile-emblem is-red" aria-hidden="true">中</div>
                <strong>${esc(L("日内耐力 · 首局 vs 续战", "Session Stamina"))}</strong>
                <span class="recap-tile-tap">${esc(L("点击翻开", "Tap to reveal"))}</span>
              </div>
              <div class="recap-flip-face recap-flip-front">
                <div class="recap-tile-head"><span>03 · ${esc(L("日内耐力", "SESSION STAMINA"))}</span><span class="recap-tile-hint">${esc(L("点击翻转", "Flip"))}</span></div>
                ${staminaHtml}
              </div>
            </div>
          </div>
        </div>
      </div>

      <article class="panel recap-curve-card">
        <div class="recap-subhead">
          <div>
            <p class="eyebrow">${esc(L("个人积分走势", "ROLLERCOASTER CURVE"))}</p>
            <h3>${esc(L("赛季积分过山车曲线", "Cumulative Points Rollercoaster"))}</h3>
          </div>
          <div class="recap-curve-anchors-legend">${ancHtml}</div>
        </div>
        <div class="recap-curve-stage" data-personal-curve-stage>
          <svg class="recap-curve-svg" viewBox="0 0 860 310" role="img" aria-label="${esc(L("个人赛季累计积分曲线图", "Personal cumulative points curve"))}" data-personal-curve-svg></svg>
          <div class="recap-chart-tooltip" data-personal-curve-tooltip hidden aria-live="polite"></div>
        </div>
      </article>

      <div class="recap-days-grid">
        ${dayCardHtml(pd.best_day, true)}
        ${dayCardHtml(pd.worst_day, false)}
      </div>

      <div class="recap-streaks-grid">
        <div class="panel recap-streak-tile is-gold"><span class="recap-streak-label">${esc(L("最长连一位", "Win Streak"))}</span><strong data-recap-countup>${streakVal(pst.win_streak)}</strong><small>${esc(L("连庄", "in a row"))}</small></div>
        <div class="panel recap-streak-tile is-pos"><span class="recap-streak-label">${esc(L("最长连正分", "Positive Streak"))}</span><strong data-recap-countup>${streakVal(pst.positive_streak)}</strong><small>${esc(L("连局", "in a row"))}</small></div>
        <div class="panel recap-streak-tile is-wall"><span class="recap-streak-label">${esc(L("最长避四连击", "Avoid-4th Streak"))}</span><strong data-recap-countup>${streakVal(pst.avoid_fourth_streak)}</strong><small>${esc(L("连避", "in a row"))}</small></div>
        <div class="panel recap-streak-tile is-neg"><span class="recap-streak-label">${esc(L("最惨连吃四", "4th-Place Skid"))}</span><strong data-recap-countup>${streakVal(pst.fourth_streak)}</strong><small>${esc(L("连四", "in a row"))}</small></div>
      </div>

      <div class="recap-radar-rel-grid">
        <article class="panel recap-radar-card" data-radar-bloom>
          <div class="recap-subhead">
            <div><p class="eyebrow">${esc(L("六维战力剖面", "SIX-AXIS PROFILE"))}</p><h3>${esc(L("个人六维雷达图", "Playstyle Radar"))}</h3></div>
            <div class="recap-radar-legend"><span><i class="is-self"></i>${esc(L("本季个人", "Player"))}</span>${median && median.has_data ? `<span><i class="is-median"></i>${esc(L("赛季中位数", "Season Median"))}</span>` : ""}</div>
          </div>
          ${radarHtml}
        </article>
        <article class="panel recap-rel-panel">
          <div class="recap-subhead">
            <div><p class="eyebrow">${esc(L("牌桌缘分图谱", "TABLE RELATIONSHIPS"))}</p><h3>${esc(L("牌桌人际关系图谱", "Partners, Nemeses & Rivals"))}</h3></div>
            ${prel && prel.min_together ? `<span class="recap-meta-chip">${esc(L("同桌门槛 ≥", "Min shared ≥"))} ${esc(prel.min_together)} ${esc(L("局", "g"))}</span>` : ""}
          </div>
          ${relHtml}
        </article>
      </div>

      <div class="recap-extremes-grid">
        <div class="recap-clutch-grid">
          <div class="panel recap-clutch-card">
            <span class="recap-clutch-kicker">${esc(L("最惊险一位", "Narrowest Win"))}</span>
            ${nw ? `<strong class="recap-clutch-val is-pos">+${esc(fmtInt(nw.margin ?? nw.diff ?? 0))} <small>${esc(L("点", "pts"))}</small></strong><p class="recap-clutch-desc">${esc(L("终局", "Final"))} ${esc(fmtInt(nw.final_score))}${nw.runner_up ? ` · ${esc(L("险胜", "over"))} ${esc(nw.runner_up)}` : ""}</p><a class="recap-clutch-link" href="${esc(matchUrl(nw.match_id))}">${esc((nw.played_at || "").slice(0, 10))} · ${esc(L("复盘对局", "View Match"))} →</a>` : `<strong class="recap-clutch-val">—</strong><p class="recap-clutch-desc">${esc(L("本季尚未收获一位", "No 1st-place finish yet"))}</p>`}
          </div>
          <div class="panel recap-clutch-card">
            <span class="recap-clutch-kicker">${esc(L("死里逃生", "Narrowest Escape"))}</span>
            ${ne ? `<strong class="recap-clutch-val">${esc(fmtInt(ne.final_score))} <small>${esc(L("点", "pts"))}</small></strong><p class="recap-clutch-desc">${ne.placement ? `${Math.round(ne.placement)}${esc(L("位", "th"))} · ` : ""}${esc(L("贴线守住不飞 / 险险避四", "Survived on the razor edge"))}</p><a class="recap-clutch-link" href="${esc(matchUrl(ne.match_id))}">${esc((ne.played_at || "").slice(0, 10))} · ${esc(L("复盘对局", "View Match"))} →</a>` : `<strong class="recap-clutch-val">—</strong><p class="recap-clutch-desc">${esc(L("暂无记录", "No record"))}</p>`}
          </div>
          <div class="panel recap-clutch-card">
            <span class="recap-clutch-kicker">${esc(L("单局最高打点", "Highest Game"))}</span>
            ${hg ? `<strong class="recap-clutch-val is-pos">${esc(fmtInt(hg.final_score))}</strong><p class="recap-clutch-desc">${hg.rank_points != null ? `${esc(fmtPt(hg.rank_points))} pt` : ""}${hg.placement ? ` · ${Math.round(hg.placement)}${esc(L("位", "st"))}` : ""}</p><a class="recap-clutch-link" href="${esc(matchUrl(hg.match_id))}">${esc((hg.played_at || "").slice(0, 10))} · ${esc(L("复盘对局", "View Match"))} →</a>` : `<strong class="recap-clutch-val">—</strong>`}
          </div>
          <div class="panel recap-clutch-card">
            <span class="recap-clutch-kicker">${esc(L("单局最低点", "Lowest Game"))}</span>
            ${lg ? `<strong class="recap-clutch-val is-neg">${esc(fmtInt(lg.final_score))}</strong><p class="recap-clutch-desc">${lg.rank_points != null ? `${esc(fmtPt(lg.rank_points))} pt` : ""}${lg.placement ? ` · ${Math.round(lg.placement)}${esc(L("位", "th"))}` : ""}</p><a class="recap-clutch-link" href="${esc(matchUrl(lg.match_id))}">${esc((lg.played_at || "").slice(0, 10))} · ${esc(L("复盘对局", "View Match"))} →</a>` : `<strong class="recap-clutch-val">—</strong>`}
          </div>
        </div>
        <article class="panel recap-penalty-receipt">
          <div class="recap-receipt-head"><span class="eyebrow">${esc(L("纪律账单", "DISCIPLINE LEDGER"))}</span><h3>${esc(L("本季罚分账单", "Season Penalty Bill"))}</h3></div>
          ${penaltyHtml}
        </article>
      </div>
    `;
  }

  async function switchPlayer(userId, { scrollToPersonal = false } = {}) {
    if (!userId || state.switching) return;
    const personalBody = root.querySelector("[data-personal-body]");
    const selectEl = root.querySelector("[data-player-select]");
    if (!personalBody) return;

    state.switching = true;
    personalBody.classList.add("is-switching");
    if (selectEl) selectEl.value = String(userId);

    try {
      const res = await fetch(apiPlayerUrl(userId), {
        headers: { "X-Requested-With": "fetch", Accept: "application/json" },
        credentials: "same-origin",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (!data.ok || !data.personal) throw new Error("Invalid recap payload");

      state.personal = data.personal;
      if (data.race) state.race = data.race;
      if (data.radar_median) state.radarMedian = data.radar_median;

      // Update URL without reload
      const url = new URL(window.location.href);
      url.searchParams.set("player_id", String(userId));
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);

      // Update Personal DOM
      personalBody.innerHTML = renderPersonalHtml(state.personal);
      const posterControls = root.querySelector("[data-poster-controls]");
      if (posterControls) posterControls.hidden = false;
      root.querySelectorAll("[data-open-poster]").forEach((b) => {
        b.disabled = false;
      });

      // Highlight podium card if applicable
      root.querySelectorAll(".recap-podium-card").forEach((card) => {
        const pick = card.querySelector("[data-pick-player]");
        card.classList.toggle("is-focused", pick && String(pick.dataset.pickPlayer) === String(userId));
      });

      // Re-render Race chart + Personal curve + Interactive bindings
      renderRaceChart(false);
      renderPersonalCurve(true);
      initCountUps(personalBody);
      initFlipCards(personalBody);
      initRadarBloom(personalBody);

      if (scrollToPersonal) {
        const anchor = document.getElementById("personal-recap");
        anchor?.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
      }
    } catch (err) {
      // Fallback: full navigation so user is never stuck
      const url = new URL(window.location.href);
      url.searchParams.set("player_id", String(userId));
      window.location.assign(url.pathname + url.search + "#personal-recap");
    } finally {
      state.switching = false;
      personalBody.classList.remove("is-switching");
    }
  }

  // Bind season switcher, player switcher, quick picks, race chips
  const seasonSelect = root.querySelector("[data-season-select]");
  seasonSelect?.addEventListener("change", () => {
    if (seasonSelect.value) window.location.assign(seasonSelect.value);
  });

  const playerSelect = root.querySelector("[data-player-select]");
  playerSelect?.addEventListener("change", () => {
    if (playerSelect.value) switchPlayer(playerSelect.value, { scrollToPersonal: true });
  });

  root.addEventListener("click", (e) => {
    const pickBtn = e.target.closest("[data-pick-player]");
    if (pickBtn) {
      switchPlayer(pickBtn.dataset.pickPlayer, { scrollToPersonal: true });
      return;
    }
    const raceChip = e.target.closest("[data-race-series-btn]");
    if (raceChip) {
      switchPlayer(raceChip.dataset.raceSeriesBtn, { scrollToPersonal: false });
    }
  });

  // ------------------------------------------------------------------------
  // 8. Client-Side 1080×1920 Share Poster Generator (2 Skins: Press & Parlour)
  // ------------------------------------------------------------------------
  const NO_LINE_START = new Set(["，", "。", "、", "；", "：", "！", "？", "）", "】", "》", "”", ",", ".", ";", ":", "!", "?"]);

  function wrapText(ctx, text, x, y, maxWidth, lineHeight, maxLines = 3) {
    const chars = Array.from(String(text || ""));
    let line = "";
    let lineCount = 0;
    for (let i = 0; i < chars.length; i += 1) {
      const ch = chars[i];
      const test = line + ch;
      if (ctx.measureText(test).width > maxWidth && line) {
        lineCount += 1;
        if (lineCount >= maxLines) {
          ctx.fillText(line.slice(0, -1) + "…", x, y);
          return y + lineHeight;
        }
        if (NO_LINE_START.has(ch) && line.length > 1) {
          ctx.fillText(line + ch, x, y);
          line = "";
        } else {
          ctx.fillText(line, x, y);
          line = ch;
        }
        y += lineHeight;
      } else {
        line = test;
      }
    }
    if (line) ctx.fillText(line, x, y);
    return y + lineHeight;
  }

  function loadSameOriginImage(src) {
    return new Promise((resolve) => {
      if (!src) return resolve(null);
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => resolve(null);
      img.src = src;
    });
  }

  async function renderPosterDataUrl(skin = "press") {
    const p = state.personal;
    const s = state.season;
    if (!p || !s) return null;

    const canvas = document.createElement("canvas");
    canvas.width = 1080;
    canvas.height = 1920;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;

    const isParlour = skin === "parlour";
    const C = isParlour
      ? {
          bg: "#101d18",
          card: "#162721",
          cardAlt: "#1c3129",
          ink: "#f6f1e6",
          muted: "#a9b7ae",
          rule: "rgba(212, 175, 55, 0.34)",
          ruleStrong: "#d4af37",
          accent: "#d4af37",
          pos: "#52d1a0",
          neg: "#f06a54",
          badgeBg: "#d4af37",
          badgeFg: "#101d18",
        }
      : {
          bg: "#f2ecdf",
          card: "#f8f3e8",
          cardAlt: "#ebe3d2",
          ink: "#16130f",
          muted: "#5b5347",
          rule: "rgba(22, 19, 15, 0.22)",
          ruleStrong: "#16130f",
          accent: "#c23a16",
          pos: "#0f766e",
          neg: "#c23a16",
          badgeBg: "#16130f",
          badgeFg: "#f2ecdf",
        };

    const serif = '"Songti SC", "Noto Serif SC", Georgia, serif';
    const sans = '"PingFang SC", "Hiragino Sans GB", "Helvetica Neue", sans-serif';
    const mono = '"SF Mono", Menlo, Consolas, monospace';

    // Background
    ctx.fillStyle = C.bg;
    ctx.fillRect(0, 0, 1080, 1920);

    // Subtle texture / felt gradient
    if (isParlour) {
      const rg = ctx.createRadialGradient(540, 420, 80, 540, 960, 1080);
      rg.addColorStop(0, "rgba(212, 175, 55, 0.09)");
      rg.addColorStop(1, "rgba(0, 0, 0, 0.32)");
      ctx.fillStyle = rg;
      ctx.fillRect(0, 0, 1080, 1920);
    } else {
      ctx.fillStyle = "rgba(22, 19, 15, 0.03)";
      for (let gx = 40; gx < 1040; gx += 36) {
        for (let gy = 40; gy < 1880; gy += 36) {
          ctx.fillRect(gx, gy, 2, 2);
        }
      }
    }

    // Outer editorial border
    ctx.strokeStyle = C.ruleStrong;
    ctx.lineWidth = 4;
    ctx.strokeRect(42, 42, 996, 1836);
    ctx.strokeStyle = C.rule;
    ctx.lineWidth = 1.5;
    ctx.strokeRect(54, 54, 972, 1812);

    const X = 88;
    const CW = 904;

    // 1. Masthead
    ctx.fillStyle = C.accent;
    ctx.font = `700 22px ${mono}`;
    ctx.fillText("BRISBANE RIICHI MAHJONG LEAGUE", X, 114);
    ctx.fillStyle = C.muted;
    ctx.textAlign = "right";
    ctx.fillText(L("个人赛季战报 · WRAPPED", "SEASON ALMANAC · WRAPPED"), X + CW, 114);
    ctx.textAlign = "left";

    ctx.fillStyle = C.ink;
    ctx.font = `900 54px ${serif}`;
    ctx.fillText(String(s.name || "Season Almanac"), X, 182);

    ctx.strokeStyle = C.ruleStrong;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(X, 208);
    ctx.lineTo(X + CW, 208);
    ctx.stroke();

    // 2. Player Identity & Score Hero
    const pp = p.player || {};
    const ps = p.summary || {};
    const pv = p.volatility || {};
    const avMeta = getAvatarMeta(pp);
    const avImg = avMeta.kind === "upload" ? await loadSameOriginImage(avMeta.src) : null;

    // Avatar disc
    const avX = X + 62;
    const avY = 304;
    ctx.save();
    ctx.beginPath();
    ctx.arc(avX, avY, 58, 0, Math.PI * 2);
    ctx.closePath();
    ctx.clip();
    if (avImg) {
      ctx.drawImage(avImg, avX - 58, avY - 58, 116, 116);
    } else {
      ctx.fillStyle = avMeta.kind === "preset" ? avMeta.bg : C.accent;
      ctx.fillRect(avX - 58, avY - 58, 116, 116);
      ctx.fillStyle = "#ffffff";
      ctx.font = `700 52px ${sans}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(avMeta.kind === "preset" ? avMeta.emoji : avMeta.letter, avX, avY + 3);
    }
    ctx.restore();
    ctx.strokeStyle = C.ruleStrong;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(avX, avY, 58, 0, Math.PI * 2);
    ctx.stroke();

    // Player name + badges
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = C.ink;
    ctx.font = `900 48px ${serif}`;
    ctx.fillText(String(pp.display_name || ""), X + 146, 294);

    // Rank & percentile badges
    const badgeText = `#${pp.rank || "-"} / ${pp.total_players || "-"}` + (pp.percentile != null ? `  ·  ${L("超越", "TOP")} ${Math.round(pp.percentile)}%` : "");
    ctx.fillStyle = C.badgeBg;
    ctx.fillRect(X + 146, 314, Math.min(400, ctx.measureText(badgeText).width * 0.56 + 44), 40);
    ctx.fillStyle = C.badgeFg;
    ctx.font = `800 22px ${mono}`;
    ctx.fillText(badgeText, X + 162, 342);

    if (pp.title_text) {
      ctx.fillStyle = C.accent;
      ctx.font = `800 24px ${sans}`;
      ctx.fillText(`「${pp.title_text}」`, X + 146, 390);
    }

    // Hero Score Box
    ctx.fillStyle = C.card;
    ctx.fillRect(X, 424, CW, 198);
    ctx.strokeStyle = C.rule;
    ctx.lineWidth = 2;
    ctx.strokeRect(X, 424, CW, 198);

    ctx.fillStyle = C.muted;
    ctx.font = `700 20px ${mono}`;
    ctx.fillText(L("本季总积分 · SEASON RANK POINTS", "SEASON RANK POINTS"), X + 32, 466);

    ctx.fillStyle = (ps.total_points ?? 0) >= 0 ? C.pos : C.neg;
    ctx.font = `900 92px ${mono}`;
    ctx.fillText(`${fmtPt(ps.total_points)}`, X + 32, 562);

    // Right side quick KPIs inside hero box
    const qX = X + 520;
    const statsList = [
      [L("半庄数", "MATCHES"), `${ps.matches ?? 0}`],
      [L("平均顺位", "AVG PLACE"), ps.avg_place != null ? Number(ps.avg_place).toFixed(2) : "—"],
      [L("一位率", "1ST RATE"), fmtPct(ps.first_rate)],
      [L("四位率", "4TH RATE"), fmtPct(ps.fourth_rate)],
    ];
    statsList.forEach(([lbl, val], idx) => {
      const col = idx % 2;
      const row = Math.floor(idx / 2);
      const sx = qX + col * 185;
      const sy = 468 + row * 78;
      ctx.fillStyle = C.muted;
      ctx.font = `700 18px ${sans}`;
      ctx.fillText(lbl, sx, sy);
      ctx.fillStyle = C.ink;
      ctx.font = `800 32px ${mono}`;
      ctx.fillText(val, sx, sy + 36);
    });

    // 3. Archetype & Verdict Pull-Quote
    ctx.fillStyle = C.cardAlt;
    ctx.fillRect(X, 650, CW, 186);
    ctx.fillStyle = C.accent;
    ctx.fillRect(X, 650, 10, 186);

    ctx.fillStyle = C.accent;
    ctx.font = `800 22px ${mono}`;
    ctx.fillText(`${L("牌风人格", "ARCHETYPE")} · ${L("心跳指数", "HEARTBEAT")} ${Math.round(pv.heartbeat_score ?? 0)} BPM`, X + 34, 692);
    ctx.fillStyle = C.ink;
    ctx.font = `900 38px ${serif}`;
    ctx.fillText(String(pv.archetype_title || "—"), X + 34, 744);
    ctx.fillStyle = C.muted;
    ctx.font = `600 24px ${sans}`;
    wrapText(ctx, pv.verdict || pv.archetype_tagline || "", X + 34, 786, CW - 64, 34, 2);

    // 4. Rollercoaster Mini Sparkline
    const spY = 868;
    const spH = 310;
    ctx.fillStyle = C.card;
    ctx.fillRect(X, spY, CW, spH);
    ctx.strokeStyle = C.rule;
    ctx.lineWidth = 2;
    ctx.strokeRect(X, spY, CW, spH);

    ctx.fillStyle = C.muted;
    ctx.font = `700 20px ${mono}`;
    ctx.fillText(L("赛季积分过山车曲线 · CUMULATIVE CURVE", "CUMULATIVE POINTS ROLLERCOASTER"), X + 28, spY + 38);

    const pts = p.curve?.points || [];
    if (pts.length > 0) {
      const gx = X + 36;
      const gy = spY + 68;
      const gw = CW - 72;
      const gh = spH - 104;
      let minV = Math.min(0, ...(pts.map((pt) => pt.cumulative)));
      let maxV = Math.max(0, ...(pts.map((pt) => pt.cumulative)));
      if (minV === maxV) {
        minV -= 20;
        maxV += 20;
      }
      const padV = (maxV - minV) * 0.16;
      minV -= padV;
      maxV += padV;
      const px = (i) => (pts.length === 1 ? gx + gw / 2 : gx + (i / (pts.length - 1)) * gw);
      const py = (v) => gy + ((maxV - v) / (maxV - minV)) * gh;
      const zY = py(0);

      // Zero dashed line
      ctx.save();
      ctx.setLineDash([8, 8]);
      ctx.strokeStyle = C.rule;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(gx, zY);
      ctx.lineTo(gx + gw, zY);
      ctx.stroke();
      ctx.restore();

      // Curve stroke
      ctx.strokeStyle = (ps.total_points ?? 0) >= 0 ? C.pos : C.neg;
      ctx.lineWidth = 5;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.beginPath();
      pts.forEach((pt, idx) => {
        if (idx === 0) ctx.moveTo(px(idx), py(pt.cumulative));
        else ctx.lineTo(px(idx), py(pt.cumulative));
      });
      ctx.stroke();

      // Peak & Trough markers
      const peak = p.curve?.anchors?.peak;
      const trough = p.curve?.anchors?.trough;
      if (peak) {
        const idx = pts.findIndex((pt) => pt.game_no === peak.game_no);
        if (idx >= 0) {
          const cx = px(idx);
          const cy = py(peak.cumulative);
          ctx.fillStyle = C.pos;
          ctx.beginPath();
          ctx.arc(cx, cy, 9, 0, Math.PI * 2);
          ctx.fill();
          ctx.font = `800 20px ${mono}`;
          ctx.textAlign = cx > gx + gw * 0.7 ? "right" : "left";
          ctx.fillText(`▲ ${fmtPt(peak.cumulative)}`, cx + (cx > gx + gw * 0.7 ? -14 : 14), Math.max(gy + 16, cy - 8));
        }
      }
      if (trough && (!peak || trough.game_no !== peak.game_no)) {
        const idx = pts.findIndex((pt) => pt.game_no === trough.game_no);
        if (idx >= 0) {
          const cx = px(idx);
          const cy = py(trough.cumulative);
          ctx.fillStyle = C.neg;
          ctx.beginPath();
          ctx.arc(cx, cy, 9, 0, Math.PI * 2);
          ctx.fill();
          ctx.font = `800 20px ${mono}`;
          ctx.textAlign = cx > gx + gw * 0.7 ? "right" : "left";
          ctx.fillText(`▼ ${fmtPt(trough.cumulative)}`, cx + (cx > gx + gw * 0.7 ? -14 : 14), Math.min(gy + gh + 18, cy + 24));
        }
      }
      ctx.textAlign = "left";
    }

    // 5. 2x2 Highlights Grid (Streaks, Seat Fate, Table Rivals, Session Stamina)
    const gridY = 1212;
    const boxW = (CW - 24) / 2;
    const boxH = 248;

    const pst = p.streaks || {};
    const psf = p.seat_fate || {};
    const prel = p.relationships || {};
    const pstm = p.stamina || null;

    const luckyLabel = psf.lucky_seat ? (typeof psf.lucky_seat === "object" ? psf.lucky_seat.label || psf.lucky_seat.seat : psf.lucky_seat) : "—";
    const cursedLabel = psf.cursed_seat ? (typeof psf.cursed_seat === "object" ? psf.cursed_seat.label || psf.cursed_seat.seat : psf.cursed_seat) : "—";

    const staminaPosterTitle = pstm
      ? pstm.has_followup
        ? `${pstm.archetype_title} · ${pstm.stamina_score}`
        : `${pstm.archetype_title}`
      : "—";
    const staminaPosterSub = pstm
      ? pstm.has_followup
        ? `${L("首局", "G1")} ${fmtPt(pstm.first_avg_points)}  |  ${L("续战", "G2+")} ${fmtPt(pstm.later_avg_points)} · ${L("单日最多", "Max")}${pstm.max_day_games}${L("局", "g")}`
        : `${L("首局均", "G1 avg")} ${fmtPt(pstm.first_avg_points)} · ${L("正分率", "Pos")} ${Math.round(pstm.first_positive_rate ?? 0)}%`
      : "—";

    const cards = [
      {
        kicker: L("连击纪录 · STREAKS", "STREAKS"),
        title: `${L("最长连一位", "Win")} ${streakVal(pst.win_streak)} · ${L("避四", "No-4th")} ${streakVal(pst.avoid_fourth_streak)}`,
        sub: `${L("最长连正分", "Positive")}: ${streakVal(pst.positive_streak)}  |  ${L("连吃四", "4th Skid")}: ${streakVal(pst.fourth_streak)}`,
      },
      {
        kicker: L("玄学起家 · SEAT FATE", "SEAT FATE"),
        title: `${L("天选", "Lucky")}: ${luckyLabel}`,
        sub: `${L("受难席位", "Cursed")}: ${cursedLabel}`,
      },
      {
        kicker: L("牌桌缘分 · TABLE RIVALS", "TABLE RIVALS"),
        title: prel.lucky_charm ? `${L("福星", "Charm")}: ${prel.lucky_charm.display_name}` : L("同桌样本积累中", "More tables needed"),
        sub: prel.nemesis ? `${L("天敌", "Nemesis")}: ${prel.nemesis.display_name} (${fmtPt(prel.nemesis.my_avg_points)}/g)` : (prel.best_partner ? `${L("铁搭子", "Partner")}: ${prel.best_partner.display_name}` : "—"),
      },
      {
        kicker: L("日内耐力 · SESSION STAMINA", "SESSION STAMINA"),
        title: staminaPosterTitle,
        sub: staminaPosterSub,
      },
    ];

    cards.forEach((c, idx) => {
      const col = idx % 2;
      const row = Math.floor(idx / 2);
      const bx = X + col * (boxW + 24);
      const by = gridY + row * (boxH + 24);

      ctx.fillStyle = C.card;
      ctx.fillRect(bx, by, boxW, boxH);
      ctx.strokeStyle = C.rule;
      ctx.lineWidth = 2;
      ctx.strokeRect(bx, by, boxW, boxH);
      ctx.fillStyle = C.accent;
      ctx.fillRect(bx, by, boxW, 6);

      ctx.fillStyle = C.muted;
      ctx.font = `700 18px ${mono}`;
      ctx.fillText(c.kicker, bx + 26, by + 48);

      ctx.fillStyle = C.ink;
      ctx.font = `900 30px ${serif}`;
      wrapText(ctx, c.title, bx + 26, by + 104, boxW - 52, 40, 2);

      ctx.fillStyle = C.muted;
      ctx.font = `600 22px ${sans}`;
      wrapText(ctx, c.sub, bx + 26, by + 188, boxW - 52, 30, 2);
    });

    // 6. Footer Colophon
    ctx.strokeStyle = C.ruleStrong;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(X, 1762);
    ctx.lineTo(X + CW, 1762);
    ctx.stroke();

    ctx.fillStyle = C.ink;
    ctx.font = `800 26px ${serif}`;
    ctx.fillText("Brisbane Riichi Mahjong League", X, 1812);
    ctx.fillStyle = C.accent;
    ctx.font = `700 24px ${mono}`;
    ctx.textAlign = "right";
    ctx.fillText("bneriichi.com", X + CW, 1812);
    ctx.textAlign = "left";

    return canvas.toDataURL("image/png");
  }

  function initPosterModal() {
    const dialog = document.getElementById("recap-poster-dialog");
    const previewImg = dialog?.querySelector("[data-poster-img]");
    const downloadBtn = dialog?.querySelector("[data-download-poster]");
    const closeBtn = dialog?.querySelector("[data-close-poster]");
    let latestDataUrl = null;

    function syncSkinPills() {
      root.querySelectorAll("[data-poster-skin]").forEach((btn) => {
        const active = btn.dataset.posterSkin === state.posterSkin;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-pressed", String(active));
      });
    }

    async function refreshPreview() {
      if (!previewImg || !state.personal) return;
      latestDataUrl = await renderPosterDataUrl(state.posterSkin);
      if (latestDataUrl) previewImg.src = latestDataUrl;
    }

    root.addEventListener("click", async (e) => {
      const skinBtn = e.target.closest("[data-poster-skin]");
      if (skinBtn) {
        state.posterSkin = skinBtn.dataset.posterSkin;
        syncSkinPills();
        if (dialog?.open) await refreshPreview();
        return;
      }

      const openBtn = e.target.closest("[data-open-poster]");
      if (openBtn && !openBtn.disabled && state.personal && dialog) {
        syncSkinPills();
        await refreshPreview();
        if (typeof dialog.showModal === "function") {
          dialog.showModal();
        } else {
          dialog.setAttribute("open", "open");
        }
      }
    });

    closeBtn?.addEventListener("click", () => {
      if (typeof dialog?.close === "function") dialog.close();
      else dialog?.removeAttribute("open");
    });

    dialog?.addEventListener("click", (e) => {
      if (e.target === dialog && typeof dialog.close === "function") dialog.close();
    });

    downloadBtn?.addEventListener("click", async () => {
      if (!latestDataUrl) await refreshPreview();
      if (!latestDataUrl) return;
      const a = document.createElement("a");
      const safeName = String(state.personal?.player?.display_name || "player").replace(/[^\w\u4e00-\u9fa5-]+/g, "_");
      a.download = `brml-recap-${safeName}-${state.posterSkin}.png`;
      a.href = latestDataUrl;
      document.body.appendChild(a);
      a.click();
      a.remove();
    });
  }

  // ------------------------------------------------------------------------
  // Boot Everything
  // ------------------------------------------------------------------------
  initScrollReveals(root);
  initCountUps(root);
  initTrophyEffects();
  initRaceSection();
  if (state.personal) {
    renderPersonalCurve(true);
    initFlipCards(root);
    initRadarBloom(root);
  }
  initPosterModal();
})();
