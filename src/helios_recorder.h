/**
 * @file src/helios_recorder.h
 * @brief Records one streaming session for troubleshooting. Used by Helios Core only.
 *
 * A recording holds measurements and a short list of known events. It never holds
 * PINs, keys, certificates, names, addresses or input, because nothing here receives them.
 */
#pragma once

// standard includes
#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <string_view>

namespace helios::recorder {
  constexpr std::size_t MAX_CLIENT_BYTES = 5 * 1024 * 1024;  ///< Largest recording a device may hand in.

  /**
   * @brief The stream settings written at the top of a recording.
   */
  struct stream_info_t {
    int width;  ///< Video width in pixels.
    int height;  ///< Video height in pixels.
    int fps;  ///< Requested frame rate.
    int bitrate_kbps;  ///< Requested video bitrate.
    int video_format;  ///< 0 = H.264, 1 = HEVC, 2 = AV1.
    bool ten_bit;  ///< Whether the video has 10 bits per color.
  };

  /**
   * @brief What is measured for one sent video frame.
   */
  struct frame_info_t {
    std::int64_t index;  ///< Frame number, the same one the device sees.
    std::size_t bytes;  ///< Encoded size.
    bool key_frame;  ///< Whether it is a key frame.
    std::optional<double> prepare_ms;  ///< Time from capture until sending starts. Empty for a repeated picture.
    std::chrono::steady_clock::duration send_time;  ///< Time spent sending it.
  };

  extern std::atomic_bool active;  ///< True while a recording is being written.

  /**
   * @brief Load the switch from the last run.
   *
   * @param folder Folder that holds the recordings.
   */
  void init(const std::filesystem::path &folder);

  /**
   * @brief Tell whether new sessions are recorded.
   *
   * @return True when the switch is on.
   */
  bool enabled();

  /**
   * @brief Turn recording of new sessions on or off, and remember it.
   *
   * @param on New position of the switch.
   * @return True when it was saved.
   */
  bool set_enabled(bool on);

  /**
   * @brief Give a session that is about to start a recording name. Its clock starts now.
   *
   * @param session Launch-session identifier.
   * @return The name to send to the device, or empty when the switch is off.
   */
  std::string prepare(std::uint32_t session);

  /**
   * @brief Start writing, if the session was given a name.
   *
   * @param session Launch-session identifier.
   * @param info Settings of the stream.
   */
  void begin(std::uint32_t session, const stream_info_t &info);

  /**
   * @brief Finish the recording of a session.
   *
   * @param session Launch-session identifier.
   */
  void end(std::uint32_t session);

  /**
   * @brief Count one sent frame. Only adds numbers in memory; another thread writes the file.
   *
   * @param info Measurements of the frame.
   */
  void frame(const frame_info_t &info);

  /**
   * @brief Count a request from the device for a new key frame.
   */
  void key_frame_request();

  /**
   * @brief Count a report from the device that it missed frames.
   */
  void missed_frames_report();

  /**
   * @brief Save the recording that a device made of the same session.
   *
   * @param name Recording name that prepare() returned earlier.
   * @param content The device's file.
   * @return True when it was saved. False when the name is unknown or the content is not a recording.
   */
  bool store_client(std::string_view name, std::string_view content);

  /**
   * @brief Tell whether a log message may be copied into a recording.
   *
   * @param message Message from the normal log.
   * @return True for messages about capture, encoding and sending that are known to hold nothing private.
   */
  bool is_safe_message(std::string_view message);
}  // namespace helios::recorder
