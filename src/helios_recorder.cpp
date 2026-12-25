/**
 * @file src/helios_recorder.cpp
 * @brief Definitions for recording a streaming session. Used by Helios Core only.
 */
// standard includes
#include <algorithm>
#include <condition_variable>
#include <ctime>
#include <format>
#include <fstream>
#include <mutex>
#include <random>
#include <system_error>
#include <thread>
#include <utility>
#include <vector>

// lib includes
#include <boost/log/attributes/value_extraction.hpp>
#include <boost/log/core.hpp>
#include <boost/log/sinks/basic_sink_backend.hpp>
#include <boost/log/sinks/sync_frontend.hpp>
#include <boost/smart_ptr/make_shared.hpp>

#ifdef _WIN32
  #include <Windows.h>
#endif

// local includes
#include "helios_recorder.h"

using namespace std::literals;

namespace helios::recorder {
  std::atomic_bool active {false};

  namespace {
    using clock_type = std::chrono::steady_clock;
    namespace fs = std::filesystem;

    constexpr std::size_t KEEP = 20;  // Files, so ten sessions with both sides.
    constexpr std::size_t NAME_LENGTH = 24;  // 2026-12-25_10-02-43_ab12
    constexpr auto HOST_SUFFIX = "_helios.csv"sv;
    constexpr auto CLIENT_SUFFIX = "_selene.csv"sv;
    constexpr auto COLUMNS =
      "seconds,frame,fps,key_frames,prepare_ms,prepare_max_ms,send_ms,send_max_ms,mbps,"
      "key_frame_requests,missed_frame_reports,pc_cpu_percent,event\n"sv;

    // Known beginnings of messages about capture, encoding and sending. Everything else stays out:
    // other messages can hold addresses, device names, commands or what someone typed.
    constexpr std::string_view SAFE_MESSAGES[] {
      "Active GPU has HAGS "sv,
      "Adjusted capture rate to "sv,
      "Broadcast audio failed "sv,
      "Broadcast video failed "sv,
      "Capture format "sv,
      "Capture size changed "sv,
      "Color coding: "sv,
      "Color depth: "sv,
      "Could not send a frame for encoding"sv,
      "Couldn't acquire next frame "sv,
      "Couldn't encode audio"sv,
      "Couldn't find any working encoder"sv,
      "Creating encoder "sv,
      "Desktop format "sv,
      "Desktop resolution "sv,
      "Display refresh rate "sv,
      "DuplicateOutput"sv,
      "Encoder "sv,
      "Error while releasing duplication frame "sv,
      "Failed to create timer"sv,
      "Hang detected!"sv,
      "Initial Ping Timeout"sv,
      "Minimum FPS target set to "sv,
      "NvEnc"sv,
      "Requested frame rate "sv,
      "Skipping FEC for abnormally large encoded frame "sv,
      "Streaming bitrate is "sv,
      "Unrecognized capture status "sv,
      "Using high GPU priority"sv,
      "Using realtime GPU priority"sv,
    };

    struct pending_t {
      std::uint32_t session;
      std::string name;
      clock_type::time_point zero;
    };

    struct second_t {
      std::int64_t last_frame = 0;
      std::size_t bytes = 0;
      int frames = 0;
      int key_frames = 0;
      int prepared = 0;
      double prepare_total = 0;
      double prepare_max = 0;
      double send_total = 0;
      double send_max = 0;
      int key_frame_requests = 0;
      int missed_frame_reports = 0;
    };

    struct event_t {
      clock_type::time_point time;
      std::string text;
    };

    std::mutex control_mutex;  // Guards the switch, the pending session and starting or ending a recording.
    fs::path recordings;
    bool switched_on = false;
    std::optional<pending_t> pending;
    std::uint32_t recorded_session = 0;

    std::mutex data_mutex;  // Guards the numbers of the current second. Held for a few additions only.
    second_t current;
    std::vector<event_t> events;

    std::jthread writer;  // Last, so that it has stopped before the data above goes away.

    void add_event(std::string text) {
      // A message that repeats on every frame must not fill the disk.
      std::lock_guard lock {data_mutex};
      if (events.size() < 20) {
        events.push_back({clock_type::now(), std::move(text)});
      }
    }

    // One line of printable text without quotes, so that it is always one valid CSV cell.
    std::string clean(std::string_view text) {
      std::string result {text.substr(0, std::min(text.find('\n'), std::size_t {200}))};
      std::ranges::replace_if(result, [](unsigned char c) {
        return c < ' ' || c > '~' || c == '"';
      },
                              ' ');
      return result;
    }

    class log_backend_t: public boost::log::sinks::basic_sink_backend<boost::log::sinks::concurrent_feeding> {
    public:
      void consume(const boost::log::record_view &record) {
        const auto message = boost::log::extract<std::string>("Message", record);
        if (message && is_safe_message(*message)) {
          add_event(clean(*message));
        }
      }
    };

