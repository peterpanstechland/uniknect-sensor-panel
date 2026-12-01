# UniKnect 桌面环境监测站 2.0

把“每秒打印几行数字”的监测站做成可以翻页、操作和听状态的小桌面设备。底板 STM32F413 运行原生 C，EC200U 保持标准 AT 固件。中文状态音频由电脑使用 Edge TTS 生成，写入模组 UFS 后由 J402 喇叭播放。

这是 **SRAM 演示镜像**：加载器逐段检查地址和读回字节，不写 Flash。运行中可用实体键操作；复位、掉电后会回到板上原固件，需要再次加载。它与仓库中的 MicroPython 面板、语音助手是不同入口。

## 先认清套件

- 底层 **NUCLEO-F413ZH**：STM32F413 Cortex-M4 主控，板载 ST-LINK。实板识别为 1.5 MB Flash、320 KB SRAM。负责界面、按键、传感器、GPS 结果处理和控制逻辑。
- 中层 **QADP-EC200UCNAA-Arduino / UniKnect Gen1 Pro 扩展板**：EC200U Cat.1 模组、贴片物联网卡、Nano SIM 卡座、温湿度传感器、LIS2DH12 三轴加速度计、光敏电阻、模拟音频、USB/串口和天线接口。
- 顶层 **1.8 英寸 TFT Shield**：ST7735 系列 128×160 彩屏、五向电阻分压按键。本程序按实板原生扫描方向及 `(2,1)` 显示偏移输出，逻辑画面为横向 160×128。
- 本次还用到 LTE 天线、GNSS 天线、J402 喇叭以及供电／数据线。Wi-Fi Scan、存储卡等属于其他扩展接口，本项目没有把它们算作已验证功能。

**ESIM 丝印指板载贴片物联网卡。** S501 拨 ESIM 使用板载卡，拨 USIM 使用 Nano SIM；先断电切换，再上电识别。卡的套餐、激活方式和是否支持远程配置，以随板卡资料为准。本项目不读取或公开 ICCID、IMSI、手机号。

