"""Optional STM32 MicroPython sensor + GNSS panel; run this file in Thonny.

Also upload gnss.py, sensor_panel.py and the existing desk_uart.py adapter.
Only use with the UniKnect vendor MicroPython firmware described in docs/gps.md.
"""

from quectel import Network
from desk_uart import ModemPort
from gnss import ATClient, ATError, GNSS
from sensor_panel import main as sensor_main


def main():
    network = Network()
    gps = None
    try:
        network.init()
        gps = GNSS(ATClient(ModemPort()))
        try:
            gps.start()
        except (ATError, OSError, ValueError) as err:
            print("GNSS start failed:", err)
        sensor_main(gps)
    finally:
        try:
            if gps is not None:
                gps.close()
        finally:
            network.deinit()


if __name__ == "__main__":
    main()
