"""UniKnect Gen1 Pro 本地外设演示。在 Thonny 里按 F5 运行，Ctrl+C 停止。"""

import time

from machine import ADC, I2C, SPI, Pin
from ahtx0 import AHT20
from lis2dh12 import LIS2DH12
from st7735 import LCD


def _sensor(driver, i2c, address, addresses):
    if address not in addresses:
        return None
    try:
        return driver(i2c)
    except OSError as err:
        print("Sensor init failed at", hex(address), err)
        return None


def main(gps=None):
    if gps is not None:
        from gnss import ATError, panel_rows, ticks_ms, ticks_diff
        gps_result = {"state": "searching"}
        last_poll = None
        page_started = ticks_ms()
        gps_page = False
    # S502 拨到 ARDU，温湿度和三轴传感器才接到 STM32 的 I2C1。
    i2c = I2C(1, freq=400000)
    addresses = i2c.scan()
    print("I2C1:", [hex(addr) for addr in addresses])
    climate = _sensor(AHT20, i2c, 0x38, addresses)
    motion = _sensor(LIS2DH12, i2c, 0x19, addresses)
    if climate is None or motion is None:
        print("Expected 0x38 and 0x19. Check QADP power and S502 (ARDU).")

    light = ADC(Pin("C5"))  # Arduino A5，R316 光敏分压
    nav = ADC(Pin("C1"))    # Arduino A3，官方屏板的五向键分压
    spi = SPI(1, baudrate=10000000, polarity=0, phase=0)
    lcd = LCD(spi, dc_pin="F12", cs_pin="D14")
    lcd.set_rotation(3)

    while True:
        rows = ["Light ADC: %d" % light.read_u16(), "Key ADC:   %d" % nav.read_u16()]
        if climate is None:
            rows.append("AHT20 missing")
        else:
            try:
                rows.append("Temp: %5.1f C" % climate.temperature)
                rows.append("RH:   %5.1f %%" % climate.relative_humidity)
            except OSError as err:
                rows.append("AHT20 read error")
                print("AHT20:", err)

        if motion is None:
            rows.append("LIS2DH12 missing")
        else:
            try:
                x, y, z = motion.acceleration
                rows.extend(("X: %+6.2f" % x, "Y: %+6.2f" % y, "Z: %+6.2f" % z))
            except OSError as err:
                rows.append("LIS2DH12 read error")
                print("LIS2DH12:", err)

        print(" | ".join(rows))
        if gps is not None:
            now = ticks_ms()
            if last_poll is None or ticks_diff(now, last_poll) >= 2000:
                try:
                    gps_result = gps.poll()
                except (ATError, OSError, ValueError) as err:
                    gps_result = {"state": "error"}
                    print("GPS:", err)
                last_poll = ticks_ms()
                print("GPS:", gps_result)
            if ticks_diff(now, page_started) >= 5000:
                gps_page = not gps_page
                page_started = now
            if gps_page:
                rows = panel_rows(gps_result)
        lcd.fill_screen(lcd.BLACK)
        # Rotation 3 is 160x128: at most seven 16-pixel text rows fit.
        for index, row in enumerate(rows[:7]):
            lcd.show_string(0, 2 + 18 * index, row, lcd.WHITE, lcd.BLACK, 16)
        lcd.flush()
        time.sleep(1)


if __name__ == "__main__":
    main()