[官方套件介绍](https://www.quectel.com.cn/product/uniknect-gen1-pro%E5%BC%80%E5%8F%91%E5%A5%97%E4%BB%B6) · [官方硬件资料与示例](https://github.com/quectel-develop/uniknect-micropython) · [仓库共用接线说明](../../shared/hardware/README.md)

## 接线

1. 断电后叠接三层 Arduino 排针，检查方向、针脚和间隙。
2. Nucleo 的 ST-LINK 接电脑。中间板单独供 5 V，电源按板卡手册建议具备至少 2 A 输出，S201 拨 DC/USB。
3. S502 拨 ARDU；J308 分别短接 1–3、2–4。LIS2DH12 地址为 `0x19`，温湿度地址为 `0x38`。
4. LTE 天线接 J101；GNSS 天线接 J102，放在室外无遮挡处；喇叭接 J402。天线有源／无源适配需核对实板版本，见 [GPS 说明](../../docs/gps.md)。
5. 上传音频、独立诊断 GPS 时，把 J401 模组 USB 接电脑。J403/CP2105 是调试与串口监测路径，不是本文上传脚本使用的 USB AT 口。

![三层套件接线](../../shared/hardware/uniknect-wiring.png)

## 页面与五向键

左右键翻页，中键执行当前页操作，长按中键约 0.9 秒切换声音。

- **环境监测**：温湿度卡片、光敏 ADC 条和二维姿态点。中键播报当前页面状态。光照是原始 ADC，三轴数据包含重力，没有把它们换算成未标定的 lux 或姿态导航精度。
- **卫星时钟**：GPS/北斗定位状态、卫星数、HDOP、UTC+8 时钟。默认隐藏精确坐标；定位失效后不显示旧坐标冒充当前位置。
- **本地日照**：根据位置和日期在板上计算日出、日落及日落倒计时。采用 NOAA 近似公式，属于日照估算，不包含建筑遮挡或天气。
- **出行记忆**：定位质量达到 `HDOP ≤ 3` 且至少 6 颗卫星时，上键记录本次起点，下键开关范围提醒。距离和方位是相对起点的直线几何关系，箭头以地图正北为参考；本套件没有使用磁力计。起点仅保存在 RAM。
- **城市天气**：可选电脑工具同步高德室外天气与发布时间。中键播放这次天气的 Edge TTS 语音；上键显示／隐藏对应位置的高德二维码，下键向运行中的电脑工具请求刷新。二维码对应最近同步的位置。
- **设备设置**：上下选择，中键调整状态语音、自动轮播、隐藏坐标、围栏半径（100/200/500 米）和音量（0–5）。

围栏使用 30 米迟滞和连续三个合格定位结果确认状态；定位质量差或丢失时重置计数。本次测试覆盖模拟坐标下的阈值行为，未将它宣称为实地走出围栏的验证。

## 准备与构建

想先直接体验，可以使用 [已验收的 SRAM 镜像](releases/desktop-station-2.0-sram.elf)，先安装下方 Python 依赖、上传状态音频，再执行：

```bash
python projects/desktop-station/tools/load_ram.py --elf projects/desktop-station/releases/desktop-station-2.0-sram.elf
```

镜像的哈希与验收范围见 [release.json](releases/release.json)。它不包含高德 Key、位置数据或原固件备份。

以下流程以 Linux 为例，从仓库根目录执行。已提交的字库可以直接编译，只有修改文字时才需要重新生成字体。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r projects/desktop-station/tools/requirements.txt
# 系统安装的 Arm GNU 工具链也可以用；构建脚本支持 ARM_GCC 指定可执行文件。
sudo apt-get install gcc-arm-none-eabi libnewlib-arm-none-eabi fonts-noto-cjk fonts-dejavu-core ffmpeg

mkdir -p projects/desktop-station/build/deps
git clone --depth 1 --branch 5.9.0 https://github.com/ARM-software/CMSIS_5.git projects/desktop-station/build/deps/CMSIS_5
git clone https://github.com/STMicroelectronics/cmsis-device-f4.git projects/desktop-station/build/deps/cmsis-device-f4
git -C projects/desktop-station/build/deps/cmsis-device-f4 checkout 8c79dcf2f1d866d139a5d66240083ae6194b6dd1

export CMSIS_CORE_DIR="$PWD/projects/desktop-station/build/deps/CMSIS_5/CMSIS/Core"
export STM32_DEVICE_DIR="$PWD/projects/desktop-station/build/deps/cmsis-device-f4"
.venv/bin/python projects/desktop-station/tools/build.py
```

CMSIS Core 5.9.0 对应提交 `2b7495b8535bdcb306dac29b9ded4cfb679d7e5c`。构建生成 `build/station.elf`，加载器拒绝任何超出 F413 SRAM 的段。

## 上传状态语音并运行

仓库已包含 14 条通用提示语、音频和 SHA256 清单，总音频 298,326 字节。由 Edge TTS 的 `zh-CN-XiaoxiaoNeural` 生成，再压缩为 24 kHz 单声道、32 kbit/s MP3。状态语音合成需要电脑联网；板上播放已存的 MP3 不需要在线合成。

```bash
# 先确认实际 USB AT 端口；下面是本机示例。
.venv/bin/python tools/gps_check.py --list
.venv/bin/python projects/desktop-station/tools/upload_audio.py --port /dev/serial/by-id/usb-Android_Android-if02-port0
.venv/bin/python projects/desktop-station/tools/load_ram.py
```

上传工具只处理内容寻址的 `ds_*.mp3`，预先检查空间，逐块写入、读回并校验；同名且一致的文件直接复核，不删除板上其他文件。需要重新生成声音时运行 `tools/make_audio.py`，然后重新上传音频、编译并加载，以保持文件清单一致。

Linux 下若串口提示被占用，先检查 ModemManager；若 ST-LINK 没有访问权限，配置 pyOCD 官方 udev 规则，或临时仅给这一个 USB 设备授予当前用户访问权限。本次调试使用的临时授权会随拔插失效。详见 [GPS 诊断说明](../../docs/gps.md)。

## 高德地址、天气和地图

此部分单列为定位扩展实验，不是桌面环境监测的必需功能。

这部分是**可选电脑工具**，基础板端功能不依赖它。电脑读取新的 GPS 坐标，使用高德 Web 服务 Key 做坐标转换、逆地理编码和天气查询，再把城市图像、天气数值、地图二维码和生成的天气 MP3 同步到板上。Key 不放进固件源码或串口数据中。

```bash
.venv/bin/python projects/desktop-station/tools/configure_amap.py
.venv/bin/python projects/desktop-station/tools/weather_bridge.py \
  --console /dev/ttyACM0 \
  --at /dev/serial/by-id/usb-Android_Android-if02-port0 \
  --allow-location-sharing --show --speak
```

配置输入不回显，保存在被 Git 忽略、权限为 600 的 `local/amap-config.json`。`--allow-location-sharing` 明确请求把这次 GPS 位置发送给高德。精确地图链接、API 结果和动态天气语音留在 `local/`；公开文章和截图应保持坐标隐藏，并避免展示真实位置二维码。

添加 `--watch` 可让工具继续运行，响应天气页下键和每 15 分钟的刷新；手动刷新最小间隔为一分钟。工具关闭后，板上仍保留最后同步的天气，页面标注发布时间，较旧数据会提示“较旧”。地图是最近同步位置，不是持续移动导航。动态天气音频采用 24 kbit/s MP3 缓存；空间紧张时只轮换本工具在本地清单中登记、且读回哈希一致的旧 `dw_*.mp3`，保留正在引用的天气文件和其他文件。

高德需要 **Web 服务 API** 类型 Key，Javascript API Key 类型与配额不能混用。接口顺序为 WGS84→高德坐标（GCJ-02）→逆地理编码→通过 adcode 查天气。不能直接把 GNSS 的 WGS84 坐标当成高德坐标。天气来自高德区域服务，环境页来自本板传感器，二者表示不同测量环境。

[坐标转换](https://lbs.amap.com/api/webservice/guide/api/convert) · [逆地理编码](https://lbs.amap.com/api/webservice/guide/api/georegeo) · [天气](https://lbs.amap.com/api/webservice/guide/api/weatherinfo) · [地图 URI](https://lbs.amap.com/api/uri-api/gettingstarted)

## 验证与运行边界

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m unittest discover -s projects/desktop-station/tests -v
.venv/bin/python projects/desktop-station/tools/test.py
.venv/bin/python projects/desktop-station/tools/check_board.py \
  --console /dev/ttyACM0 --at /dev/serial/by-id/usb-Android_Android-if02-port0 --capture
```

实板工具检查页面控制、静音的模组音量回读、播报完成、传感器和 GPS，并将精确坐标隐藏后读回帧缓冲。配图如果来自帧缓冲，会明确标为“非实拍”。播放完成回执不代替声学录音或听感评估。

2026-12-02 最终六页实板验收通过：运行计数得到平均约 **8.87 帧/秒**，串口触发控制的最大观测响应 **27.9 ms**；实体键另有 60 ms 消抖。验收时 GPS 为 3D、23 颗卫星、HDOP 0.8；当地天气、天气播报和手机扫描地图二维码也由现场使用者确认正常。[验证记录](docs/verification.json)

源文件分工：`hardware.c` 负责引脚、I²C、ADC、SPI、串口；`sensors.c` 处理测量；`modem.c` 串行调度 AT；`core.c` 处理定位与按键状态；`context.c` 接收地图／天气；`ui.c` 绘制界面。AT 通道由一个状态机串行处理，不让多个读者抢同一份应答。

参考：[NOAA 日照计算公式](https://gml.noaa.gov/grad/solcalc/solareqns.PDF) · [Edge TTS](https://github.com/rany2/edge-tts) · [字体来源与许可](docs/font-licenses.md)。

## 4G 匿名上传检查

`tools/lte_post_check.py --port /dev/ttyUSB2` 使用 EC200U 内置 HTTP 客户端，经 LTE 向公网回显服务发送匿名测试 JSON，并核对服务器返回的随机标记与序号。电脑只负责串口指令。实测三次均为 HTTP 200，内容一致，耗时 1.48 / 1.26 / 1.28 秒。这是 HTTP 连通性诊断，不是生产遥测或认证客户端，不接受 GPS、Key 或用户文件作为上传内容。

## 后续灯光值守

计划使用光敏与本地声音强弱判断“夜间灯亮且长时间无活动声”，经 Server酱提醒，再以板载 LED 演示自动关闭。该流程尚未实板验收；安静不代表无人，不把它作为当前版本已完成功能。
