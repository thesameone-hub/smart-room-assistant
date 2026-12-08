"use strict";

/* Pure vanilla 160x128 OLED preview renderer matching CGDN1 V0.4.x layouts and ui_icons.h bitmaps. */
(function (root) {
  const W = 160;
  const H = 128;
  const MARGIN = 4;
  let FG = "#edf6f0";
  const BG = "#0a0f0d";
  let DIM = "#8aa196";

  let activeAppearance = null;
  let activePageId = 0;
  const decodedBitmaps = new Map();

  const FAMILY_PREFIX = ["legacy", "inter", "atkinson", "plex"];
  const PROFILE_PRESETS = [
    { clock_font: 0, sensor_font: 0, body_font: 0, diag_font: 0, num_weight: 0, icon_style: 0 },
    { clock_font: 1, sensor_font: 1, body_font: 1, diag_font: 1, num_weight: 0, icon_style: 0 },
    { clock_font: 2, sensor_font: 2, body_font: 2, diag_font: 2, num_weight: 1, icon_style: 1 },
    { clock_font: 3, sensor_font: 3, body_font: 3, diag_font: 3, num_weight: 0, icon_style: 0 },
  ];

  function resolveAppearance(app, pageId) {
    const a = app || { profile: 0, clock_font: 0, sensor_font: 0, body_font: 0, diag_font: 0, text_size: 1, num_weight: 0, num_style: 0, indicator: 4, icon_style: 0, overrides: "00000000000000000" };
    const ovStr = typeof a.overrides === "string" ? a.overrides : "";
    const ov = pageId >= 0 && pageId < ovStr.length ? Number(ovStr[pageId]) || 0 : 0;
    if (ov >= 1 && ov <= 4) {
      const p = PROFILE_PRESETS[ov - 1];
      return { ...a, ...p, profile: ov - 1 };
    }
    if (a.profile >= 0 && a.profile <= 3) {
      return { ...a, ...PROFILE_PRESETS[a.profile] };
    }
    return a;
  }

  function decodeBitmapBytes(fontKey, b64) {
    if (decodedBitmaps.has(fontKey)) return decodedBitmaps.get(fontKey);
    const bin = atob(b64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    decodedBitmaps.set(fontKey, arr);
    return arr;
  }

  function pickBitmapFont(size, weight) {
    const pack = root.CGDN1_OLED_FONTS;
    if (!pack || !activeAppearance || activeAppearance.customFontFamily) return null;
    const isDiag = (activePageId >= 10 && activePageId <= 13) || activePageId === 8;
    const isHero = size >= 28;
    const isHeading = !isHero && (size >= 13 && (weight || 500) >= 700);
    const famIdx = isHero
      ? (activePageId === 0 ? activeAppearance.clock_font : activeAppearance.sensor_font)
      : (isDiag ? activeAppearance.diag_font : activeAppearance.body_font);
    const prefix = FAMILY_PREFIX[famIdx] || "inter";
    let key;
    if (isHero) {
      key = `${prefix}_hero_${activeAppearance.num_weight ? "bold" : "med"}`;
    } else if (isHeading) {
      key = `${prefix}_heading`;
    } else {
      const selectedSize = activeAppearance.text_size ?? 1;
      const ts = activePageId === 0 ? Math.min(selectedSize, 1) : selectedSize;
      key = `${prefix}_body_${ts === 0 ? "sm" : (ts === 2 ? "lg" : "md")}`;
    }
    const f = pack[key];
    return f ? { key, ...f, bytes: decodeBitmapBytes(key, f.b) } : null;
  }

  function measureBitmapStr(bf, text) {
    let w = 0;
    for (const ch of String(text ?? "")) {
      let cp = ch.codePointAt(0);
      if (cp === 0x2014 || cp === 0x2212) cp = 45;
      else if (cp === 0x2022) cp = 0x00b7;
      else if (cp === 0x03bc) cp = 0x00b5;
      const g = bf.g[String(cp)] || bf.g["63"] || bf.g["32"];
      if (g) w += g[4];
    }
    return w;
  }

  function drawBitmapStr(ctx, bf, text, x, y, align, color, outline) {
    const str = String(text ?? "");
    const tw = align === "left" ? 0 : measureBitmapStr(bf, str);
    let cx = align === "center" ? Math.round(x - tw / 2) : (align === "right" ? Math.round(x - tw) : Math.round(x));
    const y0 = Math.round(y);
    const bytes = bf.bytes;
    const bpp = bf.bpp || 1;
    const isBinary = bpp === 1 || (activeAppearance && (activeAppearance.profile === 0 || activeAppearance.render_mode === 2));
    const baseColor = color || FG;
    const alphaAt = (g, c, r) => {
      if (c < 0 || c >= g[0] || r < 0 || r >= g[1]) return 0;
      if (bpp === 4) {
        const stride = (g[0] + 1) >> 1;
        const b = bytes[g[5] + r * stride + (c >> 1)];
        return (c & 1) === 0 ? ((b >> 4) & 0x0f) : (b & 0x0f);
      }
      if (bpp === 2) {
        const stride = (g[0] + 3) >> 2;
        const b = bytes[g[5] + r * stride + (c >> 2)];
        return ((b >> (6 - 2 * (c & 3))) & 0x03) * 5;
      }
      const stride = (g[0] + 7) >> 3;
      return (bytes[g[5] + r * stride + (c >> 3)] & (0x80 >> (c & 7))) !== 0 ? 15 : 0;
    };
    ctx.save();
    ctx.fillStyle = baseColor;
    for (const ch of str) {
      let cp = ch.codePointAt(0);
      if (cp === 0x2014 || cp === 0x2212) cp = 45;
      else if (cp === 0x2022) cp = 0x00b7;
      else if (cp === 0x03bc) cp = 0x00b5;
      const g = bf.g[String(cp)] || bf.g["63"] || bf.g["32"];
      if (!g) continue;
      for (let r = 0; r < g[1]; r++) {
        for (let c = 0; c < g[0]; c++) {
          const a = alphaAt(g, c, r);
          if (a === 0) continue;
          if (outline) {
            if (a < 8) continue;
            if (alphaAt(g, c - 1, r) >= 8 && alphaAt(g, c + 1, r) >= 8 &&
                alphaAt(g, c, r - 1) >= 8 && alphaAt(g, c, r + 1) >= 8) continue;
          }
          if (isBinary) {
            if (a < 8) continue;
            ctx.globalAlpha = 1;
          } else {
            ctx.globalAlpha = a / 15;
          }
          ctx.fillRect(cx + g[2] + c, y0 + g[3] + r, 1, 1);
        }
      }
      cx += g[4];
    }
    ctx.restore();
  }

  // Exact 1-bpp icon bitmaps aligned with components/cgdn1_display/ui_icons.h (MSB bit 15 = x=0)
  const ICONS = {
    // 16x16 Assistant & Infra
    checkCircle: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x1FF8, 0x2004, 0x4002, 0x4012, 0x4022, 0x4842, 0x4442, 0x4282, 0x4102, 0x4002, 0x2004, 0x1FF8, 0x0000, 0x0000] },
    wind: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x0000, 0x003C, 0x0040, 0x7F80, 0x0000, 0x0000, 0x3FFC, 0x0000, 0x0000, 0x7FC0, 0x0020, 0x001E, 0x0000, 0x0000] },
    purifier: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x1FF8, 0x1008, 0x1008, 0x17E8, 0x1008, 0x1008, 0x17E8, 0x1008, 0x1008, 0x13C8, 0x1008, 0x1FF8, 0x0000, 0x0000] },
    windowShut: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x0000, 0x3FFC, 0x2104, 0x2104, 0x2104, 0x27C4, 0x2104, 0x2104, 0x2104, 0x2104, 0x3FFC, 0x0000, 0x0000, 0x0000] },
    alert: { w: 16, h: 16, rows: [0x0000, 0x0100, 0x0280, 0x0440, 0x0930, 0x0908, 0x1104, 0x2102, 0x4104, 0x2008, 0x1010, 0x0D10, 0x0220, 0x0140, 0x0080, 0x0000] },
    thermoHot: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x0000, 0x0F04, 0x0918, 0x0920, 0x0900, 0x0906, 0x0938, 0x0900, 0x0900, 0x1080, 0x2040, 0x1080, 0x0F00, 0x0000] },
    thermoCold: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x0540, 0x0380, 0x0910, 0x0520, 0x0340, 0x3FFC, 0x0180, 0x0340, 0x0520, 0x0910, 0x0380, 0x0540, 0x0000, 0x0000] },
    dropletLg: { w: 16, h: 16, rows: [0x0000, 0x0080, 0x0140, 0x0140, 0x0220, 0x0410, 0x0410, 0x0808, 0x0808, 0x1008, 0x1208, 0x0A08, 0x09D0, 0x0620, 0x01C0, 0x0000] },
    hourglass: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x1FF8, 0x0810, 0x0810, 0x0810, 0x0420, 0x0240, 0x0180, 0x0240, 0x0420, 0x07E0, 0x0420, 0x1FF8, 0x0000, 0x0000] },
    snooze: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x001E, 0x03E4, 0x0424, 0x081E, 0x0808, 0x1008, 0x1008, 0x1008, 0x1008, 0x1008, 0x3FFC, 0x0000, 0x03C0, 0x0000] },
    download: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x0100, 0x0100, 0x0100, 0x0100, 0x1110, 0x0920, 0x0540, 0x0380, 0x2104, 0x2004, 0x2004, 0x3FFC, 0x0000, 0x0000] },
    drive: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x0000, 0x3FFC, 0x2004, 0x27E4, 0x2004, 0x2004, 0x3FFC, 0x2004, 0x2CF4, 0x2004, 0x3FFC, 0x0000, 0x0000, 0x0000] },
    backup: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x0080, 0x01C0, 0x02A0, 0x3E80, 0x2200, 0x21FC, 0x2004, 0x2004, 0x27E4, 0x2004, 0x2004, 0x3FFC, 0x0000, 0x0000] },
    network: { w: 16, h: 16, rows: [0x0000, 0x0000, 0x03C0, 0x0240, 0x0240, 0x03C0, 0x0100, 0x0100, 0x1FF8, 0x1008, 0x1008, 0x7C3E, 0x4422, 0x7C3E, 0x0000, 0x0000] },
    // 16x16 V0.5.1 status icons
    waiting: { w: 16, h: 16, rows: [0x07E0, 0x1818, 0x2004, 0x4182, 0x4182, 0x8181, 0x8181, 0x81F1, 0x81F1, 0x8001, 0x8001, 0x4002, 0x4002, 0x2004, 0x1818, 0x07E0] },
    unknown: { w: 16, h: 16, rows: [0x07E0, 0x1818, 0x2004, 0x43C2, 0x4662, 0x8661, 0x8061, 0x81C1, 0x8181, 0x8181, 0x8001, 0x4182, 0x4182, 0x2004, 0x1818, 0x07E0] },
    standby: { w: 16, h: 16, rows: [0x03C0, 0x0F00, 0x1C00, 0x383E, 0x3004, 0x6008, 0x6010, 0x603E, 0x6000, 0x6000, 0x3004, 0x381C, 0x1FF8, 0x0FF0, 0x03C0, 0x0000] },
    failure: { w: 16, h: 16, rows: [0x07E0, 0x1818, 0x2004, 0x4002, 0x4662, 0x83C1, 0x8181, 0x8181, 0x83C1, 0x8661, 0x8001, 0x4002, 0x4002, 0x2004, 0x1818, 0x07E0] },
    // 12x12 Metric & Weather
    thermoSm: { w: 12, h: 12, rows: [0x0000, 0x0F00, 0x0900, 0x0900, 0x0D00, 0x0D00, 0x0D00, 0x0D00, 0x1480, 0x2440, 0x1F80, 0x0000] },
    dropletSm: { w: 12, h: 12, rows: [0x0000, 0x0200, 0x0500, 0x0900, 0x0880, 0x1080, 0x1040, 0x2840, 0x2840, 0x1780, 0x0F00, 0x0000] },
    co2Sm: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x1F80, 0x2040, 0x2040, 0x4F20, 0x2020, 0x2440, 0x2080, 0x1F80, 0x0000, 0x0000] },
    pmSm: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x3000, 0x3180, 0x0180, 0x0000, 0x0600, 0x0600, 0x0060, 0x3000, 0x0000, 0x0000] },
    batterySm: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0000, 0x7F80, 0x40E0, 0x5EA0, 0x5EA0, 0x40E0, 0x7F80, 0x0000, 0x0000, 0x0000] },
    trendUp: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0000, 0x0FC0, 0x0140, 0x0140, 0x0240, 0x0440, 0x0400, 0x7800, 0x0000, 0x0000] },
    trendDown: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x7800, 0x0400, 0x0440, 0x0240, 0x0140, 0x0140, 0x0FC0, 0x0000, 0x0000, 0x0000] },
    trendFlat: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x7FE0, 0x0000, 0x7FE0, 0x0000, 0x0000, 0x0000, 0x0000] },
    sun: { w: 12, h: 12, rows: [0x0000, 0x0600, 0x2040, 0x0000, 0x0F00, 0x48A0, 0x50A0, 0x0900, 0x0F00, 0x2040, 0x0600, 0x0000] },
    partlyCloudy: { w: 12, h: 12, rows: [0x0000, 0x1200, 0x1C00, 0x2200, 0x4200, 0x0000, 0x0780, 0x0840, 0x1020, 0x1FE0, 0x0000, 0x0000] },
    partlyCloudyNight: { w: 12, h: 12, rows: [0x1800, 0x3000, 0x6000, 0x6000, 0x3400, 0x1980, 0x3040, 0x6020, 0x4020, 0x7FC0, 0x0000, 0x0000] },
    cloud: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0000, 0x0380, 0x0240, 0x1C20, 0x2020, 0x4020, 0x7FE0, 0x1F80, 0x0000, 0x0000] },
    rain: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0380, 0x0240, 0x3C20, 0x4020, 0x7FE0, 0x0000, 0x1240, 0x2280, 0x2480, 0x0000] },
    haze: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0000, 0x7800, 0x07E0, 0x0000, 0x7FE0, 0x0000, 0x03E0, 0x3C00, 0x0000, 0x0000] },
    moon: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0E40, 0x14E0, 0x2840, 0x2800, 0x2800, 0x28C0, 0x2740, 0x1080, 0x0F80, 0x0000] },
  };

  function weatherIconForWmo(wmo, isNight) {
    if (wmo == null || wmo < 0 || wmo === 0) return isNight ? ICONS.moon : ICONS.sun;
    if (wmo === 1 || wmo === 2) return isNight ? ICONS.partlyCloudyNight : ICONS.partlyCloudy;
    if (wmo === 3) return ICONS.cloud;
    if (wmo === 45 || wmo === 48) return ICONS.haze;
    return ICONS.rain;
  }

  function clear(ctx) {
    ctx.fillStyle = BG;
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = FG;
    ctx.textBaseline = "top";
  }

  function drawIcon(ctx, icon, x0, y0, color) {
    if (!icon) return;
    ctx.fillStyle = color || FG;
    const bold = activeAppearance?.icon_style === 1;
    for (let r = 0; r < icon.h; r++) {
      const bits = icon.rows[r];
      for (let c = 0; c < icon.w; c++) {
        if (bits & (0x8000 >> c)) {
          ctx.fillRect(x0 + c, y0 + r, 1, 1);
          if (bold && c + 1 < icon.w && !(bits & (0x8000 >> (c + 1))) && (c === 0 || !(bits & (0x8000 >> (c - 1))))) {
            ctx.fillRect(x0 + c + 1, y0 + r, 1, 1);
          }
        }
      }
    }
  }

  // Same 5x7 capitals as components/cgdn1_display/provider_tag.h.
  const TAG_GLYPHS = {
    O: [14,17,17,17,17,17,14], P: [30,17,17,30,16,16,16], E: [31,16,16,30,16,16,31], N: [17,25,25,21,19,19,17],
    M: [17,27,21,21,17,17,17], T: [31,4,4,4,4,4,4], C: [14,17,16,16,16,17,14], A: [14,17,17,31,17,17,17],
    S: [15,16,16,14,1,1,30], "-": [0,0,0,14,0,0,0], "/": [1,1,2,4,8,16,16],
  };
  const tagWidth = text => text.length * 6 - 1;
  function drawProviderTag(ctx, text, x, y, color) {
    ctx.fillStyle = color || DIM;
    [...text].forEach((ch, i) => TAG_GLYPHS[ch]?.forEach((bits, row) => {
      for (let col = 0; col < 5; col++) if (bits & (16 >> col)) ctx.fillRect(x + i * 6 + col, y + row, 1, 1);
    }));
  }

  function drawBar(ctx, x, y, w, h, pct) {
    ctx.strokeStyle = FG;
    ctx.lineWidth = 1;
    ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
    const clamped = Math.max(0, Math.min(100, Math.round(pct || 0)));
    const fw = Math.round(((w - 4) * clamped) / 100);
    ctx.fillStyle = FG;
    if (fw > 0) ctx.fillRect(x + 2, y + 2, fw, h - 4);
  }

  function setFont(ctx, size, weight) {
    const fam = activeAppearance?.customFontFamily
      ? `"${activeAppearance.customFontFamily}", system-ui, sans-serif`
      : `"Segoe UI", system-ui, sans-serif`;
    ctx.font = `${weight || 600} ${size}px ${fam}`;
  }

  function fitBitmap(bf, text, maxW) {
    const str = String(text ?? "");
    if (!maxW || measureBitmapStr(bf, str) <= maxW) return str;
    const ell = "..";
    let lo = 0, hi = str.length;
    while (lo < hi) {
      const mid = Math.ceil((lo + hi) / 2);
      if (measureBitmapStr(bf, str.slice(0, mid) + ell) <= maxW) lo = mid;
      else hi = mid - 1;
    }
    return str.slice(0, lo) + ell;
  }

  function fitText(ctx, text, maxW) {
    const str = String(text ?? "");
    if (ctx.measureText(str).width <= maxW) return str;
    const ell = "...";
    let lo = 0;
    let hi = str.length;
    while (lo < hi) {
      const mid = Math.ceil((lo + hi) / 2);
      if (ctx.measureText(str.slice(0, mid) + ell).width <= maxW) lo = mid;
      else hi = mid - 1;
    }
    return str.slice(0, lo) + ell;
  }

  function drawText(ctx, text, x, y, align, size, weight, color, maxW) {
    const bf = pickBitmapFont(size, weight);
    if (bf) {
      const out = maxW ? fitBitmap(bf, text, maxW) : String(text ?? "");
      const outline = size >= 28 && activeAppearance?.num_style === 1;
      drawBitmapStr(ctx, bf, out, x, y, align || "left", color || FG, outline);
      return;
    }
    setFont(ctx, size, weight);
    ctx.fillStyle = color || FG;
    ctx.textAlign = align || "left";
    const out = maxW ? fitText(ctx, text, maxW) : String(text ?? "");
    ctx.fillText(out, x, y);
  }

  function drawHeader(ctx, left, right, y) {
    drawText(ctx, left, MARGIN, y ?? 14, "left", 11, 700, DIM);
    if (right) drawText(ctx, right, W - MARGIN, y ?? 14, "right", 11, 700, FG);
  }

  function drawPageDots(ctx, activeIdx, total) {
    const mode = activeAppearance?.indicator ?? 4;
    const count = Math.max(1, Math.min(total || 1, 17));
    if (mode === 0 || count <= 1) return;
    let eff = mode;
    if (mode === 4) eff = count <= 12 ? 1 : 2;
    else if (mode === 5) eff = count <= 8 ? 1 : (count <= 12 ? 2 : 3);
    if (eff === 3) {
      drawText(ctx, `${Math.min(activeIdx + 1, count)}/${count}`, W - MARGIN, H - 14, "right", 10, 600, DIM);
      return;
    }
    const compact = eff === 2 || count > 13;
    const step = compact ? 5 : 7;
    const startX = Math.max(6, Math.round((W - (count - 1) * step) / 2));
    for (let i = 0; i < count; i++) {
      ctx.fillStyle = i === activeIdx ? FG : DIM;
      if (i === activeIdx) ctx.fillRect(startX + i * step - 1, 121, 3, 3);
      else if (compact) ctx.fillRect(startX + i * step, 122, 1, 1);
      else ctx.fillRect(startX + i * step, 122, 2, 1);
    }
  }

  function fmtRateBps(bps) {
    if (bps >= 1000000) return `${(bps / 1000000).toFixed(1)}M`;
    if (bps >= 1000) return `${Math.round(bps / 1000)}K`;
    return `${Math.round(bps || 0)}B`;
  }

  function fmtAgeShort(sec) {
    if (sec >= 86400) return `${Math.floor(sec / 86400)}d`;
    if (sec >= 3600) return `${Math.floor(sec / 3600)}h`;
    if (sec >= 60) return `${Math.floor(sec / 60)}m`;
    return `${Math.max(0, Math.floor(sec))}s`;
  }

  function renderClock(ctx, state) {
    const c = state.clock || { style: 0, fields: 31, row: 0, battery: 0, format24: false };
    const now = new Date();
    const h24 = now.getHours();
    const min = String(now.getMinutes()).padStart(2, "0");
    const fc = state.clockForecastFresh === false ? null : state.forecast;
    const index = Math.floor((now.getTime() / 1000 - fc?.base) / 3600);
    const slot = index >= 0 && index < 24 ? fc?.hourly?.slice(index * 9, index * 9 + 9) : "";
    const isNight = slot?.[5] === "0" || slot?.[5] === "1" ? slot[5] === "0" : h24 < 6 || h24 >= 19;
    const day = String(now.getDate()).padStart(2, "0");
    const month = now.toLocaleDateString("en-GB", { month: "short" }).slice(0, 3);
    const weekday = now.toLocaleDateString("en-GB", { weekday: "short" });
    const dates = [`${weekday}, ${day} ${month}`, `${day} ${month}`, `${day}/${String(now.getMonth() + 1).padStart(2, "0")}`];
    const w = state.clockWeatherFresh === false ? null : state.weather;
    const aqi = state.clockAqiFresh === false ? null : state.aqi;
    const indoor = state.clockIndoorFresh === false ? null : state.indoor;
    const hasOut = Number.isFinite(w?.temp_c) && w.temp_c >= -40 && w.temp_c <= 60;
    const showDate = Boolean(c.fields & 1);
    const showOutTemp = Boolean(c.fields & 8) && hasOut;
    const showWeatherIcon = Boolean(c.fields & 16) && hasOut && Number.isInteger(w.wmo) && w.wmo >= 0 && w.wmo <= 99;
    const inset = 8;
    const contentWidth = W - 2 * inset;
    const weatherInset = 6;
    const measure = (text, size, weight) => {
      const font = pickBitmapFont(size, weight);
      if (font) return measureBitmapStr(font, text);
      setFont(ctx, size, weight);
      const bounds = ctx.measureText(text);
      return Math.ceil(Math.max(bounds.width, bounds.actualBoundingBoxRight));
    };
    const ink = (text, size) => {
      const font = pickBitmapFont(size, 700);
      if (!font) {
        setFont(ctx, size, 700);
        ctx.textAlign = "left";
        const bounds = ctx.measureText(text);
        return { left: Math.floor(-bounds.actualBoundingBoxLeft), right: Math.ceil(bounds.actualBoundingBoxRight) };
      }
      let cursor = 0, left = Infinity, right = 0;
      for (const ch of text) {
        const glyph = font.g[ch.codePointAt(0)] || font.g[63];
        if (!glyph) continue;
        if (glyph[0]) {
          left = Math.min(left, cursor + glyph[2]);
          right = Math.max(right, cursor + glyph[2] + glyph[0]);
        }
        cursor += glyph[4];
      }
      return { left: Number.isFinite(left) ? left : 0, right };
    };
    const showBat = c.battery === 1;
    const inRange = (value, min, max) => Number.isFinite(value) && value >= min && value <= max;
    const showT = Boolean(c.fields & 2) && inRange(indoor?.temp, -40, 85);
    const showH = Boolean(c.fields & 4) && inRange(indoor?.rh, 0, 100);
    const minimal = c.style === 2 && !(c.fields & 25) && !showT && !showH && c.row === 3 && !showBat;
    const statusWidth = { OK: 12, MOD: 18, HIGH: 18, ALERT: 24 }[state.recommendation?.severity];
    if (statusWidth && !minimal) {
      ctx.fillStyle = DIM;
      ctx.fillRect((W - statusWidth) / 2, 5, statusWidth, 3);
    }

    const label = showOutTemp ? `Out ${Math.round(w.temp_c)}°` : "";
    const iconWidth = showWeatherIcon ? (showOutTemp ? 14 : 12) : 0;
    const weatherWidth = iconWidth + (showOutTemp ? measure(label, 11, 600) : 0);
    const dateWidth = W - 2 * weatherInset - (weatherWidth ? weatherWidth + 6 : 0);
    const date = showDate && dates.find(text => measure(text, 11, 500) <= dateWidth);
    if (date) drawText(ctx, date, weatherWidth ? weatherInset : W / 2, 16, weatherWidth ? "left" : "center", 11, 500, FG);
    const weatherX = date ? W - weatherInset - weatherWidth : Math.floor((W - weatherWidth) / 2);
    if (showWeatherIcon) drawIcon(ctx, weatherIconForWmo(w.wmo, isNight), weatherX, 16, FG);
    if (showOutTemp) drawText(ctx, label, weatherX + iconWidth, 16, "left", 11, 600, FG);

    const period = c.format24 ? "" : (h24 >= 12 ? "PM" : "AM");
    const hours = c.format24 ? String(h24).padStart(2, "0") : String(h24 % 12 || 12);
    const time = `${hours}:${min}`;
    const width = ({ left, right }) => right - left;
    const gap = 5;
    const suffix = period ? gap + Math.max(width(ink("AM", 11)), width(ink("PM", 11))) : 0;
    const scale = Math.min(100, Math.floor((contentWidth - suffix) * 100 / Math.max(1, width(ink("88:88", 36)) + 2))) / 100;
    const timeBounds = ink(time, 36);
    const left = Math.floor(timeBounds.left * scale);
    const timeWidth = Math.floor((timeBounds.right - 1) * scale) + 1 - left;
    const periodBounds = period ? ink(period, 11) : null;
    const x = Math.floor((W - timeWidth - (period ? gap + width(periodBounds) : 0)) / 2);
    const y = minimal ? 44 : 36;
    if (state.clockSummary?.show_time !== false) {
      ctx.save();
      ctx.translate(x - left, y);
      ctx.scale(scale, 1);
      drawText(ctx, time, 0, 0, "left", 36, 700, FG);
      ctx.restore();
      const baselineGap = (pickBitmapFont(36, 700)?.a ?? 29) - (pickBitmapFont(11, 700)?.a ?? 9);
      if (period) drawText(ctx, period, x + timeWidth + gap - periodBounds.left, y + baselineGap, "left", 11, 700, FG);
    }

    const chunks = [];
    if (showT) chunks.push({ icon: ICONS.thermoSm, text: `${indoor.temp.toFixed(1)}°` });
    if (showH) chunks.push({ icon: ICONS.dropletSm, text: `${Math.round(indoor.rh)}%` });
    if (showBat) {
      const x = W - inset - 13 - measure("84%", 12, 600);
      drawIcon(ctx, ICONS.batterySm, x, 4, FG);
      drawText(ctx, "84%", x + 13, 4, "left", 12, 600, FG);
    }
    if (chunks.length) {
      const widths = chunks.map(k => 13 + measure(k.text, 12, 600));
      const gap = 12;
      const totalW = widths.reduce((a, b) => a + b, 0) + gap * (chunks.length - 1);
      let cx = Math.max(inset, Math.floor((W - totalW) / 2));
      chunks.forEach((k, idx) => {
        const rowY = 84;
        drawIcon(ctx, k.icon, cx, rowY + 1, FG);
        drawText(ctx, k.text, cx + 13, rowY, "left", 12, 600, FG);
        cx += widths[idx] + gap;
      });
    }

    const weatherCredit = showOutTemp || showWeatherIcon;
    let footer = "";
    const co2 = indoor?.co2;
    const inPm = indoor?.pm25;
    const outPm = aqi?.pm25;
    const hasCo2 = inRange(co2, 0, 40000);
    const hasInPm = inRange(inPm, 0, 1000);
    const hasOutPm = inRange(outPm, 0, 1000);
    const choice = state.clockSummary?.footer || 0;
    const airCredit = !choice && ((c.row === 0 && hasOutPm) || (c.row === 2 && inRange(aqi?.us_aqi, 0, 500)));
    // As on the device: an empty bottom row holds the credit, otherwise a tag sits top-left.
    if (!(c.row === 3 && !choice) && weatherCredit) drawProviderTag(ctx, "OPEN-METEO", 4, 4);
    else if (!weatherCredit && airCredit) drawProviderTag(ctx, "CAMS/OPEN-METEO", 4, 4);
    if (choice >= 1 && choice <= 3) {
      const name = ["PM1.0", "PM2.5", "PM10"][choice - 1];
      const value = indoor?.[["pm1", "pm25", "pm10"][choice - 1]];
      footer = inRange(value, 0, 1000) ? `${name} ${Math.round(value)} ug/m3` : name + " unavailable";
    } else if (choice === 4) footer = "Air: " + (state.recommendation?.severity || "WAIT");
    else if (choice === 5) footer = "Power source unavailable";
    else if (choice === 6) footer = state.nextReminder || "Reminder unavailable";
    else if (choice === 7) {
      const sessions = state.productivity?.sessions;
      const index = [4, 0, 1, 2].find(i => [1, 2, 5].includes(sessions?.[i]?.[0]));
      if (index !== undefined) {
        const row = sessions[index];
        const name = index === 4 ? ["Focus", "Short break", "Long break"][state.productivity.phase] : "Timer";
        footer = `${name} ${["Idle","Running","Paused","Complete","Cancelled","Ready"][row[0]]} ${Math.max(0,row[2]-row[1])} s`;
      } else footer = sessions ? "No active session" : "Sessions unavailable";
    } else if (choice === 8) return indoor != null;
    else if (c.row === 0) {
      if (hasInPm && hasOutPm) {
        drawText(ctx, "PM2.5 In", 44, 100, "center", 11, 500, DIM);
        drawText(ctx, "Out CAMS", 116, 100, "center", 11, 500, DIM);
        drawText(ctx, String(Math.round(inPm)), 44, 112, "center", 11, 500, FG);
        drawText(ctx, String(Math.round(outPm)), 116, 112, "center", 11, 500, FG);
      } else if (hasInPm) {
        const pm = `PM2.5 ${Math.round(inPm)}`;
        footer = hasCo2 ? `CO2 ${Math.round(co2)}   ${pm}` : pm;
        if (measure(footer, 11, 500) > contentWidth) footer = pm;
      } else if (hasOutPm) {
        footer = `PM2.5 CAMS ${Math.round(outPm)}`;
      } else if (hasCo2) {
        footer = `CO2 ${Math.round(co2)} ppm`;
      }
    }
    else if (c.row === 1 && hasCo2) footer = `CO2 ${Math.round(co2)} ppm`;
    else if (c.row === 2 && inRange(aqi?.us_aqi, 0, 500)) footer = `US AQI CAMS ${Math.round(aqi.us_aqi)}`;
    else if (c.row === 3 && (showWeatherIcon || showOutTemp)) footer = "Open-Meteo";
    if (footer) drawText(ctx, footer, W / 2, 108, "center", 11, 500, DIM, contentWidth);
    return indoor != null;
  }

  function renderAssistant(ctx, state) {
    const rec = state.recommendation;
    const indoor = state.indoor;
    const sev = rec?.severity || (indoor ? "OK" : "HIGH");
    drawHeader(ctx, "ASSISTANT", sev);
    const headline = rec?.action || (indoor ? "Air looks good" : "Ventilate room");
    const detail = rec?.reason || (indoor ? "Readings normal" : "Example: CO2 1080 ppm");
    const icon = rec?.snoozed ? ICONS.snooze
      : sev === "ALERT" ? ICONS.alert
      : sev === "HIGH" || sev === "MOD" ? ICONS.wind
      : ICONS.checkCircle;
    drawIcon(ctx, icon, 6, 36, FG);
    drawText(ctx, headline, 26, 37, "left", 13, 700, FG, 128);
    const metric = indoor?.co2 != null && (sev === "HIGH" || sev === "ALERT")
      ? `CO2 ${Math.round(indoor.co2)} ppm`
      : indoor?.pm25 != null ? `PM2.5 ${Math.round(indoor.pm25)} µg/m³` : "CO2 1080 ppm";
    setFont(ctx, 13, 600);
    const mw = ctx.measureText(metric).width;
    const mx = Math.max(6, Math.round((W - mw - 15) / 2));
    drawText(ctx, metric, mx, 62, "left", 13, 600, FG);
    drawIcon(ctx, sev === "OK" ? ICONS.trendFlat : ICONS.trendUp, mx + mw + 3, 63, FG);
    drawText(ctx, detail, W / 2, 85, "center", 11, 400, DIM, W - 12);
    const outdoorAdvice = state.aqi && (rec?.code === "VENT_OPPORTUNITY" || /window|ventilat/i.test(rec?.action || ""));
    if (["MOD", "HIGH", "ALERT"].includes(sev)) {
      drawText(ctx, rec?.snoozed ? "Snoozed" : "Tap right: snooze", W / 2, 106, "center", 11, 500, DIM);
      if (outdoorAdvice) drawProviderTag(ctx, "CAMS/OPEN-METEO", W - 4 - tagWidth("CAMS/OPEN-METEO"), 27);
    } else if (outdoorAdvice) {
      drawText(ctx, "CAMS/Open-Meteo", W / 2, 104, "center", 11, 500, DIM);
    }
    return Boolean(indoor || rec);
  }

  function renderSensor(ctx, pageId, state) {
    const names = ["PM1.0", "PM2.5", "PM10", "CO2", "Temperature", "Humidity"];
    const units = ["µg/m³", "µg/m³", "µg/m³", "ppm", "°C", "Percent"];
    const sampleFallback = [14, 28, 36, 980, 23.6, 49];
    const idx = pageId - 2;
    const layout = state.sensorLayouts?.[idx] ?? 0;
    const liveVal = state.sensorValues?.[idx];
    const isLive = liveVal != null && Number.isFinite(liveVal);
    const val = isLive ? liveVal : sampleFallback[idx];
    const numStr = idx >= 4 ? Number(val).toFixed(1) : String(Math.round(val));
    const target = state.sensorTargets?.[idx];

    if (layout === 3) {
      drawText(ctx, numStr, W / 2, 30, "center", 38, 700, FG, 152);
      drawText(ctx, `${names[idx]} (${units[idx]})`, W / 2, 84, "center", 12, 600, DIM, 152);
      return isLive;
    }
    if (layout === 0) {
      drawText(ctx, names[idx].toUpperCase(), W / 2, 13, "center", 12, 700, DIM, 152);
      drawText(ctx, numStr, W / 2, 38, "center", 36, 700, FG, 152);
      drawText(ctx, units[idx], W / 2, 84, "center", 12, 500, DIM, 152);
      const pct = idx === 3 ? Math.min(100, Math.max(5, ((val - 400) / 1600) * 100))
        : idx === 4 ? Math.min(100, Math.max(5, ((val - 10) / 30) * 100))
        : idx === 5 ? Math.min(100, Math.max(5, val))
        : Math.min(100, Math.max(5, (val / 75) * 100));
      drawBar(ctx, 20, 104, 120, 6, pct);
      return isLive;
    }
    const detailed = layout === 2;
    drawText(ctx, names[idx], W / 2, detailed ? 11 : 16, "center", 13, 600, FG, 152);
    drawText(ctx, numStr, W / 2, detailed ? 28 : 38, "center", 36, 700, FG, 152);
    drawText(ctx, units[idx], W / 2, detailed ? 74 : 86, "center", 12, 500, DIM, 152);
    if (detailed && target && target[1] !== "") {
      const lbl = idx < 4 ? `Show > ${target[1]} · Hide < ${Number(target[1]) - Number(target[2] || 0)}` : `Target ${target[0]} to ${target[1]} ${units[idx]}`;
      drawText(ctx, lbl, W / 2, 95, "center", 11, 500, DIM, 152);
    }
    return isLive;
  }

  function renderInfo(ctx, state) {
    drawText(ctx, "SYSTEM INFO", W / 2, 8, "center", 12, 700, FG);
    const fw = state.fw || "0.4.0";
    const rows = [
      [`CGDN1 v${fw}`, "IDF 5.5"],
      ["ESPHome 2026.10", state.online ? "MQTT OK" : "Offline"],
      ["192.0.2.50", "-58 dBm"],
      ["4.18 V  100%", "USB"],
      ["NVS avail 120", "E:0 W:0"],
      ["Uptime", "14h 22m"],
    ];
    rows.forEach(([l, r], idx) => {
      const y = 26 + idx * 15;
      drawText(ctx, l, 6, y, "left", 11, 500, idx === 0 ? FG : DIM, 94);
      drawText(ctx, r, W - 6, y, "right", 11, 500, FG, 54);
    });
    return false;
  }

  function renderForecast(ctx, state) {
    drawText(ctx, "FORECAST", W / 2, 11, "center", 12, 700, FG);
    const fc = state.forecast;
    const w = state.weather;
    const nowSec = state.now || Math.floor(Date.now() / 1000);
    const isNight = new Date().getHours() < 6 || new Date().getHours() >= 19;
    let rows = [];
    if (fc?.hourly) {
      for (let i = 0; i < 24 && rows.length < 4; i++) {
        const ts = fc.base + i * 3600;
        if (ts <= nowSec) continue;
        const slot = fc.hourly.slice(i * 9, i * 9 + 9);
        if (slot === "---------") continue;
        const d = new Date(ts * 1000);
        rows.push({
          time: `${String(d.getHours()).padStart(2, "0")}:00`,
          temp: Number(slot.slice(0, 3)) - 40,
          wmo: Number(slot.slice(3, 5)),
          night: slot[5] === "0",
          rain: slot.slice(6) === "---" ? null : Number(slot.slice(6)),
        });
      }
    }
    const isLive = rows.length > 0;
    if (!isLive) {
      rows = [
        { time: "14:00", temp: 22, wmo: 1, night: false, rain: 10 },
        { time: "15:00", temp: 23, wmo: 2, night: false, rain: 20 },
        { time: "16:00", temp: 21, wmo: 61, night: false, rain: 65 },
        { time: "17:00", temp: 19, wmo: 3, night: false, rain: 30 },
      ];
    }
    const cur = w?.temp_c != null ? Math.round(w.temp_c) : 21;
    const hi = fc?.hi ?? 23;
    const lo = fc?.lo ?? 14;
    const sum = `${cur}°  H${hi}° L${lo}°`;
    setFont(ctx, 11, 600);
    const sw = ctx.measureText(sum).width;
    const sx = Math.round((W - sw - 16) / 2);
    drawIcon(ctx, weatherIconForWmo(w?.wmo ?? 2, isNight), sx, 29, FG);
    drawText(ctx, sum, sx + 16, 29, "left", 11, 600, FG);
    rows.forEach((r, idx) => {
      const y = 45 + idx * 15;
      drawText(ctx, r.time, 8, y, "left", 11, 500, FG);
      drawIcon(ctx, weatherIconForWmo(r.wmo, r.night), 60, y, FG);
      drawText(ctx, `${r.temp}°`, 107, y, "right", 11, 600, FG);
      if (r.rain != null) drawText(ctx, `${r.rain}%`, 151, y, "right", 11, 500, DIM);
    });
    drawText(ctx, "Open-Meteo.com", W / 2, 105, "center", 11, 500, DIM);
    return isLive;
  }

  function renderDownloads(ctx, state) {
    const tx = state.transmission;
    const isLive = Boolean(tx);
    const d = tx || { avail: true, active: 1, queued: 1, down_bps: 1250000, up_bps: 57000, progress: 42, failed: 0 };
    const tag = !d.avail ? "ERR" : d.failed > 0 ? "FAIL" : d.active > 0 ? "ACTIVE" : "IDLE";
    drawHeader(ctx, "DOWNLOADS", tag);
    drawIcon(ctx, (!d.avail || d.failed > 0) ? ICONS.failure : ICONS.download, 4, 36, FG);
    if (!d.avail) {
      drawText(ctx, d.err === "auth_failed" ? "RPC auth failed" : "RPC unavailable", 24, 36, "left", 13, 700, FG, 132);
      drawText(ctx, "Check Transmission", W / 2, 64, "center", 11, 500, DIM);
    } else if (d.failed > 0 && d.active === 0) {
      drawText(ctx, d.queued > 0 ? `${d.failed} fail, ${d.queued} q` : `${d.failed} failed`, 24, 36, "left", 13, 700, FG, 132);
      const sfx = d.failed > 1 ? ` (+${d.failed - 1})` : "";
      drawText(ctx, d.fname ? `${d.fname}${sfx}` : "Check dashboard", W / 2, 62, "center", 11, 500, FG, 152);
      drawText(ctx, d.ferr === "local" ? "Local error" : d.ferr === "tracker" ? "Tracker error" : "Needs attention", W / 2, 86, "center", 11, 500, DIM, 152);
    } else if (d.failed > 0 && d.active > 0) {
      drawText(ctx, `${d.active} act, ${d.failed} fail`, 24, 36, "left", 13, 700, FG, 132);
      if (d.progress != null) {
        drawBar(ctx, 4, 58, 152, 6, d.progress);
        drawText(ctx, `${d.progress}%  Dn ${fmtRateBps(d.down_bps)}/s`, W / 2, 70, "center", 11, 500, FG, 152);
      } else {
        drawText(ctx, `Dn ${fmtRateBps(d.down_bps)}/s  Up ${fmtRateBps(d.up_bps)}/s`, W / 2, 62, "center", 11, 500, FG, 152);
      }
      const pfx = d.ferr === "local" ? "Loc: " : d.ferr === "tracker" ? "Trk: " : "Fail: ";
      const sfx = d.failed > 1 ? ` (+${d.failed - 1})` : "";
      const l3 = d.fname ? `${pfx}${d.fname}${sfx}` : (d.ferr === "local" ? "Local error" : d.ferr === "tracker" ? "Tracker error" : `${d.failed} failed task(s)`);
      drawText(ctx, l3, W / 2, 92, "center", 11, 500, DIM, 152);
    } else if (d.active > 0) {
      const l1 = d.queued > 0 ? `${d.active} active (${d.queued} queued)` : `${d.active} active`;
      drawText(ctx, l1, 24, 36, "left", 13, 700, FG, 132);
      if (d.progress != null) {
        drawBar(ctx, 4, 60, 152, 7, d.progress);
        drawText(ctx, `${d.progress}%  Dn ${fmtRateBps(d.down_bps)}/s  Up ${fmtRateBps(d.up_bps)}/s`, W / 2, 74, "center", 11, 500, FG, 152);
      } else {
        drawText(ctx, `Dn ${fmtRateBps(d.down_bps)}/s  Up ${fmtRateBps(d.up_bps)}/s`, W / 2, 64, "center", 11, 500, FG, 152);
      }
    } else {
      drawText(ctx, d.queued > 0 ? `${d.queued} queued` : "No downloads", 24, 36, "left", 13, 700, FG, 132);
      if (d.up_bps >= 1000) drawText(ctx, `Seeding ${fmtRateBps(d.up_bps)}/s`, W / 2, 64, "center", 11, 500, DIM);
    }
    return isLive;
  }

  function renderNas(ctx, state) {
    const nas = state.nas;
    const isLive = Boolean(nas);
    const d = nas || { mounted: true, disk_ok: true, power: "standby", smart: "passed", used_pct: 14, avail_gb: 1502, last_smart_ts: (state.now || 0) - 1200 };
    const crit = !d.mounted || !d.disk_ok || d.smart === "failed" || (d.used_pct != null && d.used_pct >= 95);
    const warn = !crit && d.used_pct != null && d.used_pct >= 85;
    const tag = crit ? "ALERT" : warn ? "WARN" : d.power === "standby" ? "STANDBY" : "OK";
    drawHeader(ctx, "NAS STORAGE", tag);
    drawIcon(ctx, ICONS.drive, 4, 36, FG);
    if (!d.mounted) {
      drawText(ctx, "Not mounted", 24, 36, "left", 13, 700, FG);
      drawText(ctx, "USB storage missing", W / 2, 66, "center", 11, 500, DIM);
    } else if (!d.disk_ok) {
      drawText(ctx, "Disk mismatch", 24, 36, "left", 13, 700, FG);
      drawText(ctx, "Unexpected USB drive", W / 2, 66, "center", 11, 500, DIM);
    } else {
      drawText(ctx, d.power === "standby" ? "Mounted · Standby" : d.power === "active" ? "Mounted · Active" : "Mounted", 24, 36, "left", 13, 700, FG, 132);
      if (d.used_pct != null) {
        drawBar(ctx, 4, 60, 152, 7, d.used_pct);
        drawText(ctx, `${d.used_pct}% ${d.power === "standby" ? "cached" : "used"} · ${d.avail_gb}G free`, W / 2, 73, "center", 11, 500, FG, 152);
      }
      const sm = d.smart === "passed" ? "SMART OK" : d.smart === "failed" ? "SMART FAIL" : "SMART --";
      const age = d.last_smart_ts && state.now ? ` · ${fmtAgeShort(state.now - d.last_smart_ts)} ago` : "";
      drawText(ctx, `${sm}${age}`, W / 2, 95, "center", 11, 500, DIM, 152);
    }
    return isLive;
  }

  function renderBackup(ctx, state) {
    const bkp = state.backup;
    const isLive = Boolean(bkp);
    const d = bkp || { state: "unknown", next_ts: (state.now || Math.floor(Date.now() / 1000)) + 259200 };
    const tagMap = { completed: "OK", failed: "FAIL", running: "RUN", overdue: "OVERDUE", unknown: "WAIT" };
    drawHeader(ctx, "BACKUPS", tagMap[d.state] || "WAIT");
    drawIcon(ctx, ICONS.backup, 4, 36, FG);
    const nowSec = state.now || Math.floor(Date.now() / 1000);
    if (d.state === "unknown") {
      drawText(ctx, "No run recorded", 24, 36, "left", 13, 700, FG, 132);
      drawText(ctx, d.next_ts > nowSec ? `Next run in ${fmtAgeShort(d.next_ts - nowSec)}` : "Sun 03:30 · 60d keep", W / 2, 62, "center", 11, 500, DIM);
    } else {
      const l1 = d.state === "running" ? "Backup running"
        : d.state === "overdue" ? "Backup overdue"
        : d.state === "failed" ? `Failed (${d.r_ok ?? 0}/${d.r_total ?? 4} OK)`
        : d.r_ok != null ? `${d.r_ok}/${d.r_total} routers OK` : "Completed";
      drawText(ctx, l1, 24, 36, "left", 13, 700, FG, 132);
      const ref = d.last_success_ts || d.last_attempt_ts;
      const l2 = ref ? `Last: ${fmtAgeShort(nowSec - ref)} ago${d.duration_s != null ? ` (${d.duration_s}s)` : ""}` : "No prior timestamp";
      drawText(ctx, l2, W / 2, 62, "center", 11, 500, DIM, 152);
      if (d.routers) {
        const tok = n => {
          const m = d.routers.match(new RegExp(`r${n}:(ok|fail|skip|run)`));
          return m ? m[1].toUpperCase() : "--";
        };
        drawText(ctx, `R1 ${tok(1).padEnd(4)}  R2 ${tok(2).padEnd(4)}`, W / 2, 82, "center", 11, 600, FG);
        drawText(ctx, `R3 ${tok(3).padEnd(4)}  R4 ${tok(4).padEnd(4)}`, W / 2, 99, "center", 11, 600, FG);
      }
    }
    return isLive;
  }

  function renderNetwork(ctx, state) {
    const net = state.network;
    const rtr = state.routers;
    const isLive = Boolean(net || rtr);
    const n = net || { gw: "ok", inet: "ok", dns: "ok", ts_online: true, load: 0.24, ram_pct: 41, temp_c: 52, rx_kbs: 184, tx_kbs: 42, maint: false, svc_down: 0 };
    const r = rtr || { online: 4, total: 4, r1: "ok", r2: "ok", r3: "ok", r4: "ok" };
    const fault = n.gw === "down" || n.inet === "down" || n.dns === "down" || n.svc_down > 0 || n.restarted || r.online < r.total;
    drawHeader(ctx, "NETWORK", n.maint ? "MAINT" : fault ? "ALERT" : "OK");
    drawIcon(ctx, ICONS.network, 4, 36, FG);
    drawText(ctx, n.maint ? "04:00 maintenance" : `${r.online}/${r.total} routers OK`, 24, 36, "left", 13, 700, FG, 132);
    const lt = s => s === "ok" ? "OK" : s === "down" ? "ERR" : s === "maint" ? "MNT" : "--";
    drawText(ctx, `R1:${lt(r.r1)} R2:${lt(r.r2)} R3:${lt(r.r3)} R4:${lt(r.r4)}`, W / 2, 58, "center", 11, 500, FG, 152);
    drawText(ctx, `GW:${lt(n.gw)} WAN:${lt(n.inet)} DNS:${lt(n.dns)} TS:${n.ts_online ? "OK" : "OFF"}`, W / 2, 76, "center", 11, 500, DIM, 152);
    const rx = n.rx_kbs != null ? (n.rx_kbs >= 1000 ? `${(n.rx_kbs / 1024).toFixed(1)}M` : `${Math.round(n.rx_kbs)}K`) : "--";
    const tx = n.tx_kbs != null ? (n.tx_kbs >= 1000 ? `${(n.tx_kbs / 1024).toFixed(1)}M` : `${Math.round(n.tx_kbs)}K`) : "--";
    drawText(ctx, `L${(n.load ?? 0).toFixed(2)} ${n.ram_pct ?? "--"}% ${n.temp_c ?? "--"}C  ${rx}/${tx}`, W / 2, 95, "center", 11, 500, DIM, 152);
    return isLive;
  }

  function renderOutlook(ctx, state) {
    const intel = state.intel;
    const isLive = Boolean(intel && intel.trends);
    const pred = isLive && intel.prediction ? intel.prediction : {
      state: "approaching", label: "CO2", current: 912, target: 1000,
      eta_low_min: 7, eta_high_min: 11, rate_per_min: 8.5, confidence: "high",
    };
    const tag = pred.state === "approaching" ? "WARN" : pred.state === "exceeded" ? "HIGH" : pred.state === "insufficient" ? "WAIT" : "OK";
    drawHeader(ctx, "OUTLOOK", tag);
    const co2Tr = intel?.trends?.co2;
    const pmTr = intel?.trends?.pm25;
    if (pred.state === "approaching") {
      drawIcon(ctx, ICONS.trendUp, 4, 34, FG);
      drawText(ctx, `${pred.label} -> ${pred.target}`, 22, 33, "left", 13, 700, FG, 134);
      drawText(ctx, `Est ${pred.eta_low_min}-${pred.eta_high_min} min`, W / 2, 54, "center", 16, 700, FG, 152);
      const rateStr = pred.rate_per_min != null ? `+${Number(pred.rate_per_min).toFixed(1)}/m` : "";
      drawText(ctx, `${rateStr} (${String(pred.confidence || "med").toUpperCase()})`, W / 2, 78, "center", 11, 500, DIM, 152);
    } else if (pred.state === "insufficient") {
      drawIcon(ctx, ICONS.hourglass, 4, 34, FG);
      drawText(ctx, "Collecting trends", 24, 34, "left", 13, 700, FG, 132);
      drawText(ctx, "Need steady samples", W / 2, 60, "center", 11, 500, DIM, 152);
    } else {
      drawIcon(ctx, ICONS.checkCircle, 4, 34, FG);
      drawText(ctx, pred.state === "exceeded" ? `${pred.label} at target` : "Trends stable", 24, 34, "left", 13, 700, FG, 132);
      const cStr = co2Tr?.current != null ? `CO2 ${Math.round(co2Tr.current)} ${co2Tr.direction}` : "CO2 --";
      const pStr = pmTr?.current != null ? `PM2.5 ${Math.round(pmTr.current)} ${pmTr.direction}` : "PM2.5 --";
      drawText(ctx, cStr, W / 2, 60, "center", 11, 500, FG, 152);
      drawText(ctx, pStr, W / 2, 78, "center", 11, 500, DIM, 152);
    }
    return isLive;
  }

  function renderVentilation(ctx, state) {
    const intel = state.intel;
    const isLive = Boolean(intel && intel.ventilation && intel.ventilation.state !== "unavailable");
    const v = isLive ? intel.ventilation : {
      state: "conflict_co2_pm", conflict: true, favorable: false,
      pm25_diff: -62, temp_delta_c: -4.2, outdoor_trend: "improving", opportunity_in_hours: 3,
      headline: "Air briefly, purify",
    };
    drawHeader(ctx, "VENTILATION", "");
    if (state.aqi?.pm25 != null) drawProviderTag(ctx, "OPEN-METEO", 6, 4);
    drawIcon(ctx, v.conflict ? ICONS.windowShut : (v.favorable ? ICONS.wind : ICONS.purifier), 4, 34, FG);
    drawText(ctx, v.headline || "Ventilation outlook", 24, 34, "left", 12, 700, FG, 132);
    const inPm = state.indoor?.pm25 ?? intel?.trends?.pm25?.current ?? 16;
    const outPm = state.aqi?.pm25 ?? (!isLive ? 78 : null);
    const co2 = state.indoor?.co2 ?? (!isLive ? 1120 : null);
    drawText(ctx, `Indoor PM2.5 ${Math.round(inPm)} µg/m³`, W / 2, 58, "center", 11, 600, FG, 152);
    drawText(ctx, outPm == null ? "Outdoor PM2.5 unavailable" : `Outdoor PM2.5 ~${Math.round(outPm)}`, W / 2, 73, "center", 11, 500, FG, 152);
    if (outPm != null) drawText(ctx, state.aqi?.pm25 != null ? "CAMS model (µg/m³)" : "Model estimate (µg/m³)", W / 2, 88, "center", 11, 500, DIM, 152);
    if (co2 != null) drawText(ctx, `CO2 ${Math.round(co2)} ppm`, W / 2, 103, "center", 11, 500, FG, 152);
    return isLive;
  }

  function renderAction(ctx, state) {
    const act = state.intel?.action;
    const isLive = Boolean(act && (act.active || act.recent_visible));
    const d = isLive ? act : {
      active: true, outcome: "Improving", primary_metric: "co2", primary_unit: "ppm",
      primary_baseline: 1240, primary_current: 960, delta: -280, pct_change: -22.6, elapsed_s: 540,
    };
    const tag = d.target_reached ? "DONE" : (d.active ? "LIVE" : "RECENT");
    drawHeader(ctx, "ACTION", tag);
    drawIcon(ctx, d.outcome === "Worsening" ? ICONS.alert : (d.active ? ICONS.wind : ICONS.checkCircle), 4, 34, FG);
    drawText(ctx, d.outcome || "Tracking", 24, 34, "left", 13, 700, FG, 132);
    const unit = d.primary_unit === "ug/m3" ? "ug" : (d.primary_unit || "");
    if (d.primary_baseline != null && d.primary_current != null) {
      drawText(ctx, `${Math.round(d.primary_baseline)} -> ${Math.round(d.primary_current)} ${unit}`, W / 2, 58, "center", 13, 700, FG, 152);
    } else {
      drawText(ctx, "Collecting baseline", W / 2, 58, "center", 12, 600, DIM, 152);
    }
    const mins = Math.floor((d.elapsed_s || 0) / 60);
    const pct = d.pct_change != null ? ` (${d.pct_change > 0 ? "+" : ""}${d.pct_change}%)` : "";
    drawText(ctx, `${mins}m elapsed${pct}`, W / 2, 82, "center", 11, 500, DIM, 152);
    return isLive;
  }

  function renderPage(canvas, pageId, state) {
    if (!canvas || !canvas.getContext) return { isLive: false, label: "Preview unavailable" };
    const ctx = canvas.getContext("2d");
    const st = state || {};
    const dimmed = Boolean(st.dimmed);
    FG = dimmed ? "#5d7066" : "#edf6f0";
    DIM = dimmed ? "#3c4b44" : "#8aa196";
    activePageId = pageId;
    activeAppearance = resolveAppearance(st.appearance, pageId);
    if (st.customFontFamily) activeAppearance.customFontFamily = st.customFontFamily;
    clear(ctx);
    let isLive = false;
    if (pageId === 0) isLive = renderClock(ctx, st);
    else if (pageId === 1) isLive = renderAssistant(ctx, st);
    else if (pageId >= 2 && pageId <= 7) isLive = renderSensor(ctx, pageId, st);
    else if (pageId === 8) isLive = renderInfo(ctx, st);
    else if (pageId === 9) isLive = renderForecast(ctx, st);
    else if (pageId === 10) isLive = renderDownloads(ctx, st);
    else if (pageId === 11) isLive = renderNas(ctx, st);
    else if (pageId === 12) isLive = renderBackup(ctx, st);
    else if (pageId === 13) isLive = renderNetwork(ctx, st);
    else if (pageId === 14) isLive = renderOutlook(ctx, st);
    else if (pageId === 15) isLive = renderVentilation(ctx, st);
    else if (pageId === 16) isLive = renderAction(ctx, st);
    else if (pageId === 17) {
      const snapshot = st.productivity;
      const rows = snapshot?.sessions || [];
      const running = row => row && [1, 2, 5].includes(row[0]);
      const selection = running(rows[4]) ? 4 : rows.slice(0, 3).findIndex(running);
      const index = selection < 0 && running(rows[3]) ? 3 : selection;
      const row = rows[index] || [1, 780, 1500, "Example timer"];
      const elapsed = index === 3 ? row[1] : Math.max(0, row[2] - row[1]);
      const time = root.Cgdn1Productivity?.duration(elapsed) ?? "12:00";
      const title = index === 4 ? ["Focus", "Short break", "Long break"][snapshot.phase] : index === 3 ? "Stopwatch" : `Timer ${Math.max(0, index) + 1}`;
      drawText(ctx, title, 80, 8, "center", 11, 600, FG);
      drawText(ctx, row[3], 80, 23, "center", 11, 500, FG, 144);
      drawText(ctx, time, 80, 36, "center", time.length > 5 ? 24 : 36, 700, FG, 144);
      if (row[2]) { ctx.fillStyle = DIM; ctx.fillRect(24, 83, 112 * row[1] / row[2], 1); }
      drawText(ctx, ["Idle", "Running", "Paused", "Complete", "Cancelled", "Ready"][row[0]], 80, 88, "center", 11, 500, FG);
      if ([1, 2, 5].includes(row[0])) drawText(ctx, row[0] === 1 ? "Centre: Pause" : "Centre: Resume", 80, 105, "center", 11, 500, FG);
      isLive = index >= 0;
    }
    drawPageDots(ctx, st.dotIndex ?? 0, st.dotTotal ?? 10);
    const heroFont = pageId === 0 ? pickBitmapFont(36, 700) : null;
    const modeTag = st.customFontFamily
      ? "Browser-only font preview (not installed on device)"
      : (heroFont ? `160×128 ${activeAppearance.render_mode === 2 || activeAppearance.profile === 0 || heroFont.bpp === 1 ? "binary" : `${heroFont.bpp}-bpp grayscale`} bitmap preview` : "Approximate 160×128 OLED preview");
    const dataTag = isLive ? "Live readings" : (pageId === 0 ? "Indoor readings unavailable" : "Example readings");
    const dimTag = dimmed ? " · Dimmed" : "";
    return { isLive, label: `${modeTag} · ${dataTag}${dimTag}` };
  }

  function renderNotification(canvas, opts) {
    if (!canvas || !canvas.getContext) return;
    const ctx = canvas.getContext("2d");
    FG = "#edf6f0";
    DIM = "#8aa196";
    activePageId = 1;
    activeAppearance = resolveAppearance(opts?.appearance, 1);
    clear(ctx);
    const urgent = Boolean(opts?.urgent);
    const persistent = Boolean(opts?.persistent);
    ctx.strokeStyle = FG;
    ctx.lineWidth = 1;
    ctx.strokeRect(2.5, 2.5, W - 5, H - 5);
    if (urgent) ctx.strokeRect(4.5, 4.5, W - 9, H - 9);
    drawText(ctx, urgent ? "URGENT NOTICE" : (persistent ? "PERSISTENT NOTICE" : "NOTIFICATION"), 8, 8, "left", 10, 700, DIM);
    const title = (opts?.title || "").trim();
    const body = (opts?.body || "").trim() || "Your message";
    let y = 26;
    if (title) {
      drawText(ctx, title, 8, y, "left", 13, 700, FG, W - 16);
      y += 20;
    }
    setFont(ctx, 12, 500);
    ctx.fillStyle = FG;
    ctx.textAlign = "left";
    const words = body.split(/\s+/);
    let line = "";
    for (const word of words) {
      const cand = line ? `${line} ${word}` : word;
      if (ctx.measureText(cand).width <= W - 16) {
        line = cand;
      } else {
        if (y <= 94) ctx.fillText(fitText(ctx, line, W - 16), 8, y);
        y += 15;
        line = word;
      }
    }
    if (line && y <= 94) ctx.fillText(fitText(ctx, line, W - 16), 8, y);
    if (persistent) {
      drawText(ctx, "Dismiss", 8, 110, "left", 10, 600, DIM);
      drawText(ctx, "Snooze 5m", W - 8, 110, "right", 10, 600, DIM);
    } else {
      drawText(ctx, "R: Dismiss", W - 8, 110, "right", 10, 600, DIM);
    }
  }

  function renderWidgets(canvas, page, labels, dim, st, mode = 0, bounds = false) {
    const ctx = canvas.getContext("2d");
    activePageId = 18;
    activeAppearance = resolveAppearance(st.appearance, activePageId);
    const fg = dim ? "#616761" : "#edf6f0", secondary = dim ? "#414741" : "#8aa196";
    clear(ctx);
    drawText(ctx,page.name,80,6,"center",11,500,fg,144);
    const indoor = st.clockIndoorFresh ? st.indoor : {};
    const number = (value, units) => Number.isFinite(value) ? value + units : "Unavailable";
    const date = new Date();
    const sessions = st.productivity?.sessions;
    const active = sessions && [4,0,1,2].find(i => [1,2,5].includes(sessions[i]?.[0]));
    const values = [
      date.toLocaleTimeString([], {hour:"2-digit",minute:"2-digit",hour12:!st.clock?.format24}),
      date.toLocaleDateString("en-GB",{weekday:"short",day:"2-digit",month:"short"}),
      ...["pm1","pm25","pm10","co2","temp","rh"].map((key,i) =>
        number(indoor?.[key],[" ug/m3"," ug/m3"," ug/m3"," ppm"," C","%"][i])),
      st.recommendation?.severity, st.intel?.ventilation?.headline, null, null,
      active == null ? (sessions ? "No active session" : null) : number(sessions[active][2]-sessions[active][1]," s"),
      number(sessions?.[3]?.[1]," s"), st.nextReminder,
      number(st.clockWeatherFresh ? st.weather?.temp_c : null," C"),
      number(st.clockAqiFresh ? st.aqi?.us_aqi : null,""), number(st.transmission?.active," active"),
      number(st.transmission?.progress,"%"), number(st.nas?.used_pct,"%"), st.backup?.state, st.network?.inet,
      number(st.routers?.online," online"), "CGDN1",
      // The six-hour sparkline ring lives only on the device.
      "on device", "on device", "on device", "on device",
    ];
    const sample = ["11:41 PM","Fri 04 Dec","9 ug/m3","14 ug/m3","23 ug/m3","740 ppm","24.5 C","46%",
      "OK","Air room later","USB","88%","Focus Running 540 s","34 s","Take a break","22.1 C","48",
      "2 active","64%","42%","Completed","Up","3/3 online","CGDN1","max 1180","max 31","720 (600-1180)","14 (6-31)"];
    const sampleLine = [4,4,5,5,6,8,9,11,12,11,9,7,null,null,5,5,6,6,7,8,8,7,6,6];
    // Three rows move up 3 px when they need the provider tag underneath.
    const lift = page.layout === 3 && mode !== 2 && Array.from(page.widgets).some(source =>
      (source === "p" || source === "q") && (mode === 1 ||
        String(values[source.charCodeAt(0)-97] ?? "Unavailable") !== "Unavailable")) ? 3 : 0;
    let hasP = false, hasQ = false;
    for (const [i,source] of Array.from(page.widgets).entries()) {
      const cells = [[8,24,144,90],[8,24+46*i,144,44],[8+74*i,24,70,90],[8,24+31*i-lift,144,29],
        [8+74*(i%2),24+46*Math.floor(i/2),70,44],i ? [8+74*(i-1),75,70,39] : [8,24,144,49]];
      const [left,top,w,h] = cells[page.layout];
      const x = left + w/2, y = top + Math.floor((h-28)/2), index = source >= "a" ? source.charCodeAt(0)-97 : 26+Number(source);
      if (index === 24 || index === 25) {
        const reading = mode === 2 ? "no data" : mode === 1 ? sample[index] : values[index];
        drawText(ctx,labels[index] + " " + reading,x,y,"center",11,500,secondary,w);
        if (mode === 1) {
          ctx.fillStyle = fg;
          const sx = ctx.canvas.width / 160, sy = ctx.canvas.height / 128;
          sampleLine.forEach((v,n) => {
            if (v != null) ctx.fillRect((left + 2 + n*(w-5)/23)*sx, (y + 26 - (v-4))*sy, 2*sx, sy);
          });
        }
        if (bounds) { ctx.strokeStyle = "#5c7367"; ctx.strokeRect(left*ctx.canvas.width/160, top*ctx.canvas.height/128, w*ctx.canvas.width/160, h*ctx.canvas.height/128); }
        continue;
      }
      drawText(ctx,labels[index],x,y,"center",11,500,secondary,w);
      const value = mode === 2 ? "Unavailable" : mode === 1 ? sample[index] : values[index];
      const textVal = String(value ?? "Unavailable");
      if (textVal !== "Unavailable") {
        if (source === "p") hasP = true;
        if (source === "q") hasQ = true;
      }
      drawText(ctx,textVal,x,y+14,"center",11,500,fg,w);
    }
    if (page.layout === 3 && (hasP || hasQ)) {
      const tag = hasQ ? "CAMS/OPEN-METEO" : "OPEN-METEO";
      drawProviderTag(ctx, tag, 80 - Math.floor(tagWidth(tag) / 2), 112, secondary);
    } else if (hasP || hasQ) {
      drawText(ctx, hasQ ? "CAMS/Open-Meteo" : "Open-Meteo", W / 2, 108, "center", 11, 500, secondary);
    }
    if (bounds) {
      ctx.strokeStyle = "#717c76";
      ctx.strokeRect(2.5,2.5,155,123);
    }
  }
  root.Cgdn1OledPreview = { renderPage, renderNotification, renderWidgets };
})(window);
