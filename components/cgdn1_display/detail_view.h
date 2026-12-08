#pragma once
// Compact auto-expiring Centre-tap detail cards (pure C++, RAM-only, zero heap allocation).
// All geometry stays inside [4, 156) x [4, 124) so centralized +-2 px OLED pixel shifting
// never clips against the 160x128 panel bounds.

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "history_spark.h"
#include "page_manager.h"

namespace esphome::cgdn1_display {

constexpr uint32_t DETAIL_VIEW_MS = 9000u;

/// Pages that open an auto-expiring detail card on Centre tap.
/// Productivity keeps Pause/Resume/Reset; all other pages make Centre a no-op.
constexpr bool page_has_detail_view(int page) {
  return page == ASSISTANT_PAGE || (page >= PM1_PAGE && page <= RH_PAGE) ||
         page == FORECAST_PAGE || page == NETWORK_PAGE;
}

class DetailViewState {
 public:
  bool toggle(int page, uint32_t now) {
    if (!page_has_detail_view(page)) return false;
    if (active_for(page, now)) {
      close();
      return true;
    }
    page_ = static_cast<int8_t>(page);
    opened_ms_ = now;
    return true;
  }

  void close() { page_ = -1; }

  bool active_for(int page, uint32_t now) const {
    return page_ >= 0 && page_ == page && (now - opened_ms_) < DETAIL_VIEW_MS;
  }

  bool active(uint32_t now) const {
    return page_ >= 0 && (now - opened_ms_) < DETAIL_VIEW_MS;
  }

  float remaining(uint32_t now) const {
    if (page_ < 0) return 0.0f;
    const uint32_t elapsed = now - opened_ms_;
    return elapsed >= DETAIL_VIEW_MS ? 0.0f : 1.0f - float(elapsed) / float(DETAIL_VIEW_MS);
  }

