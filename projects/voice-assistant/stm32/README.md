# UniKnect 桌面语音助手 · STM32 C / FreeRTOS

当前套件的小智版本使用官方设备绑定和二进制 Opus，构建时指定 `--platform xiaozhi`。本文记录智谱 GLM-Realtime 版本。两个版本共用底板驱动、EC200U AT 驱动和 WebSocket 帧处理。[小智版本入口](xiaozhi/README.md)

NUCLEO-F413ZH 上的 C 程序负责按键、屏幕、音频格式转换和智谱 GLM-Realtime 会话。EC200U 使用标准 AT 固件，通过套件的 SIM 和天线联网。板载 MIC1 与 J402 的 8 Ω 喇叭都接在模组上。板子工作时，电脑可以作为串口监视器，语音和云端连接均在板上处理。

## 在当前套件上对话

1. 保持底板和 EC200U 扩展板供电，接好 J101 主天线、J402 喇叭和 J308 串口跳线。确认 EC200U 已开机。供电和跳线位置见[硬件接线说明](../../../shared/hardware/README.md)。
2. 程序启动时先查询 4G 注册状态并激活 PDP 数据连接。显示 **PRESS TO TALK** 时可以按键。等待第一次按键期间，每 15 秒会重新查询注册和 PDP 状态，并在 COM4 报告结果。
3. 第一次短按屏板五向键会建立到智谱的 TLS 和 WebSocket 连接。屏幕显示 **LISTENING** 后开始说话，说完再按一下结束录音，也可以等六秒自动结束。板子依次显示 **SENDING**、**RECEIVING**、**SPEAKING** 和 **READY**。之后短按会直接在同一会话中开始下一轮。

待机时 STM32 持续读取服务端事件。智谱应用层的心跳在日志中显示为 `GLM HEARTBEAT`。长时间收不到事件时，固件发送 WebSocket Ping 并核对返回的 Pong。正常空闲不会触发本地会话超时。网络中断后屏幕显示 **RECONNECTING**，固件重新鉴权，开启新会话。旧会话的历史仅在原连接存续期间可用。

这条通道使用智谱的 `audio` 对话模式。待机时通过 `session.update` 请求仅输出文本，以免云端主动生成的 PCM 填满 EC200U 串口缓冲区。用户提问时切回文本加音频，等待 `input_audio_buffer.committed` 后发送一次 `response.create`。收到完整回复后让模组播放，播放过程中更新待机设置。服务端返回相同会话标识时，串口记录 `SERVER SESSION ID MATCH`。

EC200U 将麦克风录成 8 kHz 单声道 WAV。STM32 在录音结束后通过智谱的 WAV 输入模式上传原始录音，一次 append 的 Base64 数据拆成多个 WebSocket 帧发送。收到云端 24 kHz PCM 后，STM32 降采样为 8 kHz，写入模组并播放。播放完成回执来自 EC200U。当前音频路径按轮次录放，播放期间的语音打断尚未实现。

## 编译和加载

从仓库根目录运行：

```powershell
python projects/voice-assistant/stm32/build.py
python projects/voice-assistant/stm32/run_ram.py
```

第一条用 Arm GCC 编译 C 和启动汇编。第二条通过板载 ST-LINK 将 ELF 加载到 STM32 SRAM，逐段校验后启动。按 RESET 或重新供电即从原有 Flash 启动。试用助手期间若要脱离电脑，须保持板子供电；断电后需要重新加载 SRAM 版本。

在这台开发机上，构建脚本会使用已有的 PlatformIO 工具和源码。换机器时，可通过以下环境变量指定各依赖目录。

| 环境变量 | 目录内容 |
| --- | --- |
| `ARM_GCC_BIN`、`OPENOCD_DIR` | 分别包含 `arm-none-eabi-gcc` 的目录、包含 `bin/openocd` 和 `openocd/scripts` 的工具包 |
| `STM32_CMSIS_DIR` | 包含 `Core/Include`、`Device/ST/STM32F4xx` 及 STM32F413 启动汇编 |
| `FREERTOS_DIR` | 包含 `tasks.c` 和 `portable/GCC/ARM_CM4F` 的内核 |
| `FATFS_DIR`、`JSMN_DIR` | 分别包含 `ff.c`、`jsmn.h` 的源码目录 |
| `MBEDTLS_DIR` | 包含 `include` 和 `library`，用于 WebSocket 握手摘要及 Base64 |

生成持久运行版本的命令为 `python projects/voice-assistant/stm32/build.py --target flash`，产物为 `build/flash/voice.elf`。此命令只生成文件。当前板使用 SRAM 加载，以保留用户选择的振动检测开机入口。

C 程序以只读方式从这套 UniKnect 固件的 FAT 卷读取已有的 `/flash/desk_config.json` 的 `key` 字段。根证书编入 C 镜像，启动会话时与模组 UFS 内的证书逐字节核对。板上需要可用的 SIM 数据连接、正确的模组时钟及可调用 GLM-Realtime 的账户。

