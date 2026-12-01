#include "audio_files.h"
#include "station.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PI 3.14159265358979323846
Station station = {.privacy = true, .sound = true, .volume = 3, .radius_index = 1, .rssi = -1};
static const int radii[] = {100, 200, 500};
static char last_stamp[24];
static uint32_t stamp_changed;

static bool leap(int y) { return y % 4 == 0 && (y % 100 != 0 || y % 400 == 0); }
static int month_days(int y, int m) {
    static const int days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    return days[m - 1] + (m == 2 && leap(y));
}
static void local_date(int *y, int *m, int *d, int utc_seconds) {
    if (utc_seconds + 8 * 3600 >= 86400) {
        if (++*d > month_days(*y, *m)) {
            *d = 1;
            if (++*m > 12) {
                *m = 1;
                ++*y;
            }
        }
    }
}
bool solar_times(int year, int month, int day, float lat, float lon, int *rise, int *set) {
    if (month < 1 || month > 12 || day < 1 || day > month_days(year, month) || !isfinite(lat) ||
        !isfinite(lon) || fabsf(lat) > 90 || fabsf(lon) > 180)
        return false;
    int n = day;
    for (int i = 1; i < month; i++)
        n += month_days(year, i);
    double g = 2 * PI / (leap(year) ? 366 : 365) * (n - 1);
    double eq = 229.18 * (.000075 + .001868 * cos(g) - .032077 * sin(g) - .014615 * cos(2 * g) -
                          .040849 * sin(2 * g));
    double dec = .006918 - .399912 * cos(g) + .070257 * sin(g) - .006758 * cos(2 * g) +
                 .000907 * sin(2 * g) - .002697 * cos(3 * g) + .00148 * sin(3 * g);
    double r = lat * PI / 180, x = cos(90.833 * PI / 180) / (cos(r) * cos(dec)) - tan(r) * tan(dec);
    if (x < -1 || x > 1)
        return false;
    double ha = acos(x) * 180 / PI, noon = 720 - 4 * lon - eq + 480;
    *rise = (int)lround(noon - 4 * ha);
    *set = (int)lround(noon + 4 * ha);
    return true;
}
void return_vector(float lat, float lon, float hlat, float hlon, float *distance, float *bearing) {
    double a = lat * PI / 180, b = hlat * PI / 180, dl = (hlon - lon) * PI / 180, da = b - a;
    double h = sin(da / 2) * sin(da / 2) + cos(a) * cos(b) * sin(dl / 2) * sin(dl / 2);
    h = fmin(1, fmax(0, h));
    *distance = (float)(6371000 * 2 * atan2(sqrt(h), sqrt(1 - h)));
    double d = atan2(sin(dl) * cos(b), cos(a) * sin(b) - sin(a) * cos(b) * cos(dl)) * 180 / PI;
    *bearing = (float)fmod(d + 360, 360);
}
int local_seconds(void) {
    if (!station.clock_ok)
        return -1;
    uint32_t value =
        (station.utc_seconds + 28800) % 86400 + (uint32_t)(now_ms() - station.clock_at) / 1000;
    while (station.local_day < (int)(value / 86400)) {
        station.local_day++;
        if (++station.day > month_days(station.year, station.month)) {
            station.day = 1;
            if (++station.month > 12) {
                station.month = 1;
                station.year++;
            }
        }
        station.solar_ok = solar_times(station.year, station.month, station.day, station.latitude,
                                       station.longitude, &station.sunrise, &station.sunset);
    }
    return value % 86400;
}
static bool good_location(void) {
    return station.gps_ok && now_ms() - station.gps_at < 6000 && station.hdop <= 3 &&
           station.satellites >= 6;
}
static bool decimal(const char *text, float *result) {
    if (!*text)
        return false;
    char *end;
    double value = strtod(text, &end);
    if (*end || !isfinite(value))
        return false;
    *result = (float)value;
    return true;
}
void location_lost(void) {
    if (station.gps_ok) {
        log_line("GPS LOST / NO CURRENT POSITION");
        say(SAY_GPS_LOST);
    }
    station.gps_ok = false;
    station.outside_count = station.inside_count = 0;
}
void location_received(const char *payload) {
    while (*payload == ' ')
        payload++;
    char copy[256], *p[11];
    unsigned n = 0;
    if (strlen(payload) >= sizeof copy) {
        location_lost();
        return;
    }
    strcpy(copy, payload);
    p[n++] = copy;
    for (char *s = copy; *s; s++)
        if (*s == ',') {
            *s = 0;
            if (n >= 11) {
                location_lost();
                return;
            }
            p[n++] = s + 1;
        }
    if (n != 11 || strlen(p[0]) < 6 || strlen(p[0]) > 12 || strlen(p[9]) != 6) {
        location_lost();
        return;
    }
    float lat, lon, hdop, alt;
    int fix = atoi(p[5]), sats = atoi(p[10]);
    if (!decimal(p[1], &lat) || !decimal(p[2], &lon) || !decimal(p[3], &hdop) ||
        !decimal(p[4], &alt) || fabsf(lat) > 90 || fabsf(lon) > 180 || hdop < 0 || hdop > 100 ||
        fix < 2 || fix > 3 || sats < 1 || sats > 99) {
        location_lost();
        return;
    }
    int hour = (p[0][0] - '0') * 10 + p[0][1] - '0', minute = (p[0][2] - '0') * 10 + p[0][3] - '0',
        sec = (p[0][4] - '0') * 10 + p[0][5] - '0';
    int day = (p[9][0] - '0') * 10 + p[9][1] - '0', month = (p[9][2] - '0') * 10 + p[9][3] - '0',
        year = 2000 + (p[9][4] - '0') * 10 + p[9][5] - '0';
    if (hour < 0 || hour > 23 || minute < 0 || minute > 59 || sec < 0 || sec > 60 || month < 1 ||
        month > 12 || day < 1 || day > month_days(year, month)) {
        location_lost();
        return;
    }
    char stamp[24];
    snprintf(stamp, sizeof stamp, "%.6s/%.12s", p[9], p[0]);
    if (!strcmp(stamp, last_stamp)) {
        if (now_ms() - stamp_changed > 10000)
            location_lost();
        return;
    }
    strcpy(last_stamp, stamp);
    stamp_changed = now_ms();
    bool first = !station.gps_ok;
    station.gps_ok = true;
    station.gps_at = now_ms();
    station.fixes++;
    station.latitude = lat;
    station.longitude = lon;
    station.hdop = hdop;
    station.altitude = alt;
    station.fix_mode = fix;
    station.satellites = sats;
    station.clock_ok = true;
    station.utc_seconds = hour * 3600 + minute * 60 + sec;
    station.clock_at = now_ms();
    station.local_day = 0;
    local_date(&year, &month, &day, station.utc_seconds);
    station.year = year;
    station.month = month;
    station.day = day;
    station.solar_ok = solar_times(year, month, day, lat, lon, &station.sunrise, &station.sunset);
    if (first) {
        log_line("GPS FIX / CLOCK AND SOLAR UPDATED");
        say(SAY_GPS_FIXED);
    }
    if (station.anchor_set && good_location()) {
        return_vector(lat, lon, station.anchor_lat, station.anchor_lon, &station.distance_m,
                      &station.bearing_deg);
        if (station.fence_armed) {
            float radius = radii[station.radius_index];
            if (station.distance_m > radius + 30) {
                station.inside_count = 0;
                if (station.outside_count < 3)
                    station.outside_count++;
                if (station.outside_count == 3 && !station.outside) {
                    station.outside = true;
                    say(SAY_FENCE_OUTSIDE);
                }
            } else if (station.distance_m < radius - 30) {
                station.outside_count = 0;
                if (station.inside_count < 3)
                    station.inside_count++;
                if (station.inside_count == 3 && station.outside) {
                    station.outside = false;
                    say(SAY_FENCE_INSIDE);
                }
            } else
                station.inside_count = station.outside_count = 0;
        }
    } else
        station.inside_count = station.outside_count = 0;
}
enum key_id decode_key(uint16_t adc) {
    if (adc < 375)
        return KEY_LEFT;
    if (adc < 1000)
        return KEY_DOWN;
    if (adc < 1625)
        return KEY_CENTER;
    if (adc < 2680)
        return KEY_RIGHT;
    if (adc < 3750)
        return KEY_UP;
    return KEY_NONE;
}
void action(enum key_id key) {
    station.last_input = now_ms();
    if (key == KEY_LEFT || key == KEY_RIGHT)
        weather.show_map = false;
    if (key == KEY_LEFT)
        station.page = (station.page + PAGE_COUNT - 1) % PAGE_COUNT;
    else if (key == KEY_RIGHT)
        station.page = (station.page + 1) % PAGE_COUNT;
    else if (key == KEY_LONG) {
        station.sound = !station.sound;
        if (station.sound)
            say(SAY_SOUND_ON);
    } else if (station.page == PAGE_WEATHER) {
        if (key == KEY_CENTER)
            say_weather();
        if (key == KEY_UP && weather.map_size)
            weather.show_map = !weather.show_map;
        if (key == KEY_DOWN)
            log_line("REQUEST WEATHER");
    } else if (station.page == PAGE_SETTINGS) {
        if (key == KEY_UP)
            station.selection = (station.selection + 4) % 5;
        if (key == KEY_DOWN)
            station.selection = (station.selection + 1) % 5;
        if (key == KEY_CENTER)
            switch (station.selection) {
            case 0:
                station.sound = !station.sound;
                if (station.sound)
                    say(SAY_SOUND_ON);
                break;
            case 1:
                station.autoplay = !station.autoplay;
                break;
            case 2:
                station.privacy = !station.privacy;
                break;
            case 3:
                station.radius_index = (station.radius_index + 1) % 3;
                station.outside_count = station.inside_count = 0;
                break;
            case 4:
                station.volume = (station.volume + 1) % 6;
                break;
            }
    } else if (station.page == 3 && key == KEY_UP) {
        if (good_location()) {
            station.anchor_lat = station.latitude;
            station.anchor_lon = station.longitude;
            station.anchor_set = true;
            station.distance_m = 0;
            station.outside = false;
            station.inside_count = station.outside_count = 0;
            log_line("ANCHOR SAVED / RAM ONLY");
            say(SAY_ANCHOR_SAVED);
        } else
            say(SAY_QUALITY_LOW);
    } else if (station.page == 3 && key == KEY_DOWN) {
        if (station.anchor_set) {
            station.fence_armed = !station.fence_armed;
            station.outside_count = station.inside_count = 0;
        } else
            say(SAY_ANCHOR_MISSING);
    } else if (key == KEY_CENTER) {
        switch (station.page) {
        case 0:
            say(SAY_ENVIRONMENT);
            break;
        case 1:
            say(station.gps_ok ? SAY_GPS_FIXED : SAY_GPS_SEARCH);
            break;
        case 2:
            if (station.solar_ok) {
                int m = local_seconds() / 60;
                say(m >= station.sunrise && m < station.sunset ? SAY_DAYLIGHT : SAY_NIGHT);
            } else
                say(SAY_GPS_SEARCH);
            break;
        case 3:
            say(!station.anchor_set ? SAY_ANCHOR_MISSING
                : station.outside   ? SAY_FENCE_OUTSIDE
                                    : SAY_FENCE_INSIDE);
            break;
        default:
            break;
        }
    }
    char msg[80];
    snprintf(msg, sizeof msg, "INPUT key=%u page=%u sound=%u auto=%u", key, station.page,
             station.sound, station.autoplay);
    log_line(msg);
}