 private:
  int8_t page_{-1};
  uint32_t opened_ms_{0};
};

struct DetailRow {
  const char *left{""};
  const char *right{""};
};

/// Stack-only UTF-8 safe truncation with ".." so detail rendering allocates zero heap memory.
template <typename Measure>
inline void fit_cstr(const char *src, int max_px, char *dst, size_t dst_sz, Measure &&measure) {
  if (!dst || dst_sz == 0) return;
  dst[0] = '\0';
  if (!src || !src[0] || max_px <= 0) return;
  size_t len = std::strlen(src);
  if (len >= dst_sz) len = dst_sz - 1;
  while (len > 0 && (static_cast<unsigned char>(src[len]) & 0xC0u) == 0x80u) --len;
  std::memcpy(dst, src, len);
  dst[len] = '\0';
  if (measure(dst) <= max_px) return;
  if (dst_sz < 3 || measure("..") > max_px) {
    while (len > 0) {
      --len;
      while (len > 0 && (static_cast<unsigned char>(dst[len]) & 0xC0u) == 0x80u) --len;
      dst[len] = '\0';
      if (measure(dst) <= max_px) return;
    }
    dst[0] = '\0';
    return;
  }
  size_t n = std::min(len, dst_sz - 3);
  while (n > 0) {
    if (n < len && (static_cast<unsigned char>(src[n]) & 0xC0u) == 0x80u) {
      --n;
      continue;
    }
    std::memcpy(dst, src, n);
    dst[n] = '.';
    dst[n + 1] = '.';
    dst[n + 2] = '\0';
    if (measure(dst) <= max_px) return;
    --n;
  }
  std::memcpy(dst, "..", 3);
}

/// Split text into at most two bounded stack lines (second line truncated with ".." if needed).
template <typename Measure>
inline void wrap_two_lines(const char *src, int max_px, char *l1, size_t sz1, char *l2, size_t sz2,
                           Measure &&measure) {
  if (l1 && sz1) l1[0] = '\0';
  if (l2 && sz2) l2[0] = '\0';
  if (!src || !src[0] || max_px <= 0 || !l1 || sz1 < 2) return;
  while (*src == ' ') ++src;
  const size_t total = std::strlen(src);
  if (total < sz1) {
    std::memcpy(l1, src, total + 1);
    if (measure(l1) <= max_px) return;
  }
  size_t best_space = 0;
  size_t fit_n = 0;
  for (size_t n = 1; n <= total && n < sz1; ++n) {
    if (n < total && (static_cast<unsigned char>(src[n]) & 0xC0u) == 0x80u) continue;
    std::memcpy(l1, src, n);
    l1[n] = '\0';
    if (measure(l1) > max_px) break;
    fit_n = n;
    if (n < total && src[n] == ' ') best_space = n;
  }
  const size_t cut = best_space > 0 ? best_space : fit_n;
  std::memcpy(l1, src, cut);
  l1[cut] = '\0';
  const char *rest = src + cut;
  while (*rest == ' ') ++rest;
  if (*rest && l2 && sz2 > 1) fit_cstr(rest, max_px, l2, sz2, measure);
}

namespace detail_internal {
template <typename Measure, typename Print>
inline void draw_kv_row(int y, const char *left, const char *right, bool heading_role,
                        Measure &&measure, Print &&print) {
  constexpr int margin = 4, usable = 152, gap = 6;
  char lbuf[64]{}, rbuf[36]{};
  int rw = 0;
  if (right && right[0]) {
    fit_cstr(right, usable, rbuf, sizeof(rbuf), measure);
    rw = rbuf[0] ? measure(rbuf) : 0;
  }
  const int avail_l = rw > 0 ? (usable - rw - gap) : usable;
  if (left && left[0] && avail_l > 0) fit_cstr(left, avail_l, lbuf, sizeof(lbuf), measure);
  if (lbuf[0]) print(margin, y, 0, heading_role ? 1 : 2, lbuf);
  if (rbuf[0]) print(160 - margin, y, 1, heading_role ? 2 : 0, rbuf);
}

template <typename FillRect>
inline void draw_progress_bar(float remaining, FillRect &&fill_rect) {
  const float clamped = std::max(0.0f, std::min(1.0f, remaining));
  const int w = static_cast<int>(152.0f * clamped + 0.5f);
  if (w > 0) fill_rect(4, 118, w, 2);
}
}  // namespace detail_internal

/// Print callback: print(x, y, align /*0=L,1=R,2=C*/, role /*0=primary,1=heading,2=label*/, text)
template <typename Measure, typename Print, typename HLine, typename FillRect>
inline void draw_detail_card(const char *title, const char *tag, const DetailRow *rows, size_t count,
                             float remaining, Measure &&measure, Print &&print, HLine &&hline,
                             FillRect &&fill_rect, const char *footer = nullptr) {
  detail_internal::draw_kv_row(9, title, tag, true, measure, print);
  hline(4, 24, 152);
  const size_t n = std::min<size_t>(count, 4u);
  for (size_t i = 0; i < n; ++i)
    detail_internal::draw_kv_row(33 + static_cast<int>(i) * 18, rows[i].left, rows[i].right, false, measure, print);
  if (footer && footer[0]) {
    char fbuf[40]{};
    fit_cstr(footer, 152, fbuf, sizeof(fbuf), measure);
    if (fbuf[0]) print(80, 103, 2, 2, fbuf);
  }
  detail_internal::draw_progress_bar(remaining, fill_rect);
}

struct SensorDetailData {
  int page{PM25_PAGE};
  const char *trend{"Warming"};
  float d5{NAN}, d15{NAN}, d30{NAN}, rate{NAN};
  float low{0}, high{0}, hyst{0};
  uint16_t age_s{0xFFFF};
  const char *conf{"none"};
  float raw_val{NAN}, comp_or_off{NAN}, outdoor_val{NAN};
  bool outdoor_mqtt{false};
  const std::array<uint16_t, HistorySpark::SLOTS> *spark{nullptr};
  HistorySpark::Summary spark_sum{HistorySpark::GAP, HistorySpark::GAP, HistorySpark::GAP};
};

template <typename Measure, typename Print, typename HLine, typename FillRect, typename Plot>
inline void draw_sensor_detail(const SensorDetailData &d, float remaining, Measure &&measure, Print &&print,
                               HLine &&hline, FillRect &&fill_rect, Plot &&plot) {
  char title[24];
  std::snprintf(title, sizeof(title), "%s DETAIL",
                d.page == TEMP_PAGE ? "TEMP" : d.page == RH_PAGE ? "HUMI" :
                (d.page >= PM1_PAGE && d.page <= RH_PAGE ? PAGE_NAMES[d.page] : "SENSOR"));
  char r0[36]{}, r1[36]{}, r2[36]{}, r3[36]{};
  const bool two_sided = d.page >= TEMP_PAGE;
  if (d.high > d.low && d.hyst > 0.0f) {
    if (two_sided) std::snprintf(r1, sizeof(r1), "%.0f-%.0f%s", d.low, d.high, d.page == TEMP_PAGE ? "C" : "%");
    else std::snprintf(r1, sizeof(r1), "<= %.0f %s", d.high, d.page == CO2_PAGE ? "ppm" : "ug/m3");
  } else {
    std::snprintf(r1, sizeof(r1), "Default band");
  }

  if (d.spark != nullptr) {
    detail_internal::draw_kv_row(9, title, d.trend, true, measure, print);
    hline(4, 24, 152);
    if (d.page == CO2_PAGE) {
      if (std::isfinite(d.d15) && std::isfinite(d.rate))
        std::snprintf(r0, sizeof(r0), "%+.0f / %+.1f/m", d.d15, d.rate);
      else if (std::isfinite(d.d15))
        std::snprintf(r0, sizeof(r0), "%+.0f ppm", d.d15);
      else
        std::snprintf(r0, sizeof(r0), "Warming");
      detail_internal::draw_kv_row(31, "15m / Rate", r0, false, measure, print);
    } else {
      if (std::isfinite(d.d15) && std::isfinite(d.outdoor_val))
        std::snprintf(r0, sizeof(r0), "%+.0f / Out %.0f", d.d15, d.outdoor_val);
      else if (std::isfinite(d.outdoor_val))
        std::snprintf(r0, sizeof(r0), "Out %.0f ug/m3", d.outdoor_val);
      else if (std::isfinite(d.d15))
        std::snprintf(r0, sizeof(r0), "%+.0f ug/m3", d.d15);
      else
        std::snprintf(r0, sizeof(r0), "Warming");
      detail_internal::draw_kv_row(31, "15m / Out", r0, false, measure, print);
    }
    detail_internal::draw_kv_row(47, "Target", r1, false, measure, print);
    if (d.spark_sum.high == HistorySpark::GAP) std::snprintf(r2, sizeof(r2), "No 6h data");
    else std::snprintf(r2, sizeof(r2), "%u (%u-%u)", unsigned(d.spark_sum.mean),
                       unsigned(d.spark_sum.low), unsigned(d.spark_sum.high));
    detail_internal::draw_kv_row(63, "6h avg", r2, false, measure, print);
    // The outdoor PM2.5 in the first row came from the publisher: shorten the line and credit it.
    const bool credit = d.page == PM25_PAGE && d.outdoor_mqtt && std::isfinite(d.outdoor_val);
    draw_sparkline(*d.spark, 6, 82, 148, credit ? 18 : 24, d.page == CO2_PAGE ? 100 : 10, plot);
    if (credit) print(80, 103, 2, 2, "CAMS/Open-Meteo");
    detail_internal::draw_progress_bar(remaining, fill_rect);
    return;
  }

  DetailRow rows[4];
  if (d.page == TEMP_PAGE || d.page == RH_PAGE) {
    const char *u = d.page == TEMP_PAGE ? "C" : "%";
    if (std::isfinite(d.d15) && std::isfinite(d.d30))
      std::snprintf(r0, sizeof(r0), "%+.1f / %+.1f%s", d.d15, d.d30, u);
    else if (std::isfinite(d.d15))
      std::snprintf(r0, sizeof(r0), "%+.1f%s", d.d15, u);
    else
      std::snprintf(r0, sizeof(r0), "Warming");
    rows[0] = {"15m / 30m", r0};
    rows[1] = {"Target", r1};
    if (std::isfinite(d.raw_val) && std::isfinite(d.comp_or_off))
      std::snprintf(r2, sizeof(r2), "%.1f (%+.1f)", d.raw_val, d.comp_or_off);
    else if (std::isfinite(d.raw_val))
      std::snprintf(r2, sizeof(r2), "%.1f%s", d.raw_val, u);
    else
      std::snprintf(r2, sizeof(r2), "--");
    rows[2] = {d.page == TEMP_PAGE ? "Raw / Comp" : "Raw / Off", r2};
    if (d.page == TEMP_PAGE && std::isfinite(d.outdoor_val)) {
      std::snprintf(r3, sizeof(r3), "%.1f C", d.outdoor_val);
      rows[3] = {"Outdoor", r3};
    } else if (d.age_s != 0xFFFF) {
      std::snprintf(r3, sizeof(r3), "%us / %s", unsigned(d.age_s), d.conf);
      rows[3] = {"Age / Conf", r3};
    } else {
      rows[3] = {"Confidence", d.conf};
    }
  } else {
    if (std::isfinite(d.d5) && std::isfinite(d.d15))
      std::snprintf(r0, sizeof(r0), "%+.0f / %+.0f", d.d5, d.d15);
    else if (std::isfinite(d.d15))
      std::snprintf(r0, sizeof(r0), "%+.0f", d.d15);
    else
      std::snprintf(r0, sizeof(r0), "Warming");
    rows[0] = {"5m / 15m", r0};
    if (std::isfinite(d.d30) && std::isfinite(d.rate))
      std::snprintf(r2, sizeof(r2), "%+.0f / %+.1f/m", d.d30, d.rate);
    else if (std::isfinite(d.rate))
      std::snprintf(r2, sizeof(r2), "%+.1f/m", d.rate);
    else
      std::snprintf(r2, sizeof(r2), "--");
    rows[1] = {"30m / Rate", r2};
    rows[2] = {"Target", r1};
    if (d.age_s != 0xFFFF) std::snprintf(r3, sizeof(r3), "%us / %s", unsigned(d.age_s), d.conf);
    else std::snprintf(r3, sizeof(r3), "Stale");
    rows[3] = {"Age / Conf", r3};
  }
  const char *footer = (d.page == TEMP_PAGE && std::isfinite(d.outdoor_val) && d.outdoor_mqtt)
                           ? "Open-Meteo"
                           : nullptr;
  draw_detail_card(title, d.trend, rows, 4, remaining, measure, print, hline, fill_rect, footer);
}

}  // namespace esphome::cgdn1_display
