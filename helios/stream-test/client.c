/**
 * A Moonlight client without a window, for testing a Sunshine or Helios Core.
 *
 * Moonlight's own library (moonlight-common-c) makes the connection. This file only decodes what arrives,
 * sends a little input and prints one line of JSON with what happened. run.py pairs, launches and judges.
 *
 * Usage: stream-client <address> <appversion> <gfeversion> <codec modes> <session url> <key, 32 hex digits> <key id>
 *                      <seconds> <file for one raw picture per second>
 */
#include <Limelight.h>
#include <inttypes.h>
#include <libavcodec/avcodec.h>
#include <libavutil/time.h>
#include <opus_multistream.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { WIDTH = 1280, HEIGHT = 720, FPS = 60, BITRATE = 10000 };

static AVCodecContext *decoder;
static AVFrame *picture;
static AVPacket *packet;
static FILE *pictures;
static OpusMSDecoder *audio_decoder;
static int audio_channels;

static struct {
  int received, decoded, decode_failures, wrong_size, key_frames, lost_frames, last_number;
  int64_t first_us, last_us, longest_gap_us, bytes, saved_second;
  uint64_t receive_us, host_latency, host_latency_frames;
} video;

static struct {
  int received, decoded, decode_failures, peak;
  int64_t samples;
} audio;

static atomic_int terminated;
static atomic_int termination_code;
static int failed_stage, failed_code;

static void save_picture(int64_t second) {
  // Planar YUV, 8 bits, without padding. run.py looks at it.
  for (int plane = 0; plane < 3; plane++) {
    int divide = plane ? 2 : 1;
    for (int y = 0; y < HEIGHT / divide; y++) {
      fwrite(picture->data[plane] + (ptrdiff_t) y * picture->linesize[plane], 1, WIDTH / divide, pictures);
    }
  }
  video.saved_second = second;
}

static void take_pictures(void) {
  while (avcodec_receive_frame(decoder, picture) == 0) {
    bool planar = picture->format == AV_PIX_FMT_YUV420P || picture->format == AV_PIX_FMT_YUVJ420P;
    if (picture->decode_error_flags || (picture->flags & AV_FRAME_FLAG_CORRUPT)) {
      video.decode_failures++;
    } else if (picture->width != WIDTH || picture->height != HEIGHT || !planar) {
      video.wrong_size++;
    } else {
      int64_t now = av_gettime_relative();
      if (!video.first_us) {
        video.first_us = now;
        video.saved_second = -1;
      } else if (now - video.last_us > video.longest_gap_us) {
        video.longest_gap_us = now - video.last_us;
      }
      video.last_us = now;
      video.decoded++;
      int64_t second = (now - video.first_us) / 1000000;
      if (second != video.saved_second) {
        save_picture(second);
      }
    }
  }
}

static int video_setup(int format, int width, int height, int rate, void *context, int flags) {
  const AVCodec *codec = avcodec_find_decoder(AV_CODEC_ID_H264);
  decoder = codec ? avcodec_alloc_context3(codec) : NULL;
  picture = av_frame_alloc();
  packet = av_packet_alloc();
  if (format != VIDEO_FORMAT_H264 || !decoder || !picture || !packet) {
    return -1;
  }
  decoder->flags |= AV_CODEC_FLAG_LOW_DELAY;
  decoder->err_recognition = AV_EF_EXPLODE;  // Report damaged video instead of hiding it.
  decoder->thread_count = 1;
  return avcodec_open2(decoder, codec, NULL);
}

