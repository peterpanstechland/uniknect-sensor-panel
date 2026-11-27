# UniKnect 接入小智官方平台

NUCLEO-F413ZH 运行 C 和 FreeRTOS。EC200U 负责 4G、TLS、MIC1 录音与 J402 喇叭播放。STM32 自己完成平台鉴权、WebSocket 收发和定点 Opus 编解码。电脑只在加载 SRAM 程序和查看串口时使用。按 RESET 或断电后，套件会从原来的 Flash 入口启动。

## 按键和绑定

1. 接好 J101 主天线、J308 串口跳线和 J402 喇叭，给两块板供电。[套件接线](../../../../shared/hardware/README.md)
2. 上电并启动程序后，STM32 查询 4G 注册、激活 PDP，向小智官方 OTA 接口请求设备配置。首次使用若 COM4 出现 `XZ PAIR CODE`，在小智控制台的智能体下选择「添加设备」，输入本板提供的码。设备身份由 STM32 UID 派生，同一块板重新加载后可继续使用原绑定。[小智控制台](https://xiaozhi.me/console)
3. 屏幕显示 **PRESS TO TALK** 后短按屏板五向键。看到 **LISTENING** 就可以说话，首次 WebSocket 握手与收音并行。说完再按一下结束录音，最长六秒。即使在握手完成前结束录音，板子也会在连好后上传这一轮。开始播放时屏幕显示 **SPEAKING**。等 **READY** 后再次短按可在同一连接继续问。

## 平台和音频路径

开机走 HTTPS 请求官方 OTA 配置。板子检查绑定状态，从 `websocket` 字段取服务地址、协议版本及授权信息。TLS 使用 DigiCert Global Root G2。WSS 握手带设备 ID、客户端 ID、协议版本和服务端下发的授权信息。随后协商 Opus，通过服务端返回的 `session_id` 发送手动模式的 `listen.start`、二进制音频帧和 `listen.stop`。待机时使用 Ping/Pong，连接丢失后重新取配置并建会话。[小智官方 OTA 实现](https://github.com/78/xiaozhi-esp32/blob/main/main/ota.cc) · [小智 WebSocket 协议](https://github.com/78/xiaozhi-esp32/blob/main/docs/websocket_zh.md)

板载 MIC1 先录成 8 kHz 单声道 WAV。结束录音后，STM32 读取采样，使用 Opus 每帧编码 60 ms，再合并多帧发送。USART6 的接收 DMA 与上一批录音的编码并行。带默认 8 MHz ST-LINK 参考时钟的 Nucleo 在音频期间尝试 460800 波特，缺少参考时钟时使用内部时钟并从 230400 起试。程序验证模组的速率回读，结束后恢复 115200。电脑上的 COM4 日志始终使用 115200。[Nucleo 时钟配置](https://www.st.com/resource/en/user_manual/dm00244518-stm32-nucleo144-boards-mb1137-stmicroelectronics.pdf)

小智 ESP32 的播放任务在 PCM 队列出现数据时唤醒，直接把该块采样送给音频芯片。默认 Opus 帧为 60 ms，解码队列最多容纳 1200 ms，播放队列最多容纳两块 PCM。[官方队列定义](https://github.com/78/xiaozhi-esp32/blob/main/main/audio/audio_service.h#L36-L40) · [官方播放任务](https://github.com/78/xiaozhi-esp32/blob/main/main/audio/audio_service.cc#L297-L321)

小智 ESP32 的应用任务在发送队列有数据时取出上行音频包，经既有连接发送。套件的板载 MIC1 由 EC200U 录成文件，停录后 STM32 才开始读文件并编码。实测这版模组的 `AT+QAUDRD=?` 返回文件名及格式 13，`AT+QPCMV=?` 返回 CME 58。[小智上行发送](https://github.com/78/xiaozhi-esp32/blob/main/main/application.cc#L245-L252) · [板载录音期间的文件读取实测](../README.md)

本套件的扬声器接在 EC200U 上。STM32 将最初的 Opus 包按 180 ms 一批解码，向模组的 WAV 写入约 1.08 秒语音就启动播放。后续通常按 360 ms 一批追加，发送 DMA 写上一块 PCM 时，CPU 可以解码下一块。如果可播放余量低于 700 ms，程序在等待下个网络包之前，会把已收到的完整音频先送给播放器。短于起播缓冲的回复在收到结束事件时收尾并播放。仅在临时文件空间紧张或供数赶不上播放时换文件。每次换段的位置取已确认写入的样本数。

串口的 `XZ LATENCY` 每轮给出处理录音和上传、提交至云端首包、首包至板端起播，以及三项合计。起播指 EC200U 接受播放命令。可通过 `XZ PLAY CHECK` 核对播放器启动次数和音频时长，通过 `XZ REBUFFER`、`XZ UFS ROTATE` 和 `XZ NEXT PLAY` 区分等数据与文件容量造成的换段。

## 长回复首音等待实测

同一块板通过 4G 连接小智。下表取电脑串口日志的相邻时间戳，单位为秒。两次输入都是 96 帧，回复内容由云端生成。固定样音从开始处理文件起计时，现场录音从记录到录音结束起计时。

| 测试 | 处理录音至提交 | 提交至第一包回复 | 第一包至起播 | 合计至起播 | 回复时长 | 播放器启动次数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 16:09 现场旧版 | 5.40 | 1.45 | 16.03 | 22.87 | 13.44 | 1 |
| 16:27 新版固定数数问句 | 3.39 | 1.97 | 3.23 | 8.58 | 17.22 | 1 |
| 16:31 新版固定问句，要求数到三十 | 3.38 | 1.65 | 2.87 | 7.90 | 26.10 | 2 |
| 16:33 以 2.5 秒缓冲起播的版本 | 3.39 | 1.69 | 2.90 | 7.98 | 17.16 | 1 |
| 16:38 首段约 900 ms 的版本，固定数数问句 | 3.39 | 1.82 | 1.17 | 6.38 | 15.00 | 1 |
| 16:44 首段 1.08 秒，现场按键对话 | 3.53 | 1.02 | 1.20 | 5.75 | 3.42 | 1 |
| 16:45 首段 1.08 秒，固定长回复 | 3.38 | 3.32 | 1.18 | 7.88 | 26.52 | 2 |

16:45 这轮在接收后续 Opus 包时播完了 26.52 秒内容，模组确认上一文件播放已空闲至接受下一文件的间隔为 18 ms。该数字反映控制指令的衔接，喇叭实际的声学间隔需要回录才能测得。

17.22 秒回复起播时已缓存 2.88 秒音频，播放期间测到的最小写入前余量为 2.24 秒。26.10 秒回复的第一次播放用完所分配的临时文件空间后，设备切换到下一个文件。上一段结束确认到下一段播放命令被接受间隔 194 毫秒。模组可以通过完成通知或状态查询确认已经空闲，两种方式都记录在串口。两轮结束都回到 READY。表中的起播和换段时间来自模组，实际扬声器声压没有单独采集。实板日志（运行后生成于 `projects/voice-assistant/stm32/logs/voice-live.log`）

## 早期连续播放版实测

2026-11-27 的实板回归中，串口模拟首次按键，65 毫秒后看到 `LISTENING`，握手期间第二次触发成功结束录音。测试删除了这段本地录音，用固定算术样音核对后续云端回包。两次测试都收到了答案“七”和模组的播放完成回执。每条回复只启动一次播放器。

| 固定提问 | 处理录音到提交 | 处理录音到起播 | 解码音频时长 | 起播到完成回执 |
| --- | ---: | ---: | ---: | ---: |
| 36 帧，约 2.1 秒 | 2.06 秒 | 6.30 秒 | 2.34 秒 | 2.74 秒 |
| 96 帧，与现场六秒录音帧数相同 | 5.21 秒 | 10.26 秒 | 2.46 秒 | 2.86 秒 |

两轮复用了同一个 WebSocket 会话，表中不包含用户说话时间。在本模组上用四秒合成音验证过边播边追加；之前分四段启动播放器时曾测得约 1.1 秒的最长估算空档。尝试用 MIC1 同步回录时，模组拒绝了播放命令，因此现场听感仍需通过 J402 喇叭确认。实板日志（运行后生成于 `projects/voice-assistant/stm32/logs/voice-live.log`）

## 2026-11-27 早期版本对照

“三加四等于几”的固定录音约 2.1 秒。小智两轮都返回识别结果，回复文本均包含“七”，喇叭均返回播放完成。首轮从触发到完成平台 hello 约 0.61 秒，第二轮在收到同一条连接的 Pong 后直接开始。下表的时间从开始读取录音文件算起，首轮握手和现场说话时间另计。

| 板端事件 | 第一轮 | 第二轮 |
| --- | ---: | ---: |
| 发完 36 个 Opus 包并发送 listen.stop（音频负载 2,634 字节） | 3.791 秒 | 3.793 秒 |
| 收到第一包小智 Opus 音频 | 4.662 秒 | 4.696 秒 |
| EC200U 接受首段播放命令 | 5.725 秒 | 5.767 秒 |

同一段样音在之前的智谱实现中，模组接受播放命令的时间为 21.205 秒和 21.433 秒。两个版本的音频编码、板端处理以及云端生成的回复均可能影响这个结果。实板串口记录（运行后生成于 `projects/voice-assistant/stm32/logs/voice-live.log`）

## 构建、加载和测试

从仓库根目录执行。需要 Arm GCC、OpenOCD、pyserial，以及与智谱工程相同的 CMSIS、FreeRTOS 和 Mbed TLS 开发包。[本机依赖路径](../README.md)

```powershell
git clone --depth 1 --branch v1.3.1 https://github.com/xiph/opus.git projects/voice-assistant/stm32/build/opus-1.3.1
python projects/voice-assistant/stm32/build.py --platform xiaozhi
python projects/voice-assistant/stm32/run_ram.py --platform xiaozhi
python projects/voice-assistant/stm32/watch_board.py --console COM4
```

已有检出的 Opus 源码时可跳过 clone 或设置 `OPUS_DIR`。实测固定版本为 `e85ed7726db5d677c9c0677298ea0cb9c65bdd23`。芯片上运行的是 SRAM ELF。[Xiph Opus 源码和许可](https://github.com/xiph/opus/tree/v1.3.1)

关闭现有 COM4 监视器后，可以运行下方命令。它加载 SRAM 镜像，通过 COM4 触发板上固定测试样音“三加四等于几”，在两轮之间等待小智的 Pong，核对语音识别事件、回答里的“七”和模组播放完成回执。加 `--cold-mic` 可验证首次握手期间开始和结束本地收音，测试随即删除这段录音，仅上传固定样音。加 `--long-sample` 会在第二轮使用本板预置的 `UFS:xz_96frames.wav`，由两段相同算术样音和中间的静音构成，单声道 PCM 共 92,160 字节。通过后重新加载并等待第一次实体按键。`--monitor` 会保留实时串口窗口。[测试脚本](check_board.py) · 本机日志（运行后生成于 `projects/voice-assistant/stm32/logs/voice-live.log`）

```powershell
python projects/voice-assistant/stm32/xiaozhi/check_board.py --console COM4 --monitor
```

要复测长回复，在有 Microsoft Zira Desktop 和 FFmpeg 的 Windows 电脑上执行下列命令。第一条通过 EC200U 的 USB AT 口生成并校验专用测试文件。第二条通过 ST-LINK 的串口触发录音文件上传，核对小智返回至少 13 秒音频、在收到第一包后 2 秒内开始流式播放，并收到完整播放回执。用 `--count thirty` 可以让固定问题要求数到三十，实际回复长度由云端决定。

```powershell
python projects/voice-assistant/stm32/xiaozhi/stage_counting_prompt.py --at COM7 --count twenty
python projects/voice-assistant/stm32/xiaozhi/check_board.py --console COM4 --long-reply
```

`XZ LISTEN STOP`、`XZ FIRST OPUS`、`XZ PLAY START` 都从录音文件开始处理计时。最后一项表示 EC200U 已接受首段播放指令。现场说话时另有 `MIC RECORDED`。普通对话仅记录事件和耗时，固定样音测试会另外报告算术答案是否匹配。
