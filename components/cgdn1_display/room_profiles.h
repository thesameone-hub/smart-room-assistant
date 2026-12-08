#pragma once

#include <array>
#include <cstdint>
#include <string>
#include <string_view>

namespace room_profiles {
enum Field { CO2, PM25, BRIGHTNESS, HOME, ROTATE, EFFECT, FOCUS_RGB, FOCUS_COLOUR, START, END, QUIET, NOTIFY, PRODUCTIVITY, AUTOMATION, COUNT };
struct Range { int low, high, step; };
constexpr Range ranges[] = {{800,1400,50}, {15,50,5}, {1,6,1}, {0,17,1}, {0,1,1}, {0,3,1}, {0,16777215,1}, {0,1,1}, {0,1439,1}, {0,1439,1}, {0,1,1}, {0,1,1}, {0,4,1}, {0,1,1}};

// Schema 1 has a fixed field order. A dash leaves ownership with the current setting.
struct Values : std::array<int32_t, COUNT> {
  Values() { fill(-1); }
  std::string encode() const {
    std::string out;
    for (int v : *this) {
      if (!out.empty()) out += ',';
      out += v < 0 ? "-" : std::to_string(v);
    }
    return out;
  }
  bool decode(std::string_view text) {
    Values next;
    for (size_t i = 0; i < COUNT; ++i) {
      auto comma = text.find(',');
      if ((comma == text.npos) != (i == COUNT - 1)) return false;
      auto token = text.substr(0, comma);
      if (token != "-") {
        if (token.empty() || token.size() > 8 || (token.size() > 1 && token.front() == '0')) return false;
        int v = 0;
        for (char c : token) {
          if (c < '0' || c > '9') return false;
          v = v * 10 + (c - '0');
        }
        auto r = ranges[i];
        if (v < r.low || v > r.high || (v-r.low) % r.step) return false;
        next[i] = v;
      }
      if (comma != text.npos) text.remove_prefix(comma+1);
    }
    *this = next;
    return true;
  }
  uint32_t mismatch(const Values &actual) const {
    uint32_t mask = 0;
    for (size_t i = 0; i < size(); ++i)
      if ((*this)[i] >= 0 && (*this)[i] != actual[i]) mask |= 1u << i;
    return mask;
  }
};

struct Profile { std::string name; Values values; };
struct Library {
  std::array<Profile, 8> slots{};
  Values live, last_applied;
  uint32_t overrides{0};
  std::string cause;
  uint32_t failed{0}, sequence{0};
  int active{0};
  bool rules_enabled{true};
};
}  // namespace room_profiles