    using log_sink_t = boost::log::sinks::synchronous_sink<log_backend_t>;
    boost::shared_ptr<log_sink_t> log_sink;

    // How busy the whole PC was since the last call.
    class cpu_meter_t {
    public:
      std::string percent() {
#ifdef _WIN32
        FILETIME idle_time;
        FILETIME kernel_time;
        FILETIME user_time;
        if (!GetSystemTimes(&idle_time, &kernel_time, &user_time)) {
          return {};
        }
        const auto idle = number(idle_time);
        const auto total = number(kernel_time) + number(user_time);  // Kernel time includes idle time.
        const auto idle_part = idle - last_idle;
        const auto total_part = total - last_total;
        last_idle = idle;
        last_total = total;
        if (total_part == 0) {
          return {};
        }
        return std::format("{:.0f}", 100. * (1. - static_cast<double>(idle_part) / static_cast<double>(total_part)));
#else
        return {};
#endif
      }

    private:
#ifdef _WIN32
      static std::uint64_t number(const FILETIME &time) {
        return static_cast<std::uint64_t>(time.dwHighDateTime) << 32 | time.dwLowDateTime;
      }
#endif
      std::uint64_t last_idle = 0;
      std::uint64_t last_total = 0;
    };

    void write_loop(const std::stop_token &stop, std::ofstream file, clock_type::time_point zero) {
      const auto seconds = [&](clock_type::time_point time) {
        return std::chrono::duration<double>(time - zero).count();
      };
      std::mutex wait_mutex;
      std::condition_variable_any wake;
      cpu_meter_t cpu;
      cpu.percent();
      auto last = clock_type::now();
      auto next = last;
      bool stopping = false;
      while (!stopping) {
        next += 1s;
        {
          std::unique_lock lock {wait_mutex};
          stopping = wake.wait_until(lock, stop, next, [&] {
            return stop.stop_requested();
          });
        }

        second_t numbers;
        std::vector<event_t> happened;
        {
          std::lock_guard lock {data_mutex};
          numbers = std::exchange(current, {});
          happened = std::exchange(events, {});
        }
        for (const auto &event : happened) {
          file << std::format("{:.3f},,,,,,,,,,,,\"{}\"\n", seconds(event.time), event.text);
        }

        const auto now = clock_type::now();
        const auto length = std::chrono::duration<double>(now - last).count();
        last = now;
        if (length < 0.1) {
          continue;
        }
        const auto average = [](double total, int count) {
          return count ? std::format("{:.2f}", total / count) : ""s;
        };
        file << std::format(
          "{:.3f},{},{:.1f},{},{},{:.2f},{},{:.2f},{:.2f},{},{},{},\n",
          seconds(now),
          numbers.frames ? std::to_string(numbers.last_frame) : ""s,
          numbers.frames / length,
          numbers.key_frames,
          average(numbers.prepare_total, numbers.prepared),
          numbers.prepare_max,
          average(numbers.send_total, numbers.frames),
          numbers.send_max,
          static_cast<double>(numbers.bytes) * 8 / 1e6 / length,
          numbers.key_frame_requests,
          numbers.missed_frame_reports,
          cpu.percent()
        );
        file.flush();
      }
      file << std::format("{:.3f},,,,,,,,,,,,\"Session ended\"\n", seconds(clock_type::now()));
    }

    bool is_name(std::string_view name) {
      return name.size() == NAME_LENGTH && std::ranges::all_of(name, [](char c) {
               return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || c == '-' || c == '_';
             });
    }

    std::string new_name() {
      const auto now = std::time(nullptr);
      const auto local = *std::localtime(&now);
      return std::format(
        "{:04}-{:02}-{:02}_{:02}-{:02}-{:02}_{:04x}",
        local.tm_year + 1900,
        local.tm_mon + 1,
        local.tm_mday,
        local.tm_hour,
        local.tm_min,
        local.tm_sec,
        std::random_device {}() & 0xFFFF
      );
    }

    // The names start with the date, so sorting them puts the oldest first.
    void delete_oldest() {
      std::error_code error;
      std::vector<fs::path> files;
      for (const auto &entry : fs::directory_iterator {recordings, error}) {
        if (entry.path().extension() == ".csv") {
          files.push_back(entry.path());
        }
      }
      std::ranges::sort(files);
      for (std::size_t i = 0; i + KEEP <= files.size(); ++i) {
        fs::remove(files[i], error);
      }
    }

    void finish_locked() {
      if (!writer.joinable()) {
        return;
      }
      active = false;
      boost::log::core::get()->remove_sink(log_sink);
      log_sink.reset();
      writer.request_stop();
      writer.join();
      recorded_session = 0;
    }
  }  // namespace

