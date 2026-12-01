#include "fonts.h"
#include "station.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

uint16_t framebuffer[SCREEN_W * SCREEN_H];
enum {
    BG = 0x0842,
    HEADER = 0x10c5,
    CARD = 0x1127,
    TEAL = 0x3e59,
    WHITE = 0xffff,
    MUTED = 0x8c92,
    ORANGE = 0xfcc8,
    RED = 0xf249,
    BLUE = 0x655f
};
static void pixel(int x, int y, uint16_t c) {
    if (x >= 0 && x < SCREEN_W && y >= 0 && y < SCREEN_H)
        framebuffer[y * SCREEN_W + x] = c;
}
static void rect(int x, int y, int w, int h, uint16_t c) {
    for (int j = 0; j < h; j++)
        for (int i = 0; i < w; i++)
            pixel(x + i, y + j, c);
}
static void line(int x0, int y0, int x1, int y1, uint16_t color) {
    int dx = abs(x1 - x0), sx = x0 < x1 ? 1 : -1, dy = -abs(y1 - y0), sy = y0 < y1 ? 1 : -1,
        err = dx + dy;
    for (;;) {
        pixel(x0, y0, color);
        if (x0 == x1 && y0 == y1)
            break;
        int e = 2 * err;
        if (e >= dy) {
            err += dy;
            x0 += sx;
        }
        if (e <= dx) {
            err += dx;
            y0 += sy;
        }
    }
}
static unsigned codepoint(const char **s) {
    unsigned c = (uint8_t)*(*s)++;
    if (c < 128)
        return c;
    if ((c & 0xe0) == 0xc0) {
        unsigned d = (uint8_t)*(*s)++;
        return ((c & 31) << 6) | (d & 63);
    }
    unsigned d = (uint8_t)*(*s)++, e = (uint8_t)*(*s)++;
    return ((c & 15) << 12) | ((d & 63) << 6) | (e & 63);
}
static void text(int x, int y, const char *s, uint16_t c) {
    while (*s) {
        unsigned cp = codepoint(&s);
        if (cp >= 32 && cp < 127) {
            for (int j = 0; j < 12; j++)
                for (int i = 0; i < 6; i++)
                    if (font_ascii[cp - 32][j] & (1u << i))
                        pixel(x + i, y + j, c);
            x += 6;
        } else {
            for (unsigned k = 0; k < sizeof font_cjk / sizeof font_cjk[0]; k++)
                if (font_cjk[k].code == cp) {
                    for (int j = 0; j < 14; j++)
                        for (int i = 0; i < 12; i++)
                            if (font_cjk[k].rows[j] & (1u << i))
                                pixel(x + i, y + j, c);
                    break;
                }
            x += 12;
        }
    }
}
static void big(int x, int y, const char *s, uint16_t c) {
    while (*s) {
        const char *p = strchr(big_chars, *s++);
        if (p) {
            unsigned k = p - big_chars;
            for (int j = 0; j < 22; j++)
                for (int i = 0; i < 12; i++)
                    if (font_big[k][j] & (1u << i))
                        pixel(x + i, y + j, c);
        }
        x += 12;
    }
}
static void decimal_text(char *b, size_t n, float value) {
    int v = (int)lroundf(value * 10);
    snprintf(b, n, "%s%d.%d", v < 0 ? "-" : "", abs(v) / 10, abs(v) % 10);
}
static void clock_text(char *b, size_t n, int minute) {
    if (minute < 0)
        snprintf(b, n, "--:--");
    else {
        minute = (minute % 1440 + 1440) % 1440;
        snprintf(b, n, "%02d:%02d", minute / 60, minute % 60);
    }
}
static void footer(const char *hint) {
    rect(0, 111, 160, 17, HEADER);
    text(5, 114, hint, MUTED);
}
static void environment(void) {
    char s[40];
    rect(5, 23, 73, 49, CARD);
    rect(82, 23, 73, 49, CARD);
    text(10, 26, "温度 C", MUTED);
    text(87, 26, "湿度 %", MUTED);
    if (station.climate_ok && now_ms() - station.sensor_at < 5000)
        decimal_text(s, sizeof s, station.temperature);
    else
        strcpy(s, "--.-");
    big(9, 44, s, ORANGE);
    if (station.climate_ok && now_ms() - station.sensor_at < 5000)
        decimal_text(s, sizeof s, station.humidity);
    else
        strcpy(s, "--.-");
    big(86, 44, s, TEAL);
    text(7, 79, "光照", MUTED);
    snprintf(s, sizeof s, "%u/4095", station.light);
    text(36, 80, s, WHITE);
    rect(7, 96, 93, 5, CARD);
    rect(7, 96, 93 * station.light / 4095, 5, TEAL);
    rect(111, 79, 43, 27, CARD);
    line(114, 93, 150, 93, MUTED);
    line(132, 82, 132, 103, MUTED);
    if (station.motion_ok) {
        int x = 132 + station.accel[0] / 70, y = 93 - station.accel[1] / 100;
        if (x < 114)
            x = 114;
        if (x > 149)
            x = 149;
        if (y < 82)
            y = 82;
        if (y > 102)
            y = 102;
        rect(x - 2, y - 2, 5, 5, ORANGE);
    }
    footer("左右翻页  中键播报");
}
static void gps(void) {
    char s[40];
    int seconds = local_seconds();
    if (seconds < 0)
        strcpy(s, "--:--:--");
    else
        snprintf(s, sizeof s, "%02d:%02d:%02d", seconds / 3600, (seconds / 60) % 60, seconds % 60);
    big(32, 25, s, WHITE);
    if (station.clock_ok)
        snprintf(s, sizeof s, "%04d.%02d.%02d  UTC+8", station.year, station.month, station.day);
    else
        strcpy(s, "GNSS UTC -> UTC+8");
    text(18, 50, s, MUTED);
    if (station.gps_ok) {
        snprintf(s, sizeof s, "%uD  SAT %02u  HDOP %d.%d", station.fix_mode, station.satellites,
                 (int)(station.hdop * 10) / 10, (int)(station.hdop * 10) % 10);
        text(8, 69, s, TEAL);
        if (station.privacy) {
            text(8, 85, "坐标已隐藏", WHITE);
            text(82, 87, "WGS84", MUTED);
        } else {
            long lat = labs(lroundf(station.latitude * 100000)),
                 lon = labs(lroundf(station.longitude * 100000));
            snprintf(s, sizeof s, "%c %ld.%05ld", station.latitude < 0 ? 'S' : 'N', lat / 100000,
                     lat % 100000);
            text(8, 84, s, WHITE);
            snprintf(s, sizeof s, "%c %ld.%05ld", station.longitude < 0 ? 'W' : 'E', lon / 100000,
                     lon % 100000);
            text(8, 98, s, WHITE);
        }
    } else {
        text(35, 72, "正在搜索卫星", ORANGE);
        text(20, 93, "天线放到窗外或室外", MUTED);
    }
    footer("实时定位  长按静音");
}
static void solar(void) {
    char s[40];
    if (!station.solar_ok) {
        text(26, 42, "等待有效定位", ORANGE);
        text(14, 66, "用经纬度计算本地日照", MUTED);
        footer("离线计算  无需联网");
        return;
    }
    text(10, 23, "日出", ORANGE);
    text(102, 23, "日落", TEAL);
    clock_text(s, sizeof s, station.sunrise);
    big(6, 41, s, WHITE);
    clock_text(s, sizeof s, station.sunset);
    big(94, 41, s, WHITE);
    for (int i = 0; i < 31; i++) {
        double a = 3.141592653589793 * i / 30;
        pixel(18 + i * 4, 91 - (int)(22 * sin(a)), MUTED);
    }
    int minute = local_seconds() / 60;
    float fraction = (float)(minute - station.sunrise) / (station.sunset - station.sunrise);
    if (fraction < 0)
        fraction = 0;
    if (fraction > 1)
        fraction = 1;
    int x = 18 + (int)(120 * fraction), y = 91 - (int)(22 * sinf(3.14159265f * fraction));
    rect(x - 3, y - 3, 7, 7, ORANGE);
    int left = station.sunset - minute;
    if (minute >= station.sunrise && left > 0)
        snprintf(s, sizeof s, "日落还有 %d小时%02d分", left / 60, left % 60);
    else
        strcpy(s, "夜间  明天再去追日光");
    text(10, 95, s, TEAL);
    footer("按最近位置估算日照");
}
static void outing(void) {
    char s[40];
    if (!station.anchor_set) {
        text(19, 31, "记住本次出发点", WHITE);
        text(8, 56, "定位稳定后按上键记录", MUTED);
        text(8, 80, "数据只保留在本次运行", TEAL);
    } else if (!station.gps_ok || station.hdop > 3 || station.satellites < 6) {
        text(20, 42, "等待稳定定位", ORANGE);
        text(14, 67, "已记住起点  等待定位", MUTED);
    } else {
        text(8, 24, "距起点", MUTED);
        snprintf(s, sizeof s, "%d", (int)station.distance_m);
        big(8, 43, s, WHITE);
        text(10, 70, "米  直线距离", MUTED);
        float a = station.bearing_deg * 3.14159265f / 180;
        int x = 126 + (int)(17 * sinf(a)), y = 54 - (int)(17 * cosf(a));
        line(126, 54, x, y, TEAL);
        rect(x - 2, y - 2, 5, 5, TEAL);
        text(122, 25, "N", MUTED);
        text(104, 77, "北向参考", MUTED);
        const int radii[] = {100, 200, 500};
        snprintf(s, sizeof s, "围栏 %dm  %s", radii[station.radius_index],
                 station.fence_armed ? (station.outside ? "范围外" : "已开启") : "未开启");
        text(7, 95, s, station.outside ? ORANGE : TEAL);
    }
    footer("上记点  下围栏  中播报");
}
static void settings(void) {
    const char *names[] = {"状态语音", "自动轮播", "隐藏坐标", "围栏半径", "播报音量"};
    const int radii[] = {100, 200, 500};
    char s[20];
    for (unsigned i = 0; i < 5; i++) {
        int y = 23 + 17 * i;
        if (i == station.selection)
            rect(4, y - 1, 152, 17, CARD);
        text(9, y, names[i], i == station.selection ? TEAL : MUTED);
        if (i == 0)
            strcpy(s, station.sound ? "开" : "关");
        else if (i == 1)
            strcpy(s, station.autoplay ? "开" : "关");
        else if (i == 2)
            strcpy(s, station.privacy ? "开" : "关");
        else if (i == 3)
            snprintf(s, sizeof s, "%dm", radii[station.radius_index]);
        else
            snprintf(s, sizeof s, "%u/5", station.volume);
        text(113, y, s, WHITE);
    }
    footer("上下选择  中键调整");
}
static void weather_page(void) {
    char s[64];
    if (!weather.valid) {
        text(25, 40, "天气尚未更新", ORANGE);
        text(20, 65, "连接电脑以更新天气", MUTED);
        footer("下键更新天气");
        return;
    }
    for (int y = 0; y < 14; y++)
        for (int x = 0; x < 128; x++) {
            int bit = y * 128 + x;
            if (weather.city[bit / 8] & (1u << (bit % 8)))
                pixel(8 + x, 23 + y, WHITE);
        }
    static const char *names[] = {"晴", "多云", "阴", "雨", "雷雨", "雪", "雾", "风", "未知"};
    decimal_text(s, sizeof s, weather.temperature_x10 / 10.0f);
    big(8, 46, s, TEAL);
    text(72, 51, "C", MUTED);
    text(105, 48, names[weather.code], ORANGE);
    snprintf(s, sizeof s, "室外湿度 %d%%", weather.humidity);
    text(8, 73, s, MUTED);
    snprintf(s, sizeof s, "发布 %02d:%02d  %s", weather.report_minute / 60,
             weather.report_minute % 60,
             weather.age_minutes + (int)((now_ms() - weather.received_at) / 60000) > 60 ? "较旧"
                                                                                        : "高德");
    text(8, 94, s, MUTED);
    footer("中播报 上地图 下更新");
}
static void map_page(void) {
    int size = weather.map_size, extent = (size + 8) * 2, x0 = (160 - extent) / 2, y0 = 20;
    rect(x0, y0, extent, extent, WHITE);
    for (int y = 0; y < size; y++)
        for (int x = 0; x < size; x++) {
            int bit = y * size + x;
            if (weather.map[bit / 8] & (1u << (bit % 8)))
                rect(x0 + 8 + x * 2, y0 + 8 + y * 2, 2, 2, 0);
        }
}
void render(void) {
    static const char *titles[] = {"环境监测", "卫星时钟", "本地日照",
                                   "出行记忆", "城市天气", "设备设置"};
    rect(0, 0, 160, 128, BG);
    rect(0, 0, 160, 18, HEADER);
    rect(0, 0, 3, 18, TEAL);
    text(8, 2,
         station.page == PAGE_WEATHER && weather.show_map ? "上键返回天气" : titles[station.page],
         WHITE);
    text(116, 3, station.lte ? "4G" : "--", station.lte ? TEAL : MUTED);
    rect(138, 5, 5, 5, station.gps_ok ? TEAL : ORANGE);
    text(148, 3, station.sound ? "S" : "-", station.sound ? WHITE : MUTED);
    if (station.page == PAGE_WEATHER && weather.show_map && weather.map_size) {
        map_page();
        return;
    }
    switch (station.page) {
    case 0:
        environment();
        break;
    case 1:
        gps();
        break;
    case 2:
        solar();
        break;
    case 3:
        outing();
        break;
    case PAGE_WEATHER:
        weather_page();
        break;
    default:
        settings();
        break;
    }
    for (int i = 0; i < PAGE_COUNT; i++)
        rect(59 + i * 7, 126, 4, 2, i == station.page ? TEAL : MUTED);
    if (station.playing) {
        for (int i = 0; i < 3; i++)
            rect(149 + i * 3, 107 - (int)((now_ms() / 120 + i * 3) % 6), 2,
                 3 + (now_ms() / 120 + i * 3) % 6, TEAL);
    }
}