static int video_submit(PDECODE_UNIT unit) {
  video.received++;
  video.bytes += unit->fullLength;
  video.receive_us += unit->enqueueTimeUs - unit->receiveTimeUs;
  video.key_frames += unit->frameType == FRAME_TYPE_IDR;
  if (unit->frameHostProcessingLatency) {
    video.host_latency += unit->frameHostProcessingLatency;
    video.host_latency_frames++;
  }
  if (video.last_number && unit->frameNumber > video.last_number + 1) {
    video.lost_frames += unit->frameNumber - video.last_number - 1;
  }
  video.last_number = unit->frameNumber;

  if (av_new_packet(packet, unit->fullLength) < 0) {
    return DR_NEED_IDR;
  }
  int offset = 0;
  for (PLENTRY part = unit->bufferList; part; part = part->next) {
    memcpy(packet->data + offset, part->data, part->length);
    offset += part->length;
  }
  int result = avcodec_send_packet(decoder, packet);
  av_packet_unref(packet);
  if (result < 0) {
    video.decode_failures++;
    return DR_NEED_IDR;
  }
  take_pictures();
  return DR_OK;
}

static int audio_init(int configuration, const POPUS_MULTISTREAM_CONFIGURATION opus, void *context, int flags) {
  int error;
  audio_channels = opus->channelCount;
  audio_decoder = opus_multistream_decoder_create(opus->sampleRate, opus->channelCount, opus->streams, opus->coupledStreams, opus->mapping, &error);
  return error;
}

static void audio_sample(char *data, int length) {
  static opus_int16 sound[5760 * AUDIO_CONFIGURATION_MAX_CHANNEL_COUNT];
  if (!data) {
    return;  // The library reports a lost packet this way.
  }
  audio.received++;
  int samples = opus_multistream_decode(audio_decoder, (const unsigned char *) data, length, sound, 5760, 0);
  if (samples <= 0) {
    audio.decode_failures++;
    return;
  }
  audio.decoded++;
  audio.samples += samples;
  for (int i = 0; i < samples * audio_channels; i++) {
    if (abs(sound[i]) > audio.peak) {
      audio.peak = abs(sound[i]);
    }
  }
}

static void stage_failed(int stage, int code) {
  failed_stage = stage;
  failed_code = code;
}

static void connection_ended(int code) {
  atomic_store(&termination_code, code);
  atomic_store(&terminated, 1);
}

static void log_line(const char *format, ...) {
  va_list arguments;
  va_start(arguments, format);
  vfprintf(stderr, format, arguments);
  va_end(arguments);
}

/// When each step of the input is sent, in seconds. An engine can need more than 5 seconds to create a controller
/// and handle no other input meanwhile, so each controller gets time.
enum { SWEEP = 20 };
static const double input_seconds[] = {3, 4, 5, 6, 8, 8.1, 14.5, 16, 23, 23, 26, 26};
enum { INPUT_STEPS = sizeof(input_seconds) / sizeof(input_seconds[0]) };
static double sent_at[INPUT_STEPS];

/// Right after the first controller, the mouse goes from left to right in 20 steps, 100 ms apart.
static double sweep_sent_at[SWEEP];
static int sweep_x(int step) {
  return 300 + 10 * step;
}

/// Sends input that run.py looks for on the PC. Returns how many events the library did not accept.
/// Controller 0 is a PlayStation one, which any Windows can read. Controller 1 is an Xbox one, as with a Switch,
/// but not every Windows Server has the driver that games read it with.
static int send_input(int step) {
  sent_at[step] = (double) av_gettime() / 1e6;
  switch (step) {
    case 0:
      return !!LiSendMousePositionEvent(WIDTH / 2, HEIGHT / 2, WIDTH, HEIGHT);
    case 1:
      return !!LiSendMouseMoveEvent(100, 50);
    case 2:
      return !!LiSendKeyboardEvent((short) 0x8087, KEY_ACTION_DOWN, 0);  // F24: no program reacts to it.
    case 3:
      return !!LiSendKeyboardEvent((short) 0x8087, KEY_ACTION_UP, 0);
    case 4:
      return !!LiSendControllerArrivalEvent(0, 1, LI_CTYPE_PS, 0xFFFF, LI_CCAP_ANALOG_TRIGGERS);
    case 5:
      return !!LiSendKeyboardEvent((short) 0x8086, KEY_ACTION_DOWN, 0);  // F23, while the controller connects.
    case 6:
      return !!LiSendKeyboardEvent((short) 0x8086, KEY_ACTION_UP, 0);
    case 7:
      return !!LiSendControllerArrivalEvent(1, 3, LI_CTYPE_XBOX, 0xFFFF, LI_CCAP_ANALOG_TRIGGERS);
    case 8:
    case 9:
      return !!LiSendMultiControllerEvent((short) (step - 8), 3, A_FLAG, 0, 255, 20000, -20000, 0, 0);
    case 10:
    case 11:
      return !!LiSendMultiControllerEvent((short) (step - 10), 3, 0, 0, 0, 0, 0, 0, 0);
    default:
      return 0;
  }
}