  bool is_safe_message(std::string_view message) {
    return std::ranges::any_of(SAFE_MESSAGES, [&](std::string_view start) {
      return message.starts_with(start);
    });
  }

  void init(const fs::path &folder) {
    std::lock_guard lock {control_mutex};
    std::error_code error;
    recordings = folder;
    switched_on = fs::exists(recordings / "on", error);
  }

  bool enabled() {
    std::lock_guard lock {control_mutex};
    return switched_on;
  }

  bool set_enabled(bool on) {
    std::lock_guard lock {control_mutex};
    std::error_code error;
    if (on) {
      fs::create_directories(recordings, error);
      if (!std::ofstream {recordings / "on"}) {
        return false;
      }
    } else if (fs::remove(recordings / "on", error); error) {
      return false;
    }
    switched_on = on;
    return true;
  }

  std::string prepare(std::uint32_t session) {
    std::lock_guard lock {control_mutex};
    pending.reset();
    if (!switched_on) {
      return {};
    }
    pending = {session, new_name(), clock_type::now()};
    return pending->name;
  }

  void begin(std::uint32_t session, const stream_info_t &info) {
    std::lock_guard lock {control_mutex};
    if (!pending || pending->session != session) {
      return;
    }
    // The same device can reconnect before its old session has ended.
    finish_locked();

    std::error_code error;
    fs::create_directories(recordings, error);
    delete_oldest();
    std::ofstream file {recordings / (pending->name + std::string {HOST_SUFFIX}), std::ios::binary};
    if (!file) {
      pending.reset();
      return;
    }
    constexpr std::string_view formats[] {"H.264"sv, "HEVC"sv, "AV1"sv};
    file << "# Helios recording 1, side: PC, session: " << pending->name << '\n'
         << std::format(
              "# Stream: {}x{}, {} FPS, {} kbps, {}, {}-bit\n",
              info.width,
              info.height,
              info.fps,
              info.bitrate_kbps,
              info.video_format >= 0 && info.video_format < 3 ? formats[info.video_format] : "unknown"sv,
              info.ten_bit ? 10 : 8
            )
         << "# Second 0 and the frame numbers are the same in both files of a session\n"
         << COLUMNS;

    {
      std::lock_guard data_lock {data_mutex};
      current = {};
      events.clear();
    }
    recorded_session = session;
    writer = std::jthread {write_loop, std::move(file), pending->zero};
    pending.reset();
    log_sink = boost::make_shared<log_sink_t>(boost::make_shared<log_backend_t>());
    // Debug messages can hold typed keys and certificates. This keeps them away from here entirely.
    log_sink->set_filter([](const boost::log::attribute_value_set &values) {
      const auto severity = boost::log::extract<int>("Severity", values);
      return severity && *severity >= 2;
    });
    boost::log::core::get()->add_sink(log_sink);
    active = true;
  }

  void end(std::uint32_t session) {
    std::lock_guard lock {control_mutex};
    if (recorded_session == session) {
      finish_locked();
    }
  }

  void frame(const frame_info_t &info) {
    if (!active) {
      return;
    }
    const auto send_ms = std::chrono::duration<double, std::milli>(info.send_time).count();
    std::lock_guard lock {data_mutex};
    current.last_frame = info.index;
    current.bytes += info.bytes;
    ++current.frames;
    current.key_frames += info.key_frame;
    if (info.prepare_ms) {
      ++current.prepared;
      current.prepare_total += *info.prepare_ms;
      current.prepare_max = std::max(current.prepare_max, *info.prepare_ms);
    }
    current.send_total += send_ms;
    current.send_max = std::max(current.send_max, send_ms);
  }

  void key_frame_request() {
    if (active) {
      std::lock_guard lock {data_mutex};
      ++current.key_frame_requests;
    }
  }

  void missed_frames_report() {
    if (active) {
      std::lock_guard lock {data_mutex};
      ++current.missed_frame_reports;
    }
  }

  bool store_client(std::string_view name, std::string_view content) {
    if (!is_name(name) || content.size() > MAX_CLIENT_BYTES || !content.starts_with("# Selene recording "sv) ||
        !std::ranges::all_of(content, [](char c) {
          return c == '\n' || (c >= ' ' && c <= '~');
        })) {
      return false;
    }
    std::lock_guard lock {control_mutex};
    std::error_code error;
    const std::string text {name};
    if (!fs::exists(recordings / (text + std::string {HOST_SUFFIX}), error)) {
      return false;
    }
    std::ofstream file {recordings / (text + std::string {CLIENT_SUFFIX}), std::ios::binary};
    file << content;
    file.close();
    return !file.fail();
  }
}  // namespace helios::recorder
