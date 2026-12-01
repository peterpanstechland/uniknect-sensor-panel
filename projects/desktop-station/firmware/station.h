#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define SCREEN_W 160
#define SCREEN_H 128
#define PAGE_COUNT 6
#define PAGE_WEATHER 4
#define PAGE_SETTINGS 5
enum key_id { KEY_NONE, KEY_LEFT, KEY_DOWN, KEY_CENTER, KEY_RIGHT, KEY_UP, KEY_LONG };
typedef struct {
    uint32_t frames, sensor_at, gps_at, clock_at, fixes, at_errors, last_input;
    float temperature, humidity, latitude, longitude, hdop, altitude;
    float anchor_lat, anchor_lon, distance_m, bearing_deg;
    int16_t accel[3];
    uint16_t light, key_adc;
    uint8_t satellites, fix_mode, page, selection, volume, radius_index;
    uint8_t outside_count, inside_count;
    int year, month, day, utc_seconds, sunrise, sunset, local_day;
    bool climate_ok, motion_ok, gps_ok, gps_engine, clock_ok, solar_ok;
    bool anchor_set, fence_armed, outside, privacy, autoplay, sound, playing, lte;
    int rssi, last_error;
} Station;
extern Station station;
typedef struct {
    bool valid, show_map;
    int temperature_x10, humidity, code, adcode, date, report_minute, age_minutes;
    uint32_t received_at;
    uint8_t city[224], map[254], map_size;
    char audio_file[40];
} Weather;
extern Weather weather;
bool context_command(const char *command);
void say_weather(void);
extern uint16_t framebuffer[SCREEN_W * SCREEN_H];
extern volatile uint32_t milliseconds;
uint32_t now_ms(void);
void delay_ms(unsigned ms);
void hw_init(void);
uint16_t adc_read(unsigned channel);
bool i2c_write(uint8_t address, const uint8_t *data, unsigned count);
bool i2c_read(uint8_t address, uint8_t *data, unsigned count);
bool i2c_reg_read(uint8_t address, uint8_t reg, uint8_t *data, unsigned count);
void modem_write(const char *text);
int modem_byte(void);
int console_byte(void);
void log_line(const char *text);
void panel_init(void);
void panel_flush(void);
void render(void);
void sensors_poll(void);
void modem_poll(void);
void input_poll(void);
void action(enum key_id key);
void say(int prompt);
void location_received(const char *payload);
void location_lost(void);
bool solar_times(int year, int month, int day, float lat, float lon, int *rise, int *set);
void return_vector(float lat, float lon, float home_lat, float home_lon, float *distance,
                   float *bearing);
int local_seconds(void);
enum key_id decode_key(uint16_t adc);