## 串口与诊断

STM32 使用 USART6（PG14 TX、PG9 RX，115200）连接 EC200U。ST-LINK 虚拟串口在本机为 **COM4，115200，8N1**。发送以下 ASCII 命令，以回车结束。

要在电脑上看到实时进度，在仓库根目录运行 `python projects/voice-assistant/stm32/watch_board.py --console COM4`。它会显示并追加写入 带时间戳的日志（运行后生成于 `projects/voice-assistant/stm32/logs/voice-live.log`）。关闭占用 COM4 的监视器后可以运行下方实板测试。`UPLOAD COMMIT SENT`、`FIRST CLOUD PCM`、`PLAY START` 都从本轮开始上传计时。最后一项表示 EC200U 已接受播放指令。首次握手和录音另行计时，物理出声时间需要外部测量。

| 命令 | 用途 |
| --- | --- |
| `MIC` | 使用板载麦克风录约 1.2 秒并本地回放。适合先检查喇叭和收音。 |
| `TEST` | 发送这块模组上预置的 `UFS:va_test.wav` 测试提问，用固定输入核验 4G、智谱回包及扬声器播放。另一块板需要自行提供标准 44 字节头的 8 kHz、单声道、16 位 PCM WAV。 |
| `TALK` | 等同短按一次五向键，可开始收音或提前结束本次录音。 |

## 本机实板结果

固定样音为约 2.1 秒的“三加四等于几”。旧版在板端升采样到 16 kHz 后上传，两个已建连轮次从启用音频到播完分别为 32.47 秒、32.53 秒，均收到 25,070 字节的 8 kHz 回复 PCM。

新版的第一轮测试中，COM7 独立核验了第一次触发前 PDP 已激活、助手的 TLS socket 尚未建立。触发后约 1.56 秒建立首个智谱会话。按板端计时，开始上传到发送 commit 为 8.35 秒，到首批可解码回复 PCM 为 9.47 秒，到模组接受播放为 21.21 秒。智谱的回复文本包含“七”，本轮回复 PCM 为 19,870 字节。从启用音频到播放完成为 23.52 秒。回复长度会随模型输出变化，无法将总耗时之差全部归因于上传优化。

第一轮播放完成后静置 65 秒，第二次触发复用了第一个会话，收到相同长度的回复。从开始上传到发送 commit、首批 PCM、模组接受播放分别为 8.37、9.63、21.43 秒，本轮播完耗时 23.83 秒。两轮使用已录好的样音，不包含现场说话时间。通过 COM7 主动断开 socket 10 后，STM32 检测到断线，约 1.8 秒后建立了第二个会话。

小智通过 WebSocket 发送二进制 Opus 帧，将解码和播放分开排队。作为格式对照，电脑用 FFmpeg 将同一段样音编码为 16 kHz 单声道、16 kbit/s、60 ms 固定码率 Opus，得到 36 帧、共 4,320 字节的音频负载。现有智谱通道上传 WAV 的 Base64 为 45,376 字节。两者均未计协议开销。此对照测的是数据量，小智服务和 STM32 Opus 编解码的端到端延迟仍需实测。换用小智需要适配设备身份、服务端 hello、listen 控制、二进制音频，并提供可分帧采集和播放的音频通路。[小智 WebSocket 协议](https://github.com/78/xiaozhi-esp32/blob/main/docs/websocket_zh.md) · [小智音频队列实现](https://github.com/78/xiaozhi-esp32/blob/main/main/audio/audio_service.cc) · [智谱音频格式](https://docs.bigmodel.cn/cn/guide/models/sound-and-video/glm-realtime)

在这块 EC200U 上，`AT+QAUDRD` 录音期间文件从 10,240 字节增至 20,480 字节，此时尝试以 `AT+QFOPEN` 打开同一文件读取未获文件句柄。结束录音后文件为 56,320 字节。此前本地麦克风录放测试取得 `PLAY_END 2832 ms`。

使用 [check_session.py](check_session.py) 可验证开机联网、首次触发建连、两轮之间静置 65 秒、测试语音得到“七”，以及指定模组 AT 口时的主动断链恢复。电脑端需要 pyserial。加上 `--restore-idle`，测试成功后会重新加载 SRAM 镜像，回到等待首次按键的状态。

```powershell
python projects/voice-assistant/stm32/check_session.py --console COM4 --drop-port COM7
```

入口和任务调度见 [main.c](main.c)，GPIO、USART 和 DMA 见 [board.c](board.c)，录放音与 TLS 的 AT 驱动见 [modem.c](modem.c)，音频处理和 WebSocket 协议见 [session.c](session.c)。[移远 SSL 应用手册](https://quectel.com/content/uploads/2024/02/Quectel_EC200UEG91xU_Series_SSL_Application_Note_V1.2.pdf) · [智谱 GLM-Realtime](https://docs.bigmodel.cn/cn/guide/models/sound-and-video/glm-realtime)
