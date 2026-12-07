#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <string>
#include <string_view>

namespace cgdn1_mqtt {

constexpr size_t PAGES_RESULT_MAX_BYTES = 512;

struct PagesResultFields {
  uint32_t ts{0};
  std::string_view id{};
  std::string_view op{};
  std::string_view status{};
  int page{0};
  int home{0};
  uint32_t visible{0};
  uint32_t rotate{0};
  int return_minutes{0};
  std::string_view order{};
  int style{0};
  int fields{0};
  int row{0};
  int battery{0};
  bool format24{false};
  bool rotation_on{false};
  int seconds{0};
  int shift{0};
  int dim{0};
  std::string_view sensors{};
  uint32_t effective{0};
  int p_mode{0};
  std::string_view storage{};
  bool night{false};
  std::string_view reason{};
  uint32_t dismissed{0};
  uint32_t snoozed_pages{0};
};

inline void append_json_string(std::string &out, std::string_view value) {
  static constexpr char HEX[] = "0123456789abcdef";
  out.push_back('"');
  for (char c : value) {
    const unsigned char u = static_cast<unsigned char>(c);
    if (c == '"' || c == '\\') {
      out.push_back('\\');
      out.push_back(c);
    } else if (u < 0x20u) {
      out.append("\\u00");
      out.push_back(HEX[u >> 4]);
      out.push_back(HEX[u & 0x0Fu]);
    } else {
      out.push_back(c);
    }
  }
  out.push_back('"');
}

// Compact pages control result (<= 512 B worst-case; expanded by Router control.uc).
// Key map: p=page h=home vi=visible ro=rotate rm=return_minutes o=order st=style
// f=fields rw=row b=battery f2=format24 rn=rotation_on sc=seconds sh=shift dm=dim
// s=sensors ef=effective pm=p_mode sg=storage ng=night rs=reason ds=dismissed
// sn=snoozed_pages.
inline std::string format_pages_result(const PagesResultFields &f) {
  std::string out;
  out.reserve(480);
  char buf[160];

  int n = std::snprintf(buf, sizeof(buf), "{\"v\":1,\"ts\":%lu,\"id\":", static_cast<unsigned long>(f.ts));
  if (n > 0) out.append(buf, static_cast<size_t>(n));
  append_json_string(out, f.id);

  out.append(",\"op\":");
  append_json_string(out, f.op);

  out.append(",\"status\":");
  append_json_string(out, f.status);

  n = std::snprintf(buf, sizeof(buf),
                    ",\"p\":%d,\"h\":%d,\"vi\":%lu,\"ro\":%lu,\"rm\":%d,\"o\":",
                    f.page, f.home, static_cast<unsigned long>(f.visible),
                    static_cast<unsigned long>(f.rotate), f.return_minutes);
  if (n > 0) out.append(buf, static_cast<size_t>(n));
  append_json_string(out, f.order);

  n = std::snprintf(buf, sizeof(buf),
                    ",\"st\":%d,\"f\":%d,\"rw\":%d,\"b\":%d,\"f2\":%s,\"rn\":%s,\"sc\":%d,\"sh\":%d,\"dm\":%d,\"s\":",
                    f.style, f.fields, f.row, f.battery,
                    f.format24 ? "true" : "false", f.rotation_on ? "true" : "false",
                    f.seconds, f.shift, f.dim);
  if (n > 0) out.append(buf, static_cast<size_t>(n));
  append_json_string(out, f.sensors);

  n = std::snprintf(buf, sizeof(buf), ",\"ef\":%lu,\"pm\":%d,\"sg\":",
                    static_cast<unsigned long>(f.effective), f.p_mode);
  if (n > 0) out.append(buf, static_cast<size_t>(n));
  append_json_string(out, f.storage);

  n = std::snprintf(buf, sizeof(buf), ",\"ng\":%s,\"rs\":", f.night ? "true" : "false");
  if (n > 0) out.append(buf, static_cast<size_t>(n));
  append_json_string(out, f.reason);

  n = std::snprintf(buf, sizeof(buf), ",\"ds\":%lu,\"sn\":%lu}",
                    static_cast<unsigned long>(f.dismissed),
                    static_cast<unsigned long>(f.snoozed_pages));
  if (n > 0) out.append(buf, static_cast<size_t>(n));

  return out;
}

}  // namespace cgdn1_mqtt
