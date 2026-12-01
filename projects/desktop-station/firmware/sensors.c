#include "station.h"
static bool initialized;
static uint32_t sample_at, trigger_at;
static bool triggered;
void sensors_poll(void) {
    if (!initialized) {
        uint8_t id = 0;
        station.motion_ok = i2c_reg_read(0x19, 0x0f, &id, 1) && id == 0x33;
        if (station.motion_ok) {
            i2c_write(0x19, (uint8_t[]){0x20, 0x57}, 2);
            i2c_write(0x19, (uint8_t[]){0x23, 0x88}, 2);
        }
        i2c_write(0x38, (uint8_t[]){0xbe, 0x08, 0}, 3);
        initialized = true;
        log_line(station.motion_ok ? "LIS2DH12 WHO_AM_I=33" : "LIS2DH12 MISSING");
    }
    uint32_t now = now_ms();
    if (now - sample_at >= 100) {
        sample_at = now;
        station.light = adc_read(15);
        uint8_t b[6];
        if (i2c_reg_read(0x19, 0xa8, b, 6)) {
            station.motion_ok = true;
            for (unsigned i = 0; i < 3; i++)
                station.accel[i] =
                    (int16_t)((uint16_t)b[2 * i] | ((uint16_t)b[2 * i + 1] << 8)) / 16;
        } else
            station.motion_ok = false;
    }
    if (!triggered && now - trigger_at >= 1000) {
        trigger_at = now;
        triggered = i2c_write(0x38, (uint8_t[]){0xac, 0x33, 0}, 3);
        if (!triggered)
            station.climate_ok = false;
    }
    if (triggered && now - trigger_at >= 90) {
        uint8_t b[7];
        triggered = false;
        if (i2c_read(0x38, b, 7) && !(b[0] & 0x80)) {
            uint8_t crc = 0xff;
            for (unsigned i = 0; i < 6; i++) {
                crc ^= b[i];
                for (unsigned j = 0; j < 8; j++)
                    crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x31) : (uint8_t)(crc << 1);
            }
            station.climate_ok = crc == b[6];
            if (station.climate_ok) {
                uint32_t h = ((uint32_t)b[1] << 12) | ((uint32_t)b[2] << 4) | (b[3] >> 4);
                uint32_t t = ((uint32_t)(b[3] & 15) << 16) | ((uint32_t)b[4] << 8) | b[5];
                station.humidity = h * 100.0f / 1048576;
                station.temperature = t * 200.0f / 1048576 - 50;
                station.sensor_at = now;
            }
        } else
            station.climate_ok = false;
    }
}
