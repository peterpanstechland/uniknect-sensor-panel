"""UniKnect Gen1 Pro 本地外设演示。在 Thonny 里按 F5 运行，Ctrl+C 停止。"""

import time

from machine import ADC, I2C, SPI, Pin
from ahtx0 import AHT20
from lis2dh12 import LIS2DH12
from st7735 import LCD


def main():
    # S502 拨到 ARDU，温湿度和三轴传感器才接到 STM32 的 I2C1。
    i2c = I2C(1, freq=400000)
    addresses = i2c.scan()
    print("I2C1:", [hex(addr) for addr in addresses])
    climate = AHT20(i2c) if 0x38 in addresses else None
    motion = LIS2DH12(i2c) if 0x19 in addresses else None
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
        lcd.fill_screen(lcd.BLACK)
        for index, row in enumerate(rows):
            lcd.show_string(0, 2 + 18 * index, row, lcd.WHITE, lcd.BLACK, 16)
        lcd.flush()
        time.sleep(1)


if __name__ == "__main__":
    main()
