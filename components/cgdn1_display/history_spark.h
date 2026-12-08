#pragma once

#include <array>
#include <cmath>
#include <cstdint>
#include <cstdlib>

namespace esphome::cgdn1_display {

// Six hours of 15-minute means for one metric, RAM only. No NVS and no heap use.
class HistorySpark {
 public:
  static constexpr int SLOTS = 24;
  static constexpr uint32_t SLOT_MS = 900000;
  static constexpr uint16_t GAP = 0xFFFF;

  HistorySpark() { slots_.fill(GAP); }

  // Call regularly. A non-finite value advances time without recording, which leaves a gap.
  void add(uint32_t now_ms, float value) {
    if (!started_) {
      started_ = true;
      start_ms_ = now_ms;
    }
    const uint32_t steps = (now_ms - start_ms_) / SLOT_MS;  // unsigned arithmetic survives millis() wrap
    if (steps) {
      for (uint32_t i = 0; i < (steps < SLOTS ? steps : SLOTS); i++) {
        push(i == 0 ? current() : GAP);
      }
      start_ms_ += steps * SLOT_MS;
      sum_ = 0;
      count_ = 0;
    }
    if (std::isfinite(value) && value >= 0 && value < 60000 && count_ < 60000) {
      sum_ += value;
      count_++;
    }
  }

  // Oldest first. The last entry is the unfinished current slot.
  std::array<uint16_t, SLOTS> values() const {
    std::array<uint16_t, SLOTS> out{};
    for (int i = 0; i + 1 < SLOTS; i++) out[i] = slots_[i + 1];
    out[SLOTS - 1] = current();
    return out;
  }

  struct Summary { uint16_t low, mean, high; };
  // Lowest, average and highest 15-minute mean in the window; all GAP when nothing was recorded.
  Summary summary() const {
    uint32_t total = 0, count = 0;
    uint16_t low = GAP, high = GAP;
    for (uint16_t v : values()) {
      if (v == GAP) continue;
      if (low == GAP || v < low) low = v;
      if (high == GAP || v > high) high = v;
      total += v;
      count++;
    }
    return {low, count ? static_cast<uint16_t>((total + count / 2) / count) : GAP, high};
  }

  // Highest slot mean in the window, or GAP when nothing was recorded.
  uint16_t peak() const {
    uint16_t best = GAP;
    for (uint16_t v : values())
      if (v != GAP && (best == GAP || v > best)) best = v;
    return best;
  }

 private:
  uint16_t current() const { return count_ ? static_cast<uint16_t>(sum_ / count_ + 0.5f) : GAP; }
  void push(uint16_t v) {
    for (int i = 0; i + 1 < SLOTS; i++) slots_[i] = slots_[i + 1];
    slots_[SLOTS - 1] = v;
  }

  std::array<uint16_t, SLOTS> slots_{};
  uint32_t start_ms_{0};
  float sum_{0};
  uint16_t count_{0};
  bool started_{false};
};

// Draws a gap-preserving sparkline inside [x, x+width) x [y, y+height). min_span stops
// sensor noise from filling the full height.
template<typename Plot>
void draw_sparkline(const std::array<uint16_t, HistorySpark::SLOTS> &values, int x, int y, int width,
                    int height, int min_span, Plot plot) {
  int low = 0xFFFF, high = -1;
  for (uint16_t v : values) {
    if (v == HistorySpark::GAP) continue;
    if (v < low) low = v;
    if (v > high) high = v;
  }
  if (high < 0 || width < 2 || height < 2) return;
  if (high - low < min_span) {
    low -= (min_span - (high - low)) / 2;
    if (low < 0) low = 0;
    high = low + min_span;
  }
  const int span = high > low ? high - low : 1;
  bool previous = false;
  int px = 0, py = 0;
  for (int i = 0; i < HistorySpark::SLOTS; i++) {
    if (values[i] == HistorySpark::GAP) {
      previous = false;
      continue;
    }
    const int cx = x + i * (width - 1) / (HistorySpark::SLOTS - 1);
    const int cy = y + height - 1 - (values[i] - low) * (height - 1) / span;
    if (!previous) {
      plot(cx, cy);
    } else {
      const int dx = cx - px, dy = cy - py;
      const int steps = std::abs(dx) > std::abs(dy) ? std::abs(dx) : std::abs(dy);
      for (int s = 1; s <= steps; s++) plot(px + dx * s / steps, py + dy * s / steps);
    }
    px = cx;
    py = cy;
    previous = true;
  }
}

}  // namespace esphome::cgdn1_display
