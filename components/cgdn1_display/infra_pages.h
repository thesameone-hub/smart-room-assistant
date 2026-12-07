// infra_pages.h - Pure C++ 160x128 OLED renderers for V0.4.5 infrastructure pages.
//
// Zero ESPHome or ArduinoJson dependencies so host tests & 160x128 PNG preview renderers
// execute the exact production drawing logic within SAFE_MARGIN >= 2 px and +-2 px pixel shift.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include "text_layout.h"
#include "ui_icons.h"

namespace esphome::cgdn1_display {

struct DownloadsView {
  bool mqtt_online{false};
  bool fresh{false};
  bool avail{false};
  uint8_t err{0};       // 0=none, 1=unavailable, 2=auth_failed, 3=partial, 4=other
  uint16_t active{0};
  uint16_t queued{0};
  uint16_t failed{0};
  uint32_t down_bps{0};
  uint32_t up_bps{0};
  int8_t progress{-1};  // -1 if null, else 0..100
  uint8_t fail_err{0};  // 0=none/unknown, 1=local, 2=tracker
  char fail_name[49]{}; // Sanitized primary unacked task name (UTF-8 <= 48 B)
};

struct NasView {
  bool mqtt_online{false};
  bool fresh{false};
  bool mounted{false};
  bool disk_ok{false};
  uint8_t power{0};       // 0=unknown, 1=active, 2=standby, 3=unavail
  uint8_t smart{0};       // 0=unknown, 1=passed, 2=failed, 3=unavail
  int8_t used_pct{-1};
  int32_t avail_gb{-1};
  int32_t total_gb{-1};
  uint32_t smart_age_s{0};
  bool has_smart_age{false};
  uint32_t cap_age_s{0};
  bool has_cap_age{false};
};

struct BackupView {
  bool mqtt_online{false};
  bool fresh{false};
  uint8_t state{0};       // 0=unknown, 1=completed, 2=failed, 3=running, 4=overdue
  int8_t r_ok{-1};
  int8_t r_total{-1};
  int32_t duration_s{-1};
  uint32_t last_age_s{0};
  bool has_last_age{false};
  uint32_t next_in_s{0};
  bool has_next_in{false};
  char routers[48]{};     // Sanitized "r1:ok,r2:ok,r3:ok,r4:ok"
};

struct NetworkView {
  bool mqtt_online{false};
  bool fresh{false};
  uint8_t gw{0}, inet{0}, dns{0};  // 0=unknown, 1=ok, 2=down, 3=maint
  uint8_t ts_state{0};             // 0=unknown, 1=running, 2=stopped, 3=needs_login, 4=unavail
  bool ts_online{false};
  bool router_mqtt_ok{false};
  bool maint{false};
  bool restarted{false};
  uint8_t svc_down{0};
  uint32_t up_s{0};
  float load{NAN};
  int8_t ram_pct{-1};
  int16_t temp_c{-1};
  float rx_kbs{NAN};
  float tx_kbs{NAN};
  uint8_t routers_online{0};
  uint8_t routers_total{0};
  std::array<uint8_t, 4> r_state{};  // 0=unknown, 1=ok, 2=down, 3=maint
};

namespace infra_detail {

inline void fmt_rate_bps(uint32_t bps, char *buf, size_t len) {
  if (bps >= 1000000u)
    std::snprintf(buf, len, "%.1fM", bps / 1000000.0);
  else if (bps >= 1000u)
    std::snprintf(buf, len, "%.0fK", bps / 1000.0);
  else
    std::snprintf(buf, len, "%uB", static_cast<unsigned>(bps));
}

inline void fmt_rate_kbs(float kbs, char *buf, size_t len) {
  if (!std::isfinite(kbs) || kbs < 0.0f)
    std::snprintf(buf, len, "--");
  else if (kbs >= 1000.0f)
    std::snprintf(buf, len, "%.1fM", kbs / 1024.0f);
  else
    std::snprintf(buf, len, "%.0fK", kbs);
}

inline void fmt_age_short(uint32_t sec, char *buf, size_t len) {
  if (sec >= 86400u)
    std::snprintf(buf, len, "%ud", static_cast<unsigned>(sec / 86400u));
  else if (sec >= 3600u)
    std::snprintf(buf, len, "%uh", static_cast<unsigned>(sec / 3600u));
  else if (sec >= 60u)
    std::snprintf(buf, len, "%um", static_cast<unsigned>(sec / 60u));
  else
    std::snprintf(buf, len, "%us", static_cast<unsigned>(sec));
}

template <typename Measure, typename Print>
inline void draw_header(const char *title, const char *tag, Measure &&m_info, Print &&print) {
  const auto hdr = layout_two_col(title, tag, 160, 4, 6, m_info);
  if (!hdr.left.empty())
    print(hdr.left_x, 18, 0, false, hdr.left.c_str());
  if (!hdr.right.empty())
    print(hdr.right_x, 18, 1, false, hdr.right.c_str());
}

template <typename Measure, typename Print>
inline void draw_centered(int y, bool bold_small, const std::string &text, Measure &&m, Print &&print) {
  const auto fitted = fit_text_width(text, 152, m);
  print(80, y, 2, bold_small, fitted.c_str());
}

template <typename Measure>
inline std::string fit_with_suffix(const std::string &prefix, const std::string &name,
                                   const std::string &suffix, int max_px, Measure &&m) {
  const std::string full = prefix + name + suffix;
  if (m(full) <= max_px)
    return full;
  const int fixed_px = (prefix.empty() ? 0 : m(prefix)) + (suffix.empty() ? 0 : m(suffix));
  const int avail = max_px - fixed_px;
  if (avail <= 0)
    return fit_text_width(prefix + suffix, max_px, m);
  return prefix + fit_text_width(name, avail, m) + suffix;
}

template <typename Plot>
inline void draw_bar(int x, int y, int w, int h, int pct, Plot &&plot) {
  if (w < 4 || h < 4) return;
  for (int ix = x; ix < x + w; ++ix) {
    plot(ix, y);
    plot(ix, y + h - 1);
  }
  for (int iy = y + 1; iy < y + h - 1; ++iy) {
    plot(x, iy);
    plot(x + w - 1, iy);
  }
  const int clamped = std::max(0, std::min(100, pct));
  const int fill_w = ((w - 4) * clamped + 50) / 100;
  for (int iy = y + 2; iy < y + h - 2; ++iy) {
    for (int ix = x + 2; ix < x + 2 + fill_w; ++ix)
      plot(ix, iy);
  }
}

inline const char *router_tag_token(const char *routers, int num) {
  if (!routers || !routers[0]) return "--";
  char key[6];
  std::snprintf(key, sizeof(key), "r%d:", num);
  const char *p = std::strstr(routers, key);
  if (!p) return "--";
  p += std::strlen(key);
  if (std::strncmp(p, "ok", 2) == 0) return "OK";
  if (std::strncmp(p, "fail", 4) == 0) return "FAIL";
  if (std::strncmp(p, "skip", 4) == 0) return "SKIP";
  if (std::strncmp(p, "run", 3) == 0) return "RUN";
  return "--";
}

inline const char *link_token(uint8_t st) {
  switch (st) {
    case 1: return "OK";
    case 2: return "ERR";
    case 3: return "MNT";
    default: return "--";
  }
}

}  // namespace infra_detail

// Note on callbacks:
// print(x, y, align, large, center_unused, text) OR unified:
// print(int x, int y, int align /* 0=left, 1=right, 2=center */, bool title_font, const char *text)
// m_info(s) -> px width for f_info (14px), m_title(s) -> px width for f_small/f_title (16px)

template <typename Measure, typename Print, typename Plot>
inline void draw_downloads_page(const DownloadsView &v, Measure &&m_info, Measure &&m_title,
                                Print &&print, Plot &&plot) {
  using namespace infra_detail;
  const bool stale = !v.mqtt_online || !v.fresh;
  const char *tag = stale ? "STALE"
                  : (!v.avail ? "ERR"
                  : (v.failed > 0 ? "FAIL"
                  : (v.active > 0 ? "ACTIVE" : "IDLE")));
  draw_header("DOWNLOADS", tag, m_info, print);
  const UiIcon &dl_icon = stale ? UI_ICON_UNKNOWN
                        : (!v.avail || v.failed > 0) ? UI_ICON_FAILURE
                        : UI_ICON_DOWNLOAD;
  draw_ui_icon(dl_icon, 4, 36, plot);

  char line1[40]{};
  std::string line2, line3;
  int row2_y = 64;
  int row3_y = 96;
  if (stale) {
    std::snprintf(line1, sizeof(line1), "%s", v.mqtt_online ? "Data stale" : "MQTT offline");
    line2 = "Waiting for collector";
  } else if (!v.avail) {
    std::snprintf(line1, sizeof(line1), "%s", v.err == 2 ? "RPC auth failed" : "RPC unavailable");
    line2 = "Check Transmission";
  } else if (v.failed > 0 && v.active == 0) {
    if (v.queued > 0)
      std::snprintf(line1, sizeof(line1), "%u fail, %u q", unsigned(v.failed), unsigned(v.queued));
    else
      std::snprintf(line1, sizeof(line1), "%u failed", unsigned(v.failed));
    row2_y = 62;
    row3_y = 86;
    if (v.fail_name[0] != '\0') {
      char sfx[16]{};
      if (v.failed > 1)
        std::snprintf(sfx, sizeof(sfx), " (+%u)", unsigned(v.failed - 1));
      line2 = fit_with_suffix("", v.fail_name, sfx, 152, m_info);
    } else {
      line2 = "Check dashboard";
    }
    line3 = v.fail_err == 1 ? "Local error"
          : (v.fail_err == 2 ? "Tracker error" : "Needs attention");
  } else if (v.failed > 0 && v.active > 0) {
    std::snprintf(line1, sizeof(line1), "%u act, %u fail", unsigned(v.active), unsigned(v.failed));
    char dn[12], up[12], r2[48]{};
    fmt_rate_bps(v.down_bps, dn, sizeof(dn));
    fmt_rate_bps(v.up_bps, up, sizeof(up));
    if (v.progress >= 0) {
      draw_bar(4, 58, 152, 6, v.progress, plot);
      std::snprintf(r2, sizeof(r2), "%d%%  Dn %s/s", int(v.progress), dn);
      row2_y = 70;
    } else {
      std::snprintf(r2, sizeof(r2), "Dn %s/s  Up %s/s", dn, up);
      row2_y = 62;
    }
    line2 = r2;
    row3_y = 92;
    if (v.fail_name[0] != '\0') {
      const char *pfx = v.fail_err == 1 ? "Loc: " : (v.fail_err == 2 ? "Trk: " : "Fail: ");
      char sfx[16]{};
      if (v.failed > 1)
        std::snprintf(sfx, sizeof(sfx), " (+%u)", unsigned(v.failed - 1));
      line3 = fit_with_suffix(pfx, v.fail_name, sfx, 152, m_info);
    } else if (v.fail_err == 1) {
      line3 = "Local error";
    } else if (v.fail_err == 2) {
      line3 = "Tracker error";
    } else {
      char r3[32]{};
      std::snprintf(r3, sizeof(r3), "%u failed task(s)", unsigned(v.failed));
      line3 = r3;
    }
  } else if (v.active > 0) {
    if (v.queued > 0)
      std::snprintf(line1, sizeof(line1), "%u active (%u queued)", unsigned(v.active), unsigned(v.queued));
    else
      std::snprintf(line1, sizeof(line1), "%u active", unsigned(v.active));
    char dn[12], up[12], r2[48]{};
    fmt_rate_bps(v.down_bps, dn, sizeof(dn));
    fmt_rate_bps(v.up_bps, up, sizeof(up));
    if (v.progress >= 0) {
      draw_bar(4, 60, 152, 7, v.progress, plot);
      std::snprintf(r2, sizeof(r2), "%d%%  Dn %s/s  Up %s/s", int(v.progress), dn, up);
      row2_y = 74;
    } else {
      std::snprintf(r2, sizeof(r2), "Dn %s/s  Up %s/s", dn, up);
    }
    line2 = r2;
  } else {
    std::snprintf(line1, sizeof(line1), v.queued > 0 ? "%u queued" : "No downloads", unsigned(v.queued));
    if (v.up_bps >= 1000u) {
      char up[12], r2[32]{};
      fmt_rate_bps(v.up_bps, up, sizeof(up));
      std::snprintf(r2, sizeof(r2), "Seeding %s/s", up);
      line2 = r2;
    }
  }

  const bool use_t = m_title(line1) <= 132;
  const auto hl = fit_text_width(line1, 132, use_t ? m_title : m_info);
  print(24, 36, 0, use_t, hl.c_str());

  if (!line2.empty())
    draw_centered(row2_y, false, line2, m_info, print);
  if (!line3.empty())
    draw_centered(row3_y, false, line3, m_info, print);
}

template <typename Measure, typename Print, typename Plot>
inline void draw_nas_page(const NasView &v, Measure &&m_info, Measure &&m_title,
                          Print &&print, Plot &&plot) {
  using namespace infra_detail;
  const bool stale = !v.mqtt_online || !v.fresh;
  const bool crit = !stale && (!v.mounted || !v.disk_ok || v.smart == 2 || v.used_pct >= 95);
  const bool warn = !stale && !crit && v.used_pct >= 85;
  const char *tag = stale ? "STALE" : (crit ? "ALERT" : (warn ? "WARN" : (v.power == 2 ? "STANDBY" : "OK")));
  draw_header("NAS", tag, m_info, print);
  const UiIcon &nas_icon = stale ? UI_ICON_UNKNOWN
                         : crit ? UI_ICON_FAILURE
                         : (v.power == 2) ? UI_ICON_STANDBY
                         : (v.power == 1) ? UI_ICON_DRIVE
                         : UI_ICON_UNKNOWN;
  draw_ui_icon(nas_icon, 4, 36, plot);

  char line1[40]{}, line2[48]{}, line3[48]{};
  if (stale) {
    std::snprintf(line1, sizeof(line1), "%s", v.mqtt_online ? "Data stale" : "MQTT offline");
    std::snprintf(line2, sizeof(line2), "Waiting for NAS monitor");
  } else if (!v.mounted) {
    std::snprintf(line1, sizeof(line1), "Disconnected");
    std::snprintf(line2, sizeof(line2), "USB storage not mounted");
  } else if (!v.disk_ok) {
    std::snprintf(line1, sizeof(line1), "Disk mismatch");
    std::snprintf(line2, sizeof(line2), "Unexpected USB drive");
  } else {
    std::snprintf(line1, sizeof(line1), v.power == 2 ? "Standby (normal)"
                                       : (v.power == 1 ? "Disk active"
                                       : (v.power == 3 ? "Power unavail" : "Power unknown")));
    if (v.used_pct >= 0 && v.avail_gb >= 0) {
      if (v.power == 2)
        std::snprintf(line2, sizeof(line2), "%d%% (cached) · %dG free", int(v.used_pct), int(v.avail_gb));
      else
        std::snprintf(line2, sizeof(line2), "%d%% used · %dG free", int(v.used_pct), int(v.avail_gb));
      if (m_info(line2) > 152) {
        std::snprintf(line2, sizeof(line2), v.power == 2 ? "%d%% cached · %dG" : "%d%% · %dG free",
                      int(v.used_pct), int(v.avail_gb));
      }
      draw_bar(4, 59, 152, 6, v.used_pct, plot);
    } else {
      std::snprintf(line2, sizeof(line2), "Capacity unavailable");
    }
    const char *sm = v.smart == 1 ? "Last SMART: OK" : (v.smart == 2 ? "SMART WARNING"
                   : (v.smart == 3 ? "SMART unavail" : "SMART unknown"));
    if (v.has_smart_age && (v.smart == 1 || v.smart == 2)) {
      char age[12];
      fmt_age_short(v.smart_age_s, age, sizeof(age));
      std::snprintf(line3, sizeof(line3), "%s (%s)", sm, age);
    } else {
      std::snprintf(line3, sizeof(line3), "%s", sm);
    }
  }

  const bool use_t = m_title(line1) <= 132;
  const auto hl = fit_text_width(line1, 132, use_t ? m_title : m_info);
  print(24, 36, 0, use_t, hl.c_str());
  draw_centered((v.fresh && v.mounted && v.disk_ok && v.used_pct >= 0) ? 72 : 64, false, line2, m_info, print);
  if (line3[0])
    draw_centered(94, false, line3, m_info, print);
}

template <typename Measure, typename Print, typename Plot>
inline void draw_backup_page(const BackupView &v, Measure &&m_info, Measure &&m_title,
                             Print &&print, Plot &&plot) {
  using namespace infra_detail;
  const bool stale = !v.mqtt_online || !v.fresh;
  const char *tag = stale ? "STALE"
                  : (v.state == 2 ? "FAIL" : (v.state == 4 ? "OVERDUE" : (v.state == 3 ? "RUN" : (v.state == 1 ? "OK" : "WAIT"))));
  draw_header("BACKUPS", tag, m_info, print);
  // Never display a checkmark for unknown/pending/awaiting-first-run states!
  const UiIcon &bkp_icon = stale ? UI_ICON_UNKNOWN
                         : (v.state == 1) ? UI_ICON_CHECK_CIRCLE
                         : (v.state == 2) ? UI_ICON_FAILURE
                         : (v.state == 4) ? UI_ICON_ALERT
                         : UI_ICON_WAITING;
  draw_ui_icon(bkp_icon, 4, 36, plot);

  char line1[40]{}, line2[48]{}, row_a[36]{}, row_b[36]{};
  if (stale) {
    std::snprintf(line1, sizeof(line1), "%s", v.mqtt_online ? "Data stale" : "MQTT offline");
    std::snprintf(line2, sizeof(line2), "Waiting for backup monitor");
  } else if (v.state == 0) {
    std::snprintf(line1, sizeof(line1), "Awaiting first run");
    if (v.has_next_in) {
      char nxt[12];
      fmt_age_short(v.next_in_s, nxt, sizeof(nxt));
      std::snprintf(line2, sizeof(line2), "Next run in %s", nxt);
    } else {
      std::snprintf(line2, sizeof(line2), "Schedule unavailable");
    }
  } else {
    if (v.state == 3)
      std::snprintf(line1, sizeof(line1), "Backup running");
    else if (v.state == 2 && v.r_ok >= 0 && v.r_total > 0)
      std::snprintf(line1, sizeof(line1), "Failed (%d/%d OK)", int(v.r_ok), int(v.r_total));
    else if (v.state == 4)
      std::snprintf(line1, sizeof(line1), "Backup overdue");
    else if (v.r_ok >= 0 && v.r_total > 0)
      std::snprintf(line1, sizeof(line1), "%d/%d routers OK", int(v.r_ok), int(v.r_total));
    else
      std::snprintf(line1, sizeof(line1), "Completed");

    if (v.has_last_age) {
      char age[12];
      fmt_age_short(v.last_age_s, age, sizeof(age));
      if (v.duration_s >= 0)
        std::snprintf(line2, sizeof(line2), "Last: %s ago (%ds)", age, int(v.duration_s));
      else
        std::snprintf(line2, sizeof(line2), "Last: %s ago", age);
    } else {
      std::snprintf(line2, sizeof(line2), "No prior timestamp");
    }

    if (v.routers[0]) {
      std::snprintf(row_a, sizeof(row_a), "R1 %-4s  R2 %-4s",
                    router_tag_token(v.routers, 1), router_tag_token(v.routers, 2));
      std::snprintf(row_b, sizeof(row_b), "R3 %-4s  R4 %-4s",
                    router_tag_token(v.routers, 3), router_tag_token(v.routers, 4));
    }
  }

  const bool use_t = m_title(line1) <= 132;
  const auto hl = fit_text_width(line1, 132, use_t ? m_title : m_info);
  print(24, 38, 0, use_t, hl.c_str());
  draw_centered(62, false, line2, m_info, print);
  if (row_a[0]) {
    draw_centered(82, false, row_a, m_info, print);
    draw_centered(100, false, row_b, m_info, print);
  }
}

template <typename Measure, typename Print, typename Plot>
inline void draw_network_page(const NetworkView &v, Measure &&m_info, Measure &&m_title,
                              Print &&print, Plot &&plot) {
  using namespace infra_detail;
  const bool stale = !v.mqtt_online || !v.fresh;
  const bool link_err = !stale && (v.gw == 2 || v.inet == 2 || v.dns == 2);
  const bool rtr_err = !stale && (v.r_state[0] == 2 || v.r_state[1] == 2 || v.r_state[2] == 2 || v.r_state[3] == 2);
  const bool ts_err = !stale && (v.ts_state == 2 || v.ts_state == 3);
  const bool alert = !stale && (link_err || rtr_err || ts_err || v.svc_down > 0 || v.restarted || !v.router_mqtt_ok);

  const char *tag = stale ? "STALE" : (v.maint ? "MAINT" : (alert ? "ALERT" : "OK"));
  draw_header("NETWORK", tag, m_info, print);
  const UiIcon &net_icon = stale ? UI_ICON_UNKNOWN
                         : alert ? UI_ICON_FAILURE
                         : v.maint ? UI_ICON_WAITING
                         : UI_ICON_NETWORK;
  draw_ui_icon(net_icon, 4, 34, plot);

  char line1[40]{};
  char r1_l[28]{}, r1_r[24]{};
  char r2_l[28]{}, r2_r[24]{};
  char r3_l[28]{}, r3_r[24]{};
  if (stale) {
    std::snprintf(line1, sizeof(line1), "%s", v.mqtt_online ? "Data stale" : "MQTT offline");
    std::snprintf(r1_l, sizeof(r1_l), "Collector report expired");
    std::snprintf(r2_l, sizeof(r2_l), "Local monitoring only");
  } else {
    if (alert) {
      if (rtr_err) {
        int down_cnt = 0;
        for (int i = 0; i < 4; ++i) down_cnt += (v.r_state[i] == 2);
        std::snprintf(line1, sizeof(line1), "%d router(s) down", down_cnt);
      } else if (v.gw == 2) {
        std::snprintf(line1, sizeof(line1), "Gateway down");
      } else if (v.inet == 2) {
        std::snprintf(line1, sizeof(line1), "Internet offline");
      } else if (v.dns == 2) {
        std::snprintf(line1, sizeof(line1), "DNS check failed");
      } else if (v.restarted) {
        std::snprintf(line1, sizeof(line1), "Collector restarted");
      } else if (v.svc_down > 0) {
        std::snprintf(line1, sizeof(line1), "%u service(s) down", unsigned(v.svc_down));
      } else if (ts_err) {
        std::snprintf(line1, sizeof(line1), "Tailscale offline");
      } else {
        std::snprintf(line1, sizeof(line1), "MQTT degraded");
      }
    } else if (v.maint) {
      std::snprintf(line1, sizeof(line1), "Maintenance window");
    } else if (v.routers_total > 0) {
      std::snprintf(line1, sizeof(line1), "%u/%u routers online", unsigned(v.routers_online), unsigned(v.routers_total));
    } else {
      std::snprintf(line1, sizeof(line1), "Network OK");
    }

    // Row 1: Internet & affected router/service (clean labeled columns, no cramped GW:OK WAN:OK)
    if (rtr_err) {
      // List only the routers that are down ("R2 R4"): the four-state string was wider than the
      // 152 px row and was truncated with ".." exactly when several routers were degraded.
      std::snprintf(r1_l, sizeof(r1_l), "Down");
      size_t n = 0;
      for (int i = 0; i < 4 && n + 4 < sizeof(r1_r); ++i) {
        if (v.r_state[i] != 2) continue;
        n += std::snprintf(r1_r + n, sizeof(r1_r) - n, "%sR%d", n ? " " : "", i + 1);
      }
    } else {
      std::snprintf(r1_l, sizeof(r1_l), "Internet");
      const char *inet_st = (v.gw == 2) ? "GW down"
                          : (v.inet == 2) ? "Offline"
                          : (v.dns == 2) ? "DNS err"
                          : (v.inet == 1 ? (v.ts_online ? "OK · TS OK" : "OK") : "--");
      std::snprintf(r1_r, sizeof(r1_r), "%s", inet_st);
    }

    // Row 2: Linux load average (explicitly labeled "Load", never "CPU %") + RAM/Temp
    if (std::isfinite(v.load))
      std::snprintf(r2_l, sizeof(r2_l), "Load %.2f", v.load);
    else
      std::snprintf(r2_l, sizeof(r2_l), "Load --");
    if (v.ram_pct >= 0)
      std::snprintf(r2_r, sizeof(r2_r), "RAM %d%%", int(v.ram_pct));

    // Row 3: LAN interface traffic (clearly distinguished from internet bandwidth)
    char rx[12], tx[12];
    fmt_rate_kbs(v.rx_kbs, rx, sizeof(rx));
    fmt_rate_kbs(v.tx_kbs, tx, sizeof(tx));
    std::snprintf(r3_l, sizeof(r3_l), "LAN traffic");
    std::snprintf(r3_r, sizeof(r3_r), "%s / %s", rx, tx);
  }

  const bool use_t = m_title(line1) <= 132;
  const auto hl = fit_text_width(line1, 132, use_t ? m_title : m_info);
  print(24, 34, 0, use_t, hl.c_str());

  auto draw_kv = [&](int y, const char *l, const char *r) {
    if (!l[0] && !r[0]) return;
    const auto lay = layout_two_col(l, r, 160, 4, 6, m_info);
    if (!lay.left.empty()) print(lay.left_x, y, 0, false, lay.left.c_str());
    if (!lay.right.empty()) print(lay.right_x, y, 1, false, lay.right.c_str());
  };
  draw_kv(58, r1_l, r1_r);
  draw_kv(76, r2_l, r2_r);
  draw_kv(94, r3_l, r3_r);
}

}  // namespace esphome::cgdn1_display
