"use strict";

/* Pure vanilla 160x128 OLED preview renderer matching CGDN1 V0.4.x layouts and ui_icons.h bitmaps. */
(function (root) {
  const W = 160;
  const H = 128;
  const MARGIN = 4;
  const FG = "#edf6f0";
  const BG = "#0a0f0d";
  const DIM = "#8aa196";

  // Exact 1-bpp icon bitmaps from components/cgdn1_display/ui_icons.h (MSB bit 15 = x=0)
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
    cloud: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0000, 0x0380, 0x0240, 0x1C20, 0x2020, 0x4020, 0x7FE0, 0x1F80, 0x0000, 0x0000] },
    rain: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0380, 0x0240, 0x3C20, 0x4020, 0x7FE0, 0x0000, 0x1240, 0x2280, 0x2480, 0x0000] },
    haze: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0000, 0x7800, 0x07E0, 0x0000, 0x7FE0, 0x0000, 0x03E0, 0x3C00, 0x0000, 0x0000] },
    moon: { w: 12, h: 12, rows: [0x0000, 0x0000, 0x0E40, 0x14E0, 0x2840, 0x2800, 0x2800, 0x28C0, 0x2740, 0x1080, 0x0F80, 0x0000] },
  };

  function weatherIconForWmo(wmo, isNight) {
    if (wmo == null || wmo < 0 || wmo === 0) return isNight ? ICONS.moon : ICONS.sun;
    if (wmo === 1 || wmo === 2) return ICONS.partlyCloudy;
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
    for (let r = 0; r < icon.h; r++) {
      const bits = icon.rows[r];
      for (let c = 0; c < icon.w; c++) {
        if (bits & (0x8000 >> c)) ctx.fillRect(x0 + c, y0 + r, 1, 1);
      }
    }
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
    ctx.font = `${weight || 600} ${size}px "Segoe UI", system-ui, sans-serif`;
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
    const count = Math.max(1, Math.min(total || 1, 14));
    const step = 6;
    const startX = Math.round((W - (count - 1) * step) / 2);
    for (let i = 0; i < count; i++) {
      ctx.fillStyle = i === activeIdx ? FG : "#41524a";
      if (i === activeIdx) ctx.fillRect(startX + i * step - 1, 121, 3, 3);
      else ctx.fillRect(startX + i * step, 122, 2, 2);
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
    const isNight = h24 < 6 || h24 >= 19;
    const dateStr = now.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    const w = state.weather;
    const aqi = state.aqi;
    const indoor = state.indoor;
    const hasOut = w?.temp_c != null;
    const showDate = Boolean(c.fields & 1);
    const showOutTemp = Boolean(c.fields & 8) && hasOut;
    const showWeatherIcon = Boolean(c.fields & 16) && hasOut;

    if (showOutTemp || showWeatherIcon) {
      if (showDate) drawText(ctx, dateStr, MARGIN, 14, "left", 11, 500, FG, 76);
      const label = showOutTemp ? `Out ${Math.round(w.temp_c)}°` : "";
      setFont(ctx, 11, 600);
      const lw = showOutTemp ? ctx.measureText(label).width : 0;
      const tx = W - MARGIN - lw;
      if (showWeatherIcon) drawIcon(ctx, weatherIconForWmo(w?.wmo, isNight), tx - (showOutTemp ? 15 : 12), 14, FG);
      if (showOutTemp) drawText(ctx, label, W - MARGIN, 14, "right", 11, 600, FG);
    } else if (showDate) {
      drawText(ctx, dateStr, W / 2, 14, "center", 11, 500, FG, W - 8);
    }

    if (c.format24) {
      drawText(ctx, `${String(h24).padStart(2, "0")}:${min}`, W / 2, 34, "center", 36, 700, FG);
    } else {
      const h12 = h24 % 12 || 12;
      const period = h24 >= 12 ? "PM" : "AM";
      const timeStr = `${h12}:${min}`;
      setFont(ctx, 36, 700);
      const tw = ctx.measureText(timeStr).width;
      setFont(ctx, 11, 700);
      const pw = ctx.measureText(period).width;
      const sx = Math.max(MARGIN, Math.round((W - tw - 4 - pw) / 2));
      drawText(ctx, timeStr, sx, 34, "left", 36, 700, FG);
      drawText(ctx, period, sx + tw + 4, 56, "left", 11, 700, DIM);
    }

    const tempVal = indoor?.temp != null ? `${indoor.temp.toFixed(1)}°` : "23.8°";
    const rhVal = indoor?.rh != null ? `${Math.round(indoor.rh)}%` : "48%";
    const showT = Boolean(c.fields & 2);
    const showH = Boolean(c.fields & 4);
    const showBat = c.battery === 1;
    const chunks = [];
    if (showT) chunks.push({ icon: ICONS.thermoSm, text: tempVal });
    if (showH) chunks.push({ icon: ICONS.dropletSm, text: rhVal });
    if (showBat) chunks.push({ icon: ICONS.batterySm, text: "84%" });
    if (chunks.length) {
      setFont(ctx, 12, 600);
      const widths = chunks.map(k => 13 + ctx.measureText(k.text).width);
      const gap = showBat ? 7 : 12;
      const totalW = widths.reduce((a, b) => a + b, 0) + gap * (chunks.length - 1);
      let cx = Math.max(MARGIN, Math.round((W - totalW) / 2));
      chunks.forEach((k, idx) => {
        drawIcon(ctx, k.icon, cx, 84, FG);
        drawText(ctx, k.text, cx + 13, 83, "left", 12, 600, FG);
        cx += widths[idx] + gap;
      });
    }

    let footer = "";
    const co2 = indoor?.co2 ?? 840;
    const inPm = indoor?.pm25 ?? 18;
    const outPm = aqi?.pm25;
    if (c.row === 0) footer = outPm != null ? `PM2.5 In ${Math.round(inPm)} Out ${Math.round(outPm)}` : `CO2 ${Math.round(co2)}  PM2.5 ${Math.round(inPm)}`;
    else if (c.row === 1) footer = `CO2 ${Math.round(co2)} ppm`;
    else if (c.row === 2) footer = `Outdoor US AQI ${aqi?.us_aqi ?? 42}`;
    if (footer) drawText(ctx, footer, W / 2, 104, "center", 11, 500, DIM, W - 8);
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
    if (["MOD", "HIGH", "ALERT"].includes(sev)) {
      drawText(ctx, rec?.snoozed ? "Snoozed" : "Tap centre: snooze", W / 2, 106, "center", 11, 500, DIM);
    }
    return Boolean(indoor || rec);
  }

  function renderSensor(ctx, pageId, state) {
    const names = ["PM1.0", "PM2.5", "PM10", "CO2", "Temperature", "Humidity"];
    const units = ["µg/m³", "µg/m³", "µg/m³", "ppm", "°C", "%"];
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
      const y = 49 + idx * 17;
      drawText(ctx, r.time, 8, y, "left", 11, 500, FG);
      drawIcon(ctx, weatherIconForWmo(r.wmo, r.night), 60, y, FG);
      drawText(ctx, `${r.temp}°`, 107, y, "right", 11, 600, FG);
      if (r.rain != null) drawText(ctx, `${r.rain}%`, 151, y, "right", 11, 500, DIM);
    });
    return isLive;
  }

  function renderDownloads(ctx, state) {
    const tx = state.transmission;
    const isLive = Boolean(tx);
    const d = tx || { avail: true, active: 1, queued: 1, down_bps: 1250000, up_bps: 57000, progress: 42, failed: 0 };
    const tag = !d.avail ? "ERR" : d.active > 0 ? "ACTIVE" : d.failed > 0 ? "WARN" : "IDLE";
    drawHeader(ctx, "DOWNLOADS", tag);
    drawIcon(ctx, ICONS.download, 4, 36, FG);
    if (!d.avail) {
      drawText(ctx, d.err === "auth_failed" ? "RPC auth failed" : "RPC unavailable", 24, 36, "left", 13, 700, FG, 132);
      drawText(ctx, "Check Transmission", W / 2, 66, "center", 11, 500, DIM);
    } else if (d.active > 0) {
      const l1 = d.queued > 0 ? `${d.active} active, ${d.queued} q` : `${d.active} active`;
      drawText(ctx, l1, 24, 36, "left", 13, 700, FG, 132);
      if (d.progress != null) {
        drawBar(ctx, 4, 62, 152, 8, d.progress);
        drawText(ctx, `${d.progress}%  D:${fmtRateBps(d.down_bps)}/s U:${fmtRateBps(d.up_bps)}/s`, W / 2, 76, "center", 11, 500, FG, 152);
      } else {
        drawText(ctx, `D:${fmtRateBps(d.down_bps)}/s  U:${fmtRateBps(d.up_bps)}/s`, W / 2, 66, "center", 11, 500, FG, 152);
      }
      if (d.failed > 0) drawText(ctx, `${d.failed} failed task(s)`, W / 2, 98, "center", 11, 500, DIM);
    } else {
      drawText(ctx, d.queued > 0 ? `${d.queued} queued` : "Idle (0 active)", 24, 36, "left", 13, 700, FG, 132);
      drawText(ctx, `Upload ${fmtRateBps(d.up_bps)}/s`, W / 2, 66, "center", 11, 500, DIM);
      drawText(ctx, `Failed: ${d.failed}`, W / 2, 94, "center", 11, 500, DIM);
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
      drawText(ctx, d.next_ts > nowSec ? `Next run in ${fmtAgeShort(d.next_ts - nowSec)}` : "Schedule unavailable", W / 2, 62, "center", 11, 500, DIM);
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
    drawText(ctx, n.maint ? "Maintenance window" : `${r.online}/${r.total} routers OK`, 24, 36, "left", 13, 700, FG, 132);
    const lt = s => s === "ok" ? "OK" : s === "down" ? "ERR" : s === "maint" ? "MNT" : "--";
    drawText(ctx, `R1:${lt(r.r1)} R2:${lt(r.r2)} R3:${lt(r.r3)} R4:${lt(r.r4)}`, W / 2, 58, "center", 11, 500, FG, 152);
    drawText(ctx, `GW:${lt(n.gw)} WAN:${lt(n.inet)} DNS:${lt(n.dns)} TS:${n.ts_online ? "OK" : "OFF"}`, W / 2, 76, "center", 11, 500, DIM, 152);
    const rx = n.rx_kbs != null ? (n.rx_kbs >= 1000 ? `${(n.rx_kbs / 1024).toFixed(1)}M` : `${Math.round(n.rx_kbs)}K`) : "--";
    const tx = n.tx_kbs != null ? (n.tx_kbs >= 1000 ? `${(n.tx_kbs / 1024).toFixed(1)}M` : `${Math.round(n.tx_kbs)}K`) : "--";
    drawText(ctx, `L${(n.load ?? 0).toFixed(2)} ${n.ram_pct ?? "--"}% ${n.temp_c ?? "--"}C  ${rx}/${tx}`, W / 2, 95, "center", 11, 500, DIM, 152);
    return isLive;
  }

  function renderPage(canvas, pageId, state) {
    if (!canvas || !canvas.getContext) return { isLive: false, label: "Preview unavailable" };
    const ctx = canvas.getContext("2d");
    clear(ctx);
    let isLive = false;
    if (pageId === 0) isLive = renderClock(ctx, state || {});
    else if (pageId === 1) isLive = renderAssistant(ctx, state || {});
    else if (pageId >= 2 && pageId <= 7) isLive = renderSensor(ctx, pageId, state || {});
    else if (pageId === 8) isLive = renderInfo(ctx, state || {});
    else if (pageId === 9) isLive = renderForecast(ctx, state || {});
    else if (pageId === 10) isLive = renderDownloads(ctx, state || {});
    else if (pageId === 11) isLive = renderNas(ctx, state || {});
    else if (pageId === 12) isLive = renderBackup(ctx, state || {});
    else if (pageId === 13) isLive = renderNetwork(ctx, state || {});
    drawPageDots(ctx, state?.dotIndex ?? 0, state?.dotTotal ?? 10);
    return {
      isLive,
      label: isLive ? "Approximate 160×128 OLED preview · Live readings" : "Approximate 160×128 OLED preview · Example readings",
    };
  }

  function renderNotification(canvas, opts) {
    if (!canvas || !canvas.getContext) return;
    const ctx = canvas.getContext("2d");
    clear(ctx);
    const urgent = Boolean(opts?.urgent);
    ctx.strokeStyle = FG;
    ctx.lineWidth = 1;
    ctx.strokeRect(2.5, 2.5, W - 5, H - 5);
    if (urgent) ctx.strokeRect(4.5, 4.5, W - 9, H - 9);
    drawText(ctx, urgent ? "URGENT NOTICE" : "NOTIFICATION", 8, 8, "left", 10, 700, DIM);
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
    drawText(ctx, "R: Dismiss", W - 8, 110, "right", 10, 600, DIM);
  }

  root.Cgdn1OledPreview = { renderPage, renderNotification };
})(window);
