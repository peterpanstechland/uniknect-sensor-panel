#include "station.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

Weather weather;
static int digit(char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}
static bool hex_bytes(const char *s, uint8_t *out, unsigned n) {
    if (strlen(s) != n * 2)
        return false;
    for (unsigned i = 0; i < n; i++)
        if (digit(s[2 * i]) < 0 || digit(s[2 * i + 1]) < 0)
            return false;
    for (unsigned i = 0; i < n; i++)
        out[i] = (digit(s[2 * i]) << 4) | digit(s[2 * i + 1]);
    return true;
}
bool context_command(const char *cmd) {
    if (!strcmp(cmd, "WEATHERFILE")) {
        char response[64];
        snprintf(response, sizeof response, "WEATHERFILE %s",
                 weather.audio_file[0] ? weather.audio_file + 4 : "none");
        log_line(response);
        return true;
    }
    if (!strcmp(cmd, "SPEAKWEATHER")) {
        say_weather();
        log_line("ACK SPEAKWEATHER");
        return true;
    }
    if (!strncmp(cmd, "WEATHER ", 8)) {
        int t, h, c, a, d, m, age, n = 0;
        if (sscanf(cmd + 8, "%d %d %d %d %d %d %d%n", &t, &h, &c, &a, &d, &m, &age, &n) != 7 ||
            cmd[8 + n] || t < -900 || t > 600 || h < 0 || h > 100 || c < 0 || c > 8 || a < 100000 ||
            a > 999999 || d < 20200101 || d > 20991231 || m < 0 || m >= 1440 || age < 0 ||
            age > 10080) {
            log_line("ERROR WEATHER");
            return true;
        }
        weather.temperature_x10 = t;
        weather.humidity = h;
        weather.code = c;
        weather.adcode = a;
        weather.date = d;
        weather.report_minute = m;
        weather.age_minutes = age;
        weather.received_at = now_ms();
        weather.valid = true;
        weather.audio_file[0] = 0;
        log_line("ACK WEATHER");
        return true;
    }
    if (!strncmp(cmd, "CITY ", 5)) {
        log_line(hex_bytes(cmd + 5, weather.city, sizeof weather.city) ? "ACK CITY" : "ERROR CITY");
        return true;
    }
    if (!strncmp(cmd, "MAP ", 4)) {
        char *end;
        long size = strtol(cmd + 4, &end, 10);
        if (size < 21 || size > 45 || *end != ' ' ||
            !hex_bytes(end + 1, weather.map, (size * size + 7) / 8)) {
            log_line("ERROR MAP");
            return true;
        }
        weather.map_size = size;
        weather.show_map = false;
        log_line("ACK MAP");
        return true;
    }
    if (!strncmp(cmd, "VOICE ", 6)) {
        const char *name = cmd + 6;
        if (strlen(name) != 19 || strncmp(name, "dw_", 3) || strcmp(name + 15, ".mp3")) {
            log_line("ERROR VOICE");
            return true;
        }
        for (unsigned i = 3; i < 15; i++)
            if (digit(name[i]) < 0) {
                log_line("ERROR VOICE");
                return true;
            }
        snprintf(weather.audio_file, sizeof weather.audio_file, "UFS:%s", name);
        log_line("ACK VOICE");
        return true;
    }
    return false;
}
