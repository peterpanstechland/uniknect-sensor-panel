# UniKnect Gen1 Pro 接线与 C 驱动

适用组合为 NUCLEO-F413ZH、QADP-EC200UCNAA-Arduino 扩展板和 1.8 英寸 TFT Shield。三层通过 Arduino 排针叠接；改用 STM32 C 固件后，走线与 MicroPython 版相同。在 CubeMX 中选 NUCLEO-F413ZH，先启用项目使用的外设，再给相应器件接入驱动。[STM32CubeF4（HAL、LL、CMSIS 和示例）](https://github.com/STMicroelectronics/STM32CubeF4)

## 三层板与 SIM 选择

- NUCLEO-F413ZH 是主控和 ST-LINK 调试底板；本次识别到 1.5 MB Flash、320 KB SRAM。
- 中层扩展板提供 EC200U Cat.1、温湿度、三轴加速度、光敏、模拟 MIC/扬声器、天线和 USB/串口接口。
- 顶层 TFT Shield 提供 128×160 彩屏与五向 ADC 按键。
- S501 的 ESIM 位置选择板载贴片物联网卡，USIM 位置选择 Nano SIM 卡座。断电切换后重新上电识别；套餐、激活与远程配置能力以随板卡资料为准，不将卡片标识或账号配置放进公开日志。
- J101 是 LTE 天线，J102 是 GNSS，J103 是 Wi-Fi Scan；Wi-Fi Scan 不作为本项目的数据联网链路。

当前桌面站 2.0 的接线、中文页面与播报流程见 [项目说明](../../projects/desktop-station/README.md)。

| 器件 | 实际信号路径 | C 端需要什么 | 首次验证 |
| --- | --- | --- | --- |
| EC200U 4G 模组 | USART6：PG14/D1 是 STM32 TX → 模组 RX，PG9/D0 是 STM32 RX ← 模组 TX。J308 短接 1–3 和 2–4。 | UART 收发、AT 命令应答和主动上报解析。保留模组标准 AT 固件即可。 | 模组上电后发送 `AT\r`，等到 `OK`；再发 `AT+CGMR\r` 读固件版本。 |
| LIS2DH12 三轴加速度 | I²C1，PB8/D15 为 SCL，PB9/D14 为 SDA；S502 拨 ARDU。实板 7 位地址 `0x19`。 | ST 的 `lis2dh12_reg.c/.h`，把读写回调接到 HAL I²C。 | 读 `WHO_AM_I` 寄存器 `0x0F`，应返回 `0x33`。 |
| AHT20 温湿度 | 与加速度计共用 I²C1，实板 7 位地址 `0x38`。 | 按 AHT20 协议触发测量、等待测量结束、读回并换算。 | 读取环境温湿度。 |
| ST7735 系列 TFT 屏 | SPI1，SCK 是 PA5/D13，MOSI 在 D11，片选为 PD14/D10，数据/命令为 PF12/D8。 | ST7735 屏初始化与绘图驱动，底层用 HAL SPI 和两个 GPIO。 | 先整屏填色，再画文字。 |
| 光敏电阻 R316、五向键 | 本套件程序分别读 PC5/A5（ADC1_IN15）、PC1/A3（ADC1_IN11）。 | ADC 采样。按键用电阻分压，先读松手和各方向的实测值再划分区间。 | 遮住光敏电阻、拨动五向键，分别看数值变化。 |
| MIC1 麦克风、J402 扬声器 | 都接在 EC200U 侧。STM32 通过上述 USART6 控制模组。 | 沿用模组音频 AT 命令，录音用 `AT+QAUDRD`，本地播放用 `AT+QAUDPLAY`。 | 先录短 WAV，再让模组播放。实时 PCM 收发能力需另行验证。 |

上表列的是 7 位 I²C 地址。STM32F4 HAL 的 `HAL_I2C_Mem_Read` 等接口接收左移一位的地址，例如 `0x19 << 1`。ST 的 Nucleo 手册表 16 列出 D11 可经焊桥接 PA7 或 PB5；上游 F413ZH MicroPython 定义为 PA7，移植另一块底板时核对其焊桥。A5 也有模拟/I²C 复用选项；本套件用 PC5 读光敏，用 D14/D15 接 I²C。[ST 底板手册表 16](https://www.st.com/resource/en/user_manual/um1974-stm32-nucleo144-boards-mb1137-stmicroelectronics.pdf) · [F413ZH MicroPython 引脚定义](https://github.com/micropython/micropython/blob/master/ports/stm32/boards/NUCLEO_F413ZH/mpconfigboard.h) · [ST 的 LIS2DH12 C 驱动](https://github.com/STMicroelectronics/lis2dh12-pid)

## 串口、供电与 RTOS

- 底板的 ST-LINK 供 STM32 下载、调试和虚拟串口输出。扩展板 J401 直连 EC200U USB，可在电脑上独立测试 AT。此前这台电脑分别枚举为 COM4 和 COM7；C 程序中选择的是 USART6。
- 按当前套件接法，扩展板单独供 5 V，电源按厂商建议具备至少 2 A 输出，S201 拨 DC/USB。要联网时接好 J101 主天线，S501 依所用卡选择；需要手动开机时使用 S204/PWRKEY。
- 振动识别的 C/RTOS 版本可以先让采集任务按 100 Hz 读 LIS2DH12，一个模组任务独占 USART6 并解析 AT 应答，推理任务从队列取数据。这样屏幕刷新和模组应答的等待时间不会占住采样任务。现有 MicroPython 版本使用模组录制短 WAV，读取文件有窗口间隙，换用 RTOS 时仍要考虑这个硬件接口。

[套件接线图](uniknect-wiring.png)
