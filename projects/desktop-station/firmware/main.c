#include "audio_files.h"
#include "station.h"
#include <stdio.h>
#include <string.h>

static void telemetry(void) {
    char s[448];
    snprintf(s, sizeof s,
             "STATE page=%u temp_x10=%d rh_x10=%d light=%u accel=%d,%d,%d climate=%u motion=%u "
             "gps=%u sats=%u hdop_x10=%d fixes=%lu frames=%lu playing=%u sound=%u lte=%u "
             "at_errors=%lu key_adc=%u sel=%u auto=%u private=%u volume=%u anchor=%u fence=%u "
             "uptime_ms=%lu weather=%u",
             station.page, (int)(station.temperature * 10), (int)(station.humidity * 10),
             station.light, station.accel[0], station.accel[1], station.accel[2],
             station.climate_ok, station.motion_ok, station.gps_ok, station.satellites,
             (int)(station.hdop * 10), (unsigned long)station.fixes, (unsigned long)station.frames,
             station.playing, station.sound, station.lte, (unsigned long)station.at_errors,
             station.key_adc, station.selection, station.autoplay, station.privacy, station.volume,
             station.anchor_set, station.fence_armed, (unsigned long)now_ms(), weather.valid);
    log_line(s);
}
void input_poll(void) {
    static uint32_t sampled, changed, pressed_at;
    static enum key_id candidate, stable;
    static bool long_sent;
    static char command[1024];
    static unsigned pos;
    int b;
    while ((b = console_byte()) >= 0) {
        if (b == '\r' || b == '\n') {
            command[pos] = 0;
            pos = 0;
            if (!strcmp(command, "LEFT"))
                action(KEY_LEFT);
            else if (!strcmp(command, "RIGHT"))
                action(KEY_RIGHT);
            else if (!strcmp(command, "UP"))
                action(KEY_UP);
            else if (!strcmp(command, "DOWN"))
                action(KEY_DOWN);
            else if (!strcmp(command, "OK"))
                action(KEY_CENTER);
            else if (!strcmp(command, "LONG"))
                action(KEY_LONG);
            else if (!strcmp(command, "STATUS"))
                telemetry();
            else if (!strncmp(command, "SYNC ", 5) && strlen(command) == 21)
                log_line(command);
            else if (*command)
                context_command(command);
        } else if (b >= 32 && b < 127 && pos < sizeof command - 1)
            command[pos++] = (char)b;
    }
    uint32_t now = now_ms();
    if (now - sampled < 20)
        return;
    sampled = now;
    station.key_adc = adc_read(11);
    enum key_id key = decode_key(station.key_adc);
    if (key != candidate) {
        candidate = key;
        changed = now;
    }
    if (candidate != stable && now - changed >= 60) {
        if (stable == KEY_CENTER && candidate == KEY_NONE && !long_sent)
            action(KEY_CENTER);
        stable = candidate;
        pressed_at = now;
        long_sent = false;
        if (stable != KEY_CENTER && stable != KEY_NONE)
            action(stable);
    }
    if (stable == KEY_CENTER && !long_sent && now - pressed_at >= 900) {
        long_sent = true;
        action(KEY_LONG);
    }
}
int main(void) {
    hw_init();
    log_line("UNIKNECT DESK STATION 2.0 / SRAM / 160x128");
    panel_init();
    render();
    panel_flush();
    say(SAY_READY);
    uint32_t frame = 0, report = 0, rotate = 0;
    for (;;) {
        input_poll();
        modem_poll();
        sensors_poll();
        uint32_t now = now_ms();
        if (station.autoplay && now - rotate >= 8000 && now - station.last_input > 10000) {
            station.page = (station.page + 1) % PAGE_COUNT;
            weather.show_map = false;
            rotate = now;
        }
        if (now - frame >= 100) {
            frame = now;
            render();
            panel_flush();
            station.frames++;
        }
        if (now - report >= 2000) {
            report = now;
            telemetry();
        }
    }
}
