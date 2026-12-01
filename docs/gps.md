# UniKnect GPS / GNSS 验证

EC200U 系列的 GNSS 是可选能力，不能仅凭系列名断言支持；本套件标注 EC200UCNAA，属于官方列出的内置 GNSS 型号。仍需实测固件命令和定位结果。[模组规格](https://www.quectel.com/product/lte-ec200u-series/) · [官方 GNSS FAQ](https://python.quectel.com/doc/quecpython/FAQ/en/hardware/gnss.html)

## 接线和运行环境

- J401 是 EC200U 模组 USB，适合电脑直接执行 AT 命令。J403/CP2105 是调试/监测路径，ST-LINK 是 STM32 控制台；不要把它们当作模组 USB AT 口。
- 定位天线接 J102/GNSS，J101 是蜂窝主天线，J103 是 Wi-Fi Scan。测试时把定位天线放在空旷无遮挡处。冷启动可能需要数分钟至十多分钟，室内超时不代表模组不支持。
- V1.0 使用说明第 18 页写的是无源 GNSS 天线；V1.1 原理图第 1 页的 J102 画有 VDD_3V3 经 R101/L101 的天线偏置支路。选天线应核对实板版本和器件装配，不能把两个版本的供电条件混为一谈。
- 按板卡说明供 5 V、至少 2 A，S201 选择 DC/USB。独立 GNSS 定位无需 SIM 卡和 PDP 激活，本脚本不会配置 APN 或主动开启 AGPS。
- 根目录面板运行在 STM32 MicroPython，使用 AT 命令；`quecgnss` 则是 EC200U 原生 QuecPython 固件里的 API，不是这条路径的依赖。

## 电脑直接测试

在仓库根目录运行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r tools/requirements.txt
.venv/bin/python tools/gps_check.py --list
```

Windows 可使用 `python -m pip install -r tools/requirements.txt`，然后将下面的 Python 路径换为 `python`，端口换为设备管理器中的 **Quectel USB AT Port**，例如 `COM7`。

Linux 上，`2c7c:0901` 的 USB interface **02** 是 AT 口，08 是 GNSS 口。`ttyUSB` 数字受其他 USB 设备影响，不能写死。例如本次 CP2105 已占用 0/1 后，AT 口是 `/dev/ttyUSB2`。可核对 `/sys/class/tty/ttyUSB*/device/../bInterfaceNumber` 或 `/dev/serial/by-id/` 中的 `if02`。[移远 Linux USB 驱动指导，第 12 页](https://forumschinese.quectel.com/uploads/short-url/cKyANMQ3KDojZyZild3Pp2ZEs5x.pdf)

```bash
.venv/bin/python tools/gps_check.py --port /dev/serial/by-id/usb-Android_Android-if02-port0 --duration 180 --nmea --log logs/gps-local.jsonl
```

脚本先读型号、固件和 GNSS 命令支持，查询当前开关状态，再按需启动。每两秒读取十进制度坐标；开启 `--nmea` 时，每十秒读一次原始 GGA/GSV 以观察搜星。原始 NMEA 仅供诊断，不能仅因出现 NMEA 就宣布定位成功。日志留在本地 `logs/`，已在 Git 中忽略，可能包含精确位置。

退出码：`0` 表示取得有效坐标；`1` 表示本轮时间窗内没有定位；`2` 表示串口、协议、固件或恢复设置失败；`130` 表示用户中断。搜索时间不足时可将 `--duration` 增至 600。

正常退出会恢复本次修改的 `nmeasrc`，并仅关闭本次启动的 GNSS。若 GNSS 原本已开启，脚本保留其运行。USB 拔出、AT 超时或事务中断后无法保证恢复，脚本会报告 `cleanup_error`，此时重新同步串口后查询 `AT+QGPS?` 和 `AT+QGPSCFG="nmeasrc"`；不要将超时后的迟到 OK 当作下一条命令的应答。

### Ubuntu 提示 Device or resource busy

先关闭占用同一端口的串口工具。若是 ModemManager 自动接管，`mmcli -L` 和 `mmcli -m 0` 可以确认模组及其 Device 路径。管理员可仅临时释放这一台设备：

```bash
# 用本机 mmcli 显示的 Device 路径替换下面示例；保持终端运行。
sudo mmcli --inhibit-device=/sys/devices/pci0000:00/0000:00:14.0/usb1/1-1
```

在另一个终端运行诊断。测试完在上述终端按 Ctrl+C 恢复系统管理。无需卸载 ModemManager 或更改全局服务启动设置。

## 如何判断 GPS 真正可用

标准命令顺序：

```text
AT+CGMM
AT+CGMR
AT+QGPS=?
AT+QGPS?
AT+QGPS=1
AT+QGPSLOC=2
```

`QGPS?` 已为 1 时无需再次启动。`QGPSLOC=2` 返回 WGS84 十进制度，程序检验完整字段、有效 2D/3D fix、卫星数和数值范围，才输出 `state: fixed`。正负号分别表达南北/东西半球，零坐标本身可以有效。HDOP 是无量纲的几何精度因子，不是误差米数。时间为 UTC，国内显示时需要加八小时；国内高德/腾讯底图还涉及 GCJ-02 转换。

- `+CME ERROR: 516`：当前尚未定位，页面显示搜星并清除旧经纬度。
- `502`：命令操作不支持，需要核对固件与模组具体型号。
- `503`：GNSS 子系统忙。
- `504`：定位会话已运行，不应反复启停。
- `505`：定位会话未启动，不等同于“不支持 GPS”。本次实测启动后的首次 NMEA 查询曾返回 505，约十秒后正常输出，定位查询一直返回 516；因此启动瞬间的 NMEA 错误要结合后续状态判断。
- `507`：相关功能未开启，例如尚未开启 NMEA 查询。
- `ERROR`、串口无应答或无法打开端口：保留具体错误，不能一概当成没搜到卫星。

同一日期/UTC 连续超过十秒不更新，页面显示 `stale` 并隐藏坐标。程序只保留当前一次定位结果，不拿上一次成功的位置冒充当前定位。[EC200U GNSS AT 手册，2.3.3–2.3.6、4](https://quectel.com/content/uploads/2024/04/Quectel_EC200U_SeriesEG912U-GL_GNSS_Application_Note_V1.2.pdf)

## STM32 MicroPython 定位面板

仅适用于已经运行套件厂商 MicroPython 的 NUCLEO-F413ZH。当前若运行 C/FreeRTOS 语音助手，应先完成电脑 USB 测试；此入口不会自动安装固件。

1. 保留原来的传感器驱动，S502 拨到 ARDU、J308 短接 1–3 和 2–4。
2. 将根目录 `sensor_panel.py`、`gnss.py`、`gps_panel.py` 保存到 STM32 的 `/flash`。
3. 将仓库现有的 `projects/voice-assistant/micropython/desk_uart.py` 也保存为板上 `/flash/desk_uart.py`。这是厂商固件 USART6/DMA 适配器，会核验 MCU 与 DMA 配置；不匹配时应停止，不能随意重建 `UART(6)` 破坏厂商接收驱动。
4. 在 Thonny 运行 `gps_panel.py`。传感器与 GPS 页每五秒切换，GPS 每两秒查询。页面不会超过 160×128 屏幕的七行；读传感器或 GPS 出错会给出提示。
5. Ctrl+C 停止，清理本次 GNSS 状态。确认实板显示正常后，才自行选择将 `main.py` 的入口切换为 `from gps_panel import main`。原入口默认仍为纯传感器面板。

此路径独占 STM32 到 EC200U 的 AT 通道，不与语音助手的联网/录放音循环同时运行。若以后整合 C/FreeRTOS，应把这些 GNSS 命令交给现有模组任务串行执行，而不是另建一个并发串口读者。

## 验证范围

2026-12-01 实板已通过 USB AT 取得有效 GNSS 定位，以下时间为北京时间：

- 型号 EC200U，固件 `EC200UCNAAR03A17M08`，USB `2c7c:0901`，interface 02 对应 `/dev/ttyUSB2`。最初被 ModemManager 独占，临时释放后即可通讯。
- 22:09:51 启动 GNSS；开始看到 3 颗 GPS 卫星。用户将天线放到室外/窗外后，GSV 中卫星数及信号增强。
- 22:11:32 首次取得有效 WGS84 坐标，耗时 **100.8 秒**，3D 定位、5 颗参与定位的卫星、HDOP 9.3。这里的首次耗时包含调整天线环境的过程，不能当作标准冷启动性能指标。
- 一次短暂停启后的 30 秒窗口尚未重新定位；随后延长读取，约 **33.9 秒**重新取得定位。22:14:17–22:14:48 共取得 **16 个 UTC 各不相同的有效 3D 定位样本**，连续 **31.5 秒**无无效定位返回；卫星数由 8 增至 14，HDOP 从 2.7 降至 1.7。没有已知真值位置做对照，因此这不是米级绝对精度测量，初始坐标和海拔仍存在收敛漂移。
- 当前 `gnssconfig` 回读为 5，按该型号手册表示 GPS + BDS。可选的 `AT+QGPSINFO` 在此固件返回 `+CME ERROR: 50`，不影响已经实测成功的定位流程。
- 结束后已回读 `+QGPS: 0`、`+QGPSCFG: "nmeasrc",1`，与测试前状态一致。同期 STM32 控制台仍输出 LTE 在线、语音唤醒采样和传感器日志；这仅验证程序继续运行，没有重新做语音对话测试。

精确位置只保留在本地、被 Git 忽略的 `logs/gps-local.jsonl` 与 `logs/gps-continuous-local.jsonl` 中。MicroPython 定位页面尚未上板验证，当前 STM32 运行的是原有 C/FreeRTOS 程序。

```bash
python -m unittest discover -s tests -v
```

自动测试覆盖十进制度和南西半球、零坐标、错误/非有限数值、分包、回显、主动上报穿插、无完整 OK 的超时、会话所有权、NMEA 设置恢复、丢失定位和冻结时间。单元测试不代替室外搜星和板端显示实测。