int main(int argc, char **argv) {
  if (argc != 10 || strlen(argv[6]) != 32) {
    fprintf(stderr, "See the top of client.c for the arguments\n");
    return 2;
  }
  int seconds = atoi(argv[8]);
  pictures = fopen(argv[9], "wb");
  if (!pictures) {
    return 2;
  }

  SERVER_INFORMATION server;
  LiInitializeServerInformation(&server);
  server.address = argv[1];
  server.serverInfoAppVersion = argv[2];
  server.serverInfoGfeVersion = argv[3];
  server.serverCodecModeSupport = atoi(argv[4]);
  server.rtspSessionUrl = argv[5];

  // The same choices as Moonlight-Switch, but only H.264: a machine without a graphics card can't encode more.
  STREAM_CONFIGURATION stream;
  LiInitializeStreamConfiguration(&stream);
  stream.width = WIDTH;
  stream.height = HEIGHT;
  stream.fps = FPS;
  stream.bitrate = BITRATE;
  stream.packetSize = 1392;
  stream.streamingRemotely = STREAM_CFG_LOCAL;
  stream.audioConfiguration = AUDIO_CONFIGURATION_STEREO;
  stream.supportedVideoFormats = VIDEO_FORMAT_H264;
  stream.encryptionFlags = ENCFLG_ALL;
  for (int i = 0; i < 16; i++) {
    unsigned int byte;
    sscanf(argv[6] + i * 2, "%2x", &byte);
    stream.remoteInputAesKey[i] = (char) byte;
  }
  uint32_t key_id = (uint32_t) atoi(argv[7]);
  for (int i = 0; i < 4; i++) {
    stream.remoteInputAesIv[i] = (char) (key_id >> (24 - i * 8));
  }

  CONNECTION_LISTENER_CALLBACKS listener;
  LiInitializeConnectionCallbacks(&listener);
  listener.stageFailed = stage_failed;
  listener.connectionTerminated = connection_ended;
  listener.logMessage = log_line;
  DECODER_RENDERER_CALLBACKS renderer;
  LiInitializeVideoCallbacks(&renderer);
  renderer.setup = video_setup;
  renderer.submitDecodeUnit = video_submit;
  AUDIO_RENDERER_CALLBACKS speaker;
  LiInitializeAudioCallbacks(&speaker);
  speaker.init = audio_init;
  speaker.decodeAndPlaySample = audio_sample;
  speaker.capabilities = CAPABILITY_SUPPORTS_ARBITRARY_AUDIO_DURATION;

  int64_t started = av_gettime_relative();
  int result = LiStartConnection(&server, &stream, &listener, &renderer, &speaker, NULL, 0, NULL, 0);
  int64_t connected = av_gettime_relative();
  int input_step = 0, sweep_step = 0, input_refused = 0;
  uint32_t rtt = 0, rtt_variance = 0;
  RTP_VIDEO_STATS video_packets = {0};
  RTP_AUDIO_STATS audio_packets = {0};
  double connected_seconds = 0;
  if (result == 0) {
    while (!atomic_load(&terminated) && av_gettime_relative() - connected < seconds * INT64_C(1000000)) {
      av_usleep(5000);
      if (sweep_step < SWEEP && av_gettime_relative() - connected > (int64_t) ((8.05 + 0.1 * sweep_step) * 1e6)) {
        sweep_sent_at[sweep_step] = (double) av_gettime() / 1e6;
        input_refused += !!LiSendMousePositionEvent((short) sweep_x(sweep_step), HEIGHT / 2, WIDTH, HEIGHT);
        sweep_step++;
      }
      if (input_step < INPUT_STEPS && av_gettime_relative() - connected > (int64_t) (input_seconds[input_step] * 1e6)) {
        input_refused += send_input(input_step++);
      }
    }
    connected_seconds = (double) (av_gettime_relative() - connected) / 1e6;
    LiGetEstimatedRttInfo(&rtt, &rtt_variance);
    video_packets = *LiGetRTPVideoStats();
    audio_packets = *LiGetRTPAudioStats();
    LiStopConnection();
  }
  fclose(pictures);

  double span = (double) (video.last_us - video.first_us) / 1e6;
  printf("{\"client\": {\"version\": \"%s\", \"libavcodec\": \"%u.%u.%u\", \"opus\": \"%s\"}, ", CLIENT_VERSION,
         AV_VERSION_MAJOR(avcodec_version()), AV_VERSION_MINOR(avcodec_version()), AV_VERSION_MICRO(avcodec_version()), opus_get_version_string());
  printf("\"connection\": {\"result\": %d, \"failed_stage\": \"%s\", \"failed_code\": %d, \"connect_seconds\": %.2f, \"connected_seconds\": %.2f, "
         "\"ended_by_engine\": %s, \"end_code\": %d, \"round_trip_ms\": %u}, ",
         result, failed_stage ? LiGetStageName(failed_stage) : "", failed_code, (double) (connected - started) / 1e6, connected_seconds,
         atomic_load(&terminated) ? "true" : "false", atomic_load(&termination_code), rtt);
  printf("\"video\": {\"packets_received\": %u, \"repair_packets_received\": %u, \"packets_repaired\": %u, \"repair_failures\": %u, "
         "\"packets_out_of_order\": %u, \"packets_invalid\": %u, \"frames_received\": %d, \"frames_decoded\": %d, \"decode_failures\": %d, "
         "\"frames_wrong_size\": %d, \"frames_lost\": %d, \"key_frames\": %d, \"seconds\": %.2f, \"frames_per_second\": %.1f, "
         "\"longest_gap_ms\": %.1f, \"megabits_per_second\": %.2f, \"engine_ms_per_frame\": %.1f, \"receive_ms_per_frame\": %.2f}, ",
         video_packets.packetCountVideo, video_packets.packetCountFec, video_packets.packetCountFecRecovered, video_packets.packetCountFecFailed,
         video_packets.packetCountOOS, video_packets.packetCountInvalid, video.received, video.decoded, video.decode_failures, video.wrong_size,
         video.lost_frames, video.key_frames, span, span > 0 ? (video.decoded - 1) / span : 0, (double) video.longest_gap_us / 1000,
         span > 0 ? (double) video.bytes * 8 / 1e6 / span : 0,
         video.host_latency_frames ? (double) video.host_latency / 10 / (double) video.host_latency_frames : 0,
         video.received ? (double) video.receive_us / 1000 / video.received : 0);
  printf("\"audio\": {\"packets_received\": %u, \"packets_repaired\": %u, \"blocks_received\": %d, \"blocks_decoded\": %d, "
         "\"decode_failures\": %d, \"seconds\": %.2f, \"loudest\": %d}, ",
         audio_packets.packetCountAudio, audio_packets.packetCountFecRecovered, audio.received, audio.decoded, audio.decode_failures,
         (double) audio.samples / 48000, audio.peak);
  printf("\"input\": {\"events_sent\": %d, \"events_refused\": %d, \"sent_at\": {\"key\": %.4f, \"controller appears\": %.4f, "
         "\"key while a controller connects\": %.4f, \"controller button\": %.4f}, \"mouse_while_connecting\": [",
         input_step + sweep_step, input_refused, sent_at[2], sent_at[4], sent_at[5], sent_at[8]);
  for (int i = 0; i < sweep_step; i++) {
    printf("%s[%d, %.4f]", i ? ", " : "", sweep_x(i), sweep_sent_at[i]);
  }
  printf("]}}\n");
  return 0;
}
