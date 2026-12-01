#include "audio_files.h"
#include "station.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static uint32_t tick;
static int spoken = -1;
uint32_t now_ms(void) { return tick; }
void log_line(const char *s) { (void)s; }
void say(int p) { spoken = p; }
void say_weather(void) { spoken = SAY_COUNT; }
static void fix(const char *time, float lat, float lon, float hdop, int sats) {
    char s[200];
    snprintf(s, sizeof s, " %s,%.5f,%.5f,%.1f,10.0,3,0,0,0,011226,%02d", time, (double)lat,
             (double)lon, (double)hdop, sats);
    location_received(s);
}
int main(int argc, char **argv) {
    int rise, set;
    assert(solar_times(2026, 12, 1, 22.55f, 114.06f, &rise, &set));
    assert(rise > 390 && rise < 420 && set > 1040 && set < 1080);
    assert(!solar_times(2026, 12, 1, 90, 0, &rise, &set));
    assert(!solar_times(2026, 2, 30, 22, 114, &rise, &set));
    float distance, bearing;
    return_vector(22.55, 114.06, 22.55, 114.06, &distance, &bearing);
    assert(distance < .1);
    return_vector(22.56, 114.06, 22.55, 114.06, &distance, &bearing);
    assert(distance > 1100 && distance < 1120 && fabsf(bearing - 180) < .1);
    assert(decode_key(88) == KEY_LEFT && decode_key(738) == KEY_DOWN &&
           decode_key(1310) == KEY_CENTER && decode_key(2048) == KEY_RIGHT &&
           decode_key(3377) == KEY_UP && decode_key(4095) == KEY_NONE);
    tick = 2000;
    fix("141000.000", 22.55, 114.06, 1.5, 14);
    assert(station.gps_ok && station.latitude > 22.54 && station.clock_ok && station.solar_ok);
    assert(local_seconds() == 22 * 3600 + 10 * 60);
    station.page = 3;
    action(KEY_UP);
    assert(station.anchor_set);
    action(KEY_DOWN);
    assert(station.fence_armed);
    for (int i = 1; i <= 2; i++) {
        tick += 2000;
        char t[16];
        snprintf(t, sizeof t, "14100%d.000", i);
        fix(t, 22.553, 114.06, 1.5, 14);
        assert(!station.outside);
    }
    tick += 2000;
    fix("141003.000", 22.553, 114.06, 1.5, 14);
    assert(station.outside && spoken == SAY_FENCE_OUTSIDE);
    location_lost();
    assert(!station.gps_ok && station.inside_count == 0 && station.outside_count == 0);
    tick += 2000;
    fix("141004.000", 22.55, 114.06, 9.0, 4);
    assert(station.inside_count == 0);
    for (int i = 5; i <= 7; i++) {
        tick += 2000;
        char t[16];
        snprintf(t, sizeof t, "14100%d.000", i);
        fix(t, 22.55, 114.06, 1.5, 14);
    }
    assert(!station.outside && spoken == SAY_FENCE_INSIDE);
    tick += 12000;
    fix("141007.000", 22.55, 114.06, 1.5, 14);
    assert(!station.gps_ok);
    location_received("141008.000,nan,114,1.0,10,3,0,0,0,011226,10");
    assert(!station.gps_ok);
    location_received("141008.000,0,0,1.0,10,3,0,0,0,011226,10");
    assert(station.gps_ok);
    location_received("231008.000,22.55,114.06,1.0,10,3,0,0,0,301126,10");
    assert(station.month == 12 && station.day == 1);
    tick += 18 * 3600 * 1000;
    assert(local_seconds() == 1 * 3600 + 10 * 60 + 8);
    assert(station.day == 2);
    fix("141100.000", 22.55, 114.06, 1.7, 14);
    station.temperature = 26.8;
    station.humidity = 54.2;
    station.climate_ok = station.motion_ok = station.lte = true;
    station.sensor_at = tick;
    station.light = 2350;
    station.accel[0] = 80;
    station.accel[1] = -220;
    if (argc > 1) {
        for (int page = 0; page < PAGE_COUNT; page++) {
            station.page = page;
            render();
            char path[400];
            snprintf(path, sizeof path, "%s/page-%d.rgb565", argv[1], page);
            FILE *f = fopen(path, "wb");
            assert(f);
            assert(fwrite(framebuffer, 2, 160 * 128, f) == 160 * 128);
            fclose(f);
        }
    }
    puts("PASS: solar bounds/polar handling, distance/bearing, five keys, GNSS parse/stale, UTC "
         "rollover, quality gates and geofence hysteresis, six-page rendering");
    return 0;
}
