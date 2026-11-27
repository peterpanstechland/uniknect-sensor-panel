"""在 UniKnect STM32 的 MicroPython 上单独运行，验证一次 4G HTTP 请求。"""

import time

import urequests
from quectel import Network


def main():
    modem = Network()
    modem.init()
    try:
        modem.query_usim()
        modem.attach()
        for _ in range(30):
            if modem.is_connected():
                break
            time.sleep(1)
        else:
            raise RuntimeError("LTE not connected. Check SIM, LTE antenna and registration.")

        response = urequests.get("http://example.com/")
        try:
            print("HTTP status:", response.status_code)
            if response.status_code != 200:
                raise RuntimeError("The server returned a different status than expected.")
        finally:
            response.close()
    finally:
        modem.deinit()


if __name__ == "__main__":
    main()
