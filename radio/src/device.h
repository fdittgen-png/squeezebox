// What differs between the two devices this software runs on. Everything else is shared.
#pragma once

#ifndef SB_TOUCH
#define SB_TOUCH 0
#endif

namespace device {
#if SB_TOUCH
constexpr bool kTouch = true;
constexpr const char* kName = "Squeezebox Touch";
constexpr const char* kShort = "Touch";
constexpr const char* kSlimModel = "fab4";
constexpr const char* kProgram = "sbtouch";
constexpr const char* kWifi = "wlan0";
constexpr const char* kCpu = "fab4";              // in /proc/cpuinfo
constexpr int kWidth = 480, kHeight = 272;        // landscape panel, 32 bit
constexpr int kFrameMs = 33;                      // between two pictures while something moves
constexpr int kMaxRate = 192000;
constexpr int kIdleMs = 15 * 60000;               // outputs off after this much silence; receivers and external converters
                                                  // on S/PDIF lose their lock then, and cut off the next start
constexpr const char* kReady = "Ready. Touch Radio to find a station.";
#else
constexpr bool kTouch = false;
constexpr const char* kName = "Squeezebox Radio";
constexpr const char* kShort = "Radio";
constexpr const char* kSlimModel = "baby";
constexpr const char* kProgram = "sbradio";
constexpr const char* kWifi = "eth1";
constexpr const char* kCpu = "baby";
constexpr int kWidth = 320, kHeight = 240;        // portrait panel, turned while copying, 16 bit
constexpr int kFrameMs = 60;
constexpr int kMaxRate = 48000;
constexpr int kIdleMs = 15 * 60000;               // amplifier off after this much silence; on again soon after, it clicks
constexpr const char* kReady = "Ready. Turn the big knob and press it to choose.";
#endif
}  // namespace device
