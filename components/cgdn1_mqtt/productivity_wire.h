#pragma once

#include "contracts.h"
#include "esphome/components/cgdn1_display/productivity.h"

namespace cgdn1_mqtt {

inline const char *productivity_command(JsonObjectConst root, uint32_t wall, RecentIds &ids, std::string &id,
                                       std::string &command) {
  const uint32_t ts = root["ts"].as<uint32_t>();
  const uint32_t ttl = root["ttl"].as<uint32_t>();
  if (!wall || root.size() != 6 || !root["ts"].is<uint32_t>() || !root["ttl"].is<uint32_t>() ||
      ttl < 1 || ttl > 20 || ts > UINT32_MAX - ttl || !recent(ts, wall, ttl) ||
      root["op"].as<std::string_view>() != "productivity" || !text(root["id"], 32, false, id) ||
      id.size() != 32 || id.find_first_not_of("0123456789abcdef") != std::string::npos ||
      !text(root["command"], 96, false, command)) return nullptr;
  return ids.admit(id, ts + ttl, wall) ? "applied" : "replayed_or_busy";
}

class ProductivityAgenda {
 public:
  bool accept(JsonObjectConst root, uint32_t wall, esphome::cgdn1_productivity::Engine &engine) {
    using namespace esphome::cgdn1_productivity;
    const uint32_t ts = root["ts"].as<uint32_t>();
    if (!wall || !root["ts"].is<uint32_t>() || !recent(ts, wall, 25) ||
        !root["index"].is<unsigned>() || root["index"].as<unsigned>() >= size_t{UPCOMING}) return false;
    const auto index = root["index"].as<unsigned>();
    if (complete_ > wall + 5 || batch_ > wall + 5) complete_ = batch_ = 0;
    if (ts <= complete_ || (index == 0 && ts <= batch_)) return false;
    if (index == 0) {
      batch_ = ts;
      next_ = 0;
      entries_ = {};
    }
    if (ts != batch_ || index != next_) return false;
    if (root.size() != 3) {
      Occurrence value;
      const auto id = root["id"].as<std::string_view>();
      const auto kind = root["kind"].as<std::string_view>();
      if (kind.size() == 8 && kind.substr(0, 7) == "profile" && kind[7] >= '1' && kind[7] <= '8')
        value.profile_slot = kind[7] - '0';
      if (root.size() != 9 || !valid_id(id) || (kind != "alarm" && kind != "reminder" && !value.profile_slot) ||
          !root["due"].is<uint32_t>() || !root["expires"].is<uint32_t>() ||
          !root["title"].is<const char *>() || !root["body"].is<const char *>() ||
          !copy_text(value.id, id) || !copy_text(value.label, root["title"].as<std::string_view>()) ||
          !copy_text(value.body, root["body"].as<std::string_view>())) return false;
      value.category = kind == "alarm" ? Category::Alarm : Category::Reminder;
      value.due = root["due"].as<uint32_t>();
      value.expires = root["expires"].as<uint32_t>();
      if (value.due < ts || value.due > wall + 172800u || value.expires <= value.due ||
          value.expires - value.due > EVENT_GRACE) return false;
      entries_[index] = value;
    }
    if (++next_ != UPCOMING) return false;
    complete_ = ts;
    engine.reconcile(entries_, wall);
    return true;
  }

