# UniKnect 套件示例

## 桌面环境监测站 2.0

[完整使用与构建说明](projects/desktop-station/README.md) · [六页中文界面源码](projects/desktop-station/firmware/ui.c) · [Edge TTS 提示音](projects/desktop-station/assets/manifest.json)

STM32F413 原生 C 实现环境、卫星时钟、日照、出行记忆、城市天气和设置页面。五向键切页和设置，EC200U 播放预先生成的中文状态音频。基础监测、GPS 和日照计算在板上运行；高德位置／天气与动态天气语音由可选电脑工具同步到板上，Key 留在本地。当前交付采用 **SRAM 加载**，不改写 Flash；复位或断电后需重新加载。

## 4G 桌面语音助手

NUCLEO-F413ZH 运行 C 和 FreeRTOS，通过 EC200U 连接小智。按屏板五向键提问，板载麦克风收音，J402 喇叭播放流式回复。[小智版构建、接线与实测](projects/voice-assistant/stm32/xiaozhi/README.md) · [语音助手项目目录](projects/voice-assistant/README.md)

## 桌面环境监测站

[启动脚本](main.py) · [传感器面板](sensor_panel.py) · [4G 入网测试](lte_check.py)

传感器程序运行在 **STM32 的套件 MicroPython 固件**上，EC200U 保持标准 AT 固件。
它使用固件提供的 `quectel`、`ahtx0`、`lis2dh12` 和 `st7735`，并不是把根目录脚本上传到 EC200U 的 QuecPython 环境。

## GPS / 北斗定位

[接线、测试及状态说明](docs/gps.md) · [电脑 USB AT 诊断](tools/gps_check.py) · [可选定位面板](gps_panel.py)

先通过模组 J401 的 USB AT 口独立验证 GNSS。定位不要求 SIM 卡或 4G 入网；只有取得有效经纬度才算成功，`AT+QGPS=1` 返回 OK 仅表示启动。
STM32 MicroPython 面板可每五秒轮播传感器和定位页，显示经纬度、卫星数、HDOP、海拔与 UTC。当前运行 C/FreeRTOS 语音程序时，先用电脑诊断；MicroPython 面板入口不能直接在 C 固件上运行。

本地回归测试：`python -m unittest discover -s tests -v`。
