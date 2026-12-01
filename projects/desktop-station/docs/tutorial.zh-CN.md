# UniKnect 桌面环境监测站：把界面、按键和喇叭用起来

上次先贴了一张点亮照片，评论里有人问完整教程，也有人问屏幕能不能做动态界面。这次把后面的调试过程和代码补上。

第一版能显示温湿度、光照和三轴数据，但屏板上的五向键只对应一个 ADC 数字。按了以后数字会变，却没有页面可切。这次先把这个地方补好：数据分开显示，五向键负责操作，喇叭用来播报状态。另外，把 GPS 和真正经 EC200U 发出的 4G 请求分别测了一遍。

## 先看看这套板子里有什么

手上这套 UniKnect Gen1 Pro 是三层叠起来的。

**底层是 NUCLEO-F413ZH。** STM32F413 负责跑程序、采集数据、画屏和处理按键，ST-LINK 用于下载、调试和串口日志。本次实板读到 1.5 MB Flash、320 KB SRAM。

**中间是 QADP-EC200UCNAA-Arduino 扩展板。** 主要部件和接口有：

- EC200U LTE Cat.1 模组，负责蜂窝通信和模组侧功能；
- 板载贴片物联网卡、Nano SIM 卡座；
- 温湿度传感器，按 AHT20 兼容协议读取，I²C 地址 `0x38`；
- LIS2DH12 三轴加速度计，地址 `0x19`；
- R316 光敏电阻，接 STM32 的 PC5/A5 模拟输入；
- MIC1 模拟麦克风、J402 喇叭接口，音频通路在 EC200U 侧；
- J101 蜂窝天线、J102 GNSS 天线、J103 Wi-Fi Scan 天线接口；
- 模组 USB、CP2105 调试／监测串口，以及其他扩展接口。

**上面是 1.8 英寸 TFT Shield。** ST7735 系列彩屏，原生显示区为 128×160，带五向按键。按键用电阻分压输出不同的 ADC 值，需要在程序里区分方向并消抖。

板上的 **ESIM 丝印指贴片物联网卡**。S501 拨 ESIM 使用板载卡，拨 USIM 使用自己的 Nano SIM。先断电切换，再上电检查卡和网络；套餐、激活和远程配置能力以随板资料为准。本文不展示 ICCID、IMSI 或手机号。

本次用到的外接件是 LTE/GNSS 天线、喇叭和供电／数据线。Wi-Fi Scan、存储卡等接口没有参加这次验收。