 private:
  uint32_t batch_{0}, complete_{0};
  unsigned next_{0};
  std::array<esphome::cgdn1_productivity::Occurrence, esphome::cgdn1_productivity::UPCOMING> entries_{};
};

inline esphome::cgdn1_productivity::EventId calendar_occurrence_id(const CalendarEvent &ev) {
  esphome::cgdn1_productivity::EventId id{};
  std::snprintf(id.data(), id.size(), "cal-%s-%08x", ev.id.data(), ev.start);
  return id;
}

// Feed read-only calendar events into the existing productivity agenda engine.
// Repeated updates with the same (event id, start) are idempotent; a dismissed
// reminder stays dismissed unless the event start changes.
inline void sync_calendar_reminders(const Calendar &cal, esphome::cgdn1_productivity::Engine &engine,
                                    uint32_t wall, uint32_t lead_s = 300) {
  using namespace esphome::cgdn1_productivity;
  if (!wall) return;

  std::array<Occurrence, Calendar::MAX_EVENTS> desired{};
  size_t desired_count = 0;
  for (uint8_t i = 0; i < cal.count; ++i) {
    const auto &ev = cal.events[i];
    const uint32_t due = ev.start > lead_s ? ev.start - lead_s : ev.start;
    const uint32_t expires = due + EVENT_GRACE;
    if (due > wall + 172800u || expires <= wall) continue;
    Occurrence occ;
    occ.id = calendar_occurrence_id(ev);
    if (!copy_text(occ.label, ev.title.data())) continue;
    copy_text(occ.body, ev.all_day ? "Calendar all-day" : "Calendar event");
    occ.due = due;
    occ.expires = expires;
    occ.category = Category::Reminder;
    desired[desired_count++] = occ;
  }

  for (auto &existing : engine.agenda) {
    if (!existing.id[0] || existing.disposition != Disposition::Upcoming || existing.due <= wall) continue;
    if (std::string_view(existing.id.data()).rfind("cal-", 0) != 0) continue;
    const auto match = std::find_if(desired.begin(), desired.begin() + desired_count,
                                    [&](const Occurrence &item) { return item.id == existing.id; });
    if (match == desired.begin() + desired_count) {
      existing = {};
      ++engine.revision;
    } else if (existing.label != match->label || existing.body != match->body) {
      existing.label = match->label;
      existing.body = match->body;
      ++engine.revision;
    }
  }

  for (size_t i = 0; i < desired_count; ++i) engine.schedule(desired[i], wall);
}

inline void productivity_sessions(JsonDocument &doc, const esphome::cgdn1_productivity::Engine &engine, uint32_t wall) {
  using namespace esphome::cgdn1_productivity;
  doc["v"] = 1;
  doc["ts"] = wall;
  doc["rev"] = engine.revision;
  auto sessions = doc["sessions"].to<JsonArray>();
  const auto add = [&](const Session &session) {
    auto values = sessions.add<JsonArray>();
    values.add(static_cast<unsigned>(session.state));
    values.add(session.elapsed / 1000);
    values.add(session.total / 1000);
    values.add(session.label.data());
  };
  for (const auto &timer : engine.timers) add(timer);
  add(engine.stopwatch);
  add(engine.focus);
  doc["phase"] = static_cast<unsigned>(engine.phase);
  doc["cycle"] = engine.cycle;
  auto laps = doc["laps_ms"].to<JsonArray>();
  for (unsigned i = 0; i < engine.lap_count; ++i) laps.add(engine.lap_totals[i]);
  auto policies = doc["policy"].to<JsonArray>();
  for (const auto &p : engine.policy) policies.add((p.enabled ? 1 : 0) | (p.oled ? 2 : 0) | (p.led ? 4 : 0) | (p.wake ? 8 : 0));
}

inline void productivity_events(JsonDocument &doc, const esphome::cgdn1_productivity::Engine &engine, uint32_t wall) {
  using namespace esphome::cgdn1_productivity;
  doc["v"] = 1;
  doc["ts"] = wall;
  doc["rev"] = engine.revision;
  auto events = doc["events"].to<JsonArray>();
  for (const auto &item : engine.agenda) {
    if (!item.id[0] || item.disposition == Disposition::Expired) continue;
    auto values = events.add<JsonArray>();
    values.add(item.id.data());
    values.add(item.due);
    values.add(static_cast<unsigned>(item.disposition));
    values.add(static_cast<unsigned>(item.category));
  }
}

}  // namespace cgdn1_mqtt