[官方套件介绍](https://www.quectel.com.cn/product/uniknect-gen1-pro%E5%BC%80%E5%8F%91%E5%A5%97%E4%BB%B6) · [官方资料和原理图](https://github.com/quectel-develop/uniknect-micropython)

## 供电和接线先分清

断电后按主控板、扩展板、屏板的顺序叠接。底板 ST-LINK 接电脑，中间板单独供 5 V，按手册建议准备至少 2 A 输出，S201 选择 DC/USB。

随后检查：

1. S502 拨 ARDU，让 STM32 读两颗 I²C 传感器。
2. J308 分别短接 1–3、2–4，接通 STM32 与 EC200U 的主串口。
3. LTE 天线接 J101，定位天线接 J102。GNSS 天线要结合板卡版本选型，并放在无遮挡处。
4. 喇叭接 J402。上传音频、独立测试 AT 时，再把 J401 接到电脑。

![三层套件接线](../../../shared/hardware/uniknect-wiring.png)

ST-LINK 是主控调试和日志通道，J401 是模组 USB，J403/CP2105 用来调试或监测串口。几个口都会让电脑出现设备，不能只凭“看见一个串口”判断接对了。本机模组 USB 的 interface 02 对应 `/dev/ttyUSB2`；拔插或换电脑后要重新确认。

## 从一页数字改成能操作的界面

第一版用 MicroPython 先验证外设。这一版使用 STM32 原生 C，两套入口分别保留。环境页放大了温湿度，光敏读数变成一条长度会变化的条形，三轴数据用一个小点表示倾斜方向。

![新版环境页，实板帧缓冲读回](images/board-buffer-environment.png)

遮住光敏元件，条形会变化；慢慢倾斜板子，姿态点跟着移动。光照显示的是原始 ADC，未标定成 lux；三轴数据包含重力，也不作为磁罗盘使用。

操作统一成几条：左右切页，中键执行当前页操作，长按中键约 0.9 秒切换声音。设置页用上下选择、中键调整，能设置语音、轮播、坐标隐藏和音量等。

![新版设置页，实板帧缓冲读回](images/board-buffer-settings.png)

上面这些新版配图来自**STM32 实际帧缓冲读回，不是相机实拍**。真实屏幕也在现场确认过。公开图片保持坐标隐藏，不展示真实位置二维码。

这次确实遇到过白屏。当时串口的温湿度还在更新，屏幕却没有内容。我先读回帧缓冲，确认图像已经生成；再切回原来能显示的程序，核对实际 GPIO、SPI 和初始化命令。最后采用实板的原生扫描参数、`(2,1)` 显示偏移，并补上片选／DC 建立时间和 SPI 发送完成等待，屏幕才恢复正常。

最后一轮验收中，按设备运行计数得到平均约 **8.87 帧/秒**；串口触发控制的最大观测响应为 **27.9 毫秒**，实体键另有 60 毫秒消抖。它适合做数值、条形、姿态点和状态动画，本文没有把它当成视频显示器测试。

## 状态语音怎么来的

提示音由电脑上的 Edge TTS 生成，再压缩成 MP3，上传到 EC200U 的 UFS。STM32 通过 `AT+QAUDPLAY` 请求播放，声音从 J402 的喇叭输出。

通用提示包一共 14 条，覆盖启动、页面说明、定位状态、起点记录和声音开关等。使用 `zh-CN-XiaoxiaoNeural`，24 kHz 单声道、32 kbit/s，总计 298,326 字节。合成时需要电脑联网，板子播放已存好的提示音不需要现场再合成。

上传脚本先检查空间，再逐块写入、读回比对哈希。它不会为了放提示音而清理板上的其他文件。静音也检查了模组回读值：静音为 0，恢复为设置的音量。环境播报拿到了播放完成回执，现场也确认能听到声音。

[Edge TTS](https://github.com/rany2/edge-tts) · [提示词和音频清单](../assets/manifest.json)

## 4G 这次到底验证了什么

这部分单独做，免得把电脑联网和模组联网混在一起。

模组返回 `+CPIN: READY`、`+CEREG: 0,1` 和 `+CGATT: 1` 后，通过 EC200U 内部的 HTTP 客户端向公网回显服务发了三条匿名 JSON。每条带不同的序号和随机标记，再检查服务器回包中的内容是否一致。

三次均返回 **HTTP 200**，内容逐条匹配，耗时分别为 **1.48、1.26、1.28 秒**。电脑在这里负责通过 USB 发 AT 指令和读结果，HTTP 请求由 EC200U 经蜂窝网络完成。

```bash
python projects/desktop-station/tools/lte_post_check.py --port /dev/ttyUSB2
```

这是使用匿名测试数据的 HTTP 连通性检查，没有上传定位、Key 或 SIM 标识。它验证了 4G 上行和回包，还不能代表长期连续上传、远端历史记录或手机告警服务已经完成。相关业务接口要在此基础上继续实现。

## GPS 也拿到了有效坐标

这块 EC200U 的固件为 `EC200UCNAAR03A17M08`。定位的关键不是 `AT+QGPS=1` 返回 OK，而是后续 `AT+QGPSLOC=2` 真正返回有效位置和时间。

刚开始只看到 3 颗 GPS 卫星。把天线移到室外／窗外后，第一次有效定位用了 100.8 秒。这个时间包含调整天线的过程，不能作为标准冷启动指标。

随后连续 31.5 秒取得 16 个时间不同的有效 3D 定位样本，参与定位的卫星从 8 增到 14，HDOP 从 2.7 降到 1.7。桌面站最终验收时读到 23 颗卫星、HDOP 0.8。HDOP 不是误差米数，本次没有用已知真值位置测绝对精度。

![卫星时钟页，坐标已隐藏](images/board-buffer-gps.png)

代码还附了日照和出发点记忆页面：日照按位置与日期离线估算；出发点保存在 RAM，显示直线距离和正北参考方位。这两页作为定位扩展实验保留，不是日常看温湿度的必需流程。

![日照扩展页](images/board-buffer-daylight.png)
![出发点记忆扩展页](images/board-buffer-outing.png)

围栏阈值做了模拟坐标回归，记录起点和开关控制做了实板测试；没有将“实地走出 200 米再回来”写成已完成的验证。

[GPS 接线、命令与记录](../../../docs/gps.md) · [NOAA 日照计算公式](https://gml.noaa.gov/grad/solcalc/solareqns.PDF)

## 高德放在扩展实验里

高德并不是桌面环境监测必须要接的服务。这次只是顺便验证“坐标转换—逆地理编码—天气查询—位置二维码”这条路径，单独保留工具和说明。

测试时返回深圳市、晴、20°C、湿度 85%，数据发布时间为 2026-12-02 00:00:18。天气卡、中文天气播报和手机扫描二维码都已确认正常。

![天气扩展页，测试时的数据](images/board-buffer-weather.png)

**这一部分由电脑工具访问高德并生成语音，使用电脑网络。** Key 留在本地，不放进固件源码。板上显示最后同步的数据及发布时间。它和上一节的 EC200U 4G 上传测试是两条不同路径。

GPS 的 WGS84 坐标先转换为高德坐标，再查询地址和天气。精确位置、完整地图链接和动态天气缓存不放进公开仓库。

[高德接入方法](../README.md#高德地址天气和地图) · [官方坐标转换文档](https://lbs.amap.com/api/webservice/guide/api/convert)

## 代码和运行方法

项目提供源码、通用提示音、测试脚本和已验收的 SRAM 镜像。第一次体验可以先使用预编译镜像：

```bash
python -m pip install -r projects/desktop-station/tools/requirements.txt
python projects/desktop-station/tools/upload_audio.py --port /dev/ttyUSB2
python projects/desktop-station/tools/load_ram.py --elf projects/desktop-station/releases/desktop-station-2.0-sram.elf
```

需要自己编译时，按 [项目 README](../README.md) 准备 Arm GNU 工具链和固定版本的 CMSIS 头文件，再运行 `tools/build.py`。

当前是 **SRAM 演示版**。加载器检查芯片、段地址和读回数据，不写 Flash；复位或断电后会回到板上原程序，需要重新加载。调试前保存了原 Flash 的完整备份并做两次读取校验，备份可能含私有配置，因此不作为公开附件。

回归测试可执行：

```bash
python projects/desktop-station/tools/test.py
python projects/desktop-station/tools/check_board.py --console /dev/ttyACM0 --at /dev/ttyUSB2 --capture
```

本次通过 20 项 Python 测试和两个 C 逻辑测试程序；六页控制、静音回读、播报完成、GPS 和传感器也做了实板验收。[验证记录](verification.json)

## 接下来准备做夜间灯光值守

现有看板先保留。下一步准备把光敏和麦克风用在一个更具体的地方：夜间灯还亮着，长时间又没有检测到活动声，就通过 4G 和 Server酱给主人发提醒，再用板载灯演示自动关闭。

这里要注意，安静不等于没人，不能直接判断主人是否在加班。后续要补光照与声音校准、连续时长判断、活动出现后的取消，以及异常情况下保持灯原状态的处理。声音只在本地计算强弱，不做环境录音上传。

**这部分尚未完成实板验收，不列入本次已实现功能。** 先用板载 LED 演示，也没有对房间里的真实灯具执行开关操作。

## 保留第一次拆箱的三个片段

![第一次点亮实拍](https://forumschinese.quectel.com/uploads/default/original/2X/2/24d59dc923df8a1f75ad4a761be0e20b7cb3dba0.jpeg)

这张实拍中的 25.7°C、54.6% 是首版点亮时的读数。下面三个动图分别是开箱、取出屏板和连接天线，方便第一次拿到套件的朋友辨认部件。

![原始开箱动图](https://oscimg.oschina.net/AiCreationCover/up-d270b52f4c3249403fbeae610a94c4dc.gif)
![原始屏板展示动图](https://oscimg.oschina.net/AiCreationCover/up-cddc55a13d1a4c05d77352a7b0261ee4.gif)
![原始天线连接动图](https://oscimg.oschina.net/AiCreationCover/up-77d3eb7ec00c8361be430c9c005fb12f.gif)
