# UniKnect 桌面语音助手 · 独立 4G 版

电脑只用于首次写入程序和密钥。上电后，STM32 运行 MicroPython，EC200U 负责 LTE、板载 MIC1 录音和 J402 喇叭播放。对话使用智谱 GLM-Realtime 的语音输入和云端语音输出。

## 使用

1. LTE 天线接 J101，8 Ω 喇叭接 J402。给 STM32 底板和 EC200U 扩展板正常供电，沿用第一个项目已验证的供电、SIM 和跳线设置。独立演示时，底板 ST-LINK 的 Micro-USB 线可以接普通 5 V USB 电源。
2. 用 ST-LINK 数据线连电脑并关闭 QPYcom 的串口。在本目录运行以下命令。第二条只在首次配置智谱 Key 时需要。第三条校验并加载代码，立即运行助手，保留原有开机项目。如果专门给助手配置一块板，可用 `install` 代替 `run` 设置开机启动。模型账号需要 GLM-Realtime 调用权限。

   ```powershell
   python -m pip install mpremote
   python device_setup.py configure --port COM4 --window
   python device_setup.py run --port COM4
   ```

3. 屏幕显示 **Ready** 时短按屏板五向键，说一句话。再按一次结束，也可以等六秒自动结束。屏幕依次显示收音、4G 发送、接收语音和播放。尽量在半分钟内追问，同一个 WebSocket 会话可以保留上下文；连接过期后新一轮会重建会话。
4. 屏幕显示 **Mic test only** 表示还未配置 Key。此时短按五向键可以录音并本地回放，测试板载麦克风和喇叭。

按键结束录音后，STM32 先从 EC200U 复制 8 kHz 单声道 WAV，再转换成 16 kHz PCM 分片并通过 4G 提交给智谱。接收端分块提取云端返回的 24 kHz PCM，降采样为 8 kHz WAV，收全后写回 EC200U 播放。这样可在网络传输期间释放模组的文件接口。录音和回复的暂存文件在这一轮结束后清理。

首启若 RTC 回到 2015 年，会先用 4G 读取公共 HTTP Date 校时，随后在 TLS 握手中验证根证书和智谱域名。诊断时，401 通常先查 Key；403 先查账户的实时语音权限。屏幕报错后可以再按键重试。密钥存在本机设备的 `/flash/desk_config.json`，分享代码时只分享本目录中的源码。

原监测站入口备份在板端 `/flash/main_before_desk_voice.py`。在上述目录运行 `python device_setup.py restore --port COM4` 可恢复监测站开机启动。

## 实板验证记录

这块板子重启后已从 `/flash/main.py` 自动加载语音助手。EC200U 的麦克风测试录音为 33,280 字节的 8 kHz WAV，STM32 将其中的音频转换为 21 个 16 kHz 输入分片。用本地生成的 24 kHz 测试音模拟服务端回复，模组返回了 `PLAY_END`。这两项测试均在板端完成。

通过套件的 4G 连接访问智谱实时语音地址时，无效凭证得到 HTTP 401，有效凭证得到 `session.updated`。用固定测试语音「三加四等于几」验证时，智谱返回了 `input_audio_buffer.committed`、`response.created` 和 `response.content_part.added`。随后板端读取回复时出现 `OSError(-29056)`（TLS 记录完整性校验失败）。这一轮未收到完整音频，也没有云端回答的 `PLAY_END` 回执；助手随后回到了 `Ready`。本地播放测试和云端问答测试应分别记录。

在这块板上用固定文字提问也能复现上述 TLS 错误。现版改用 EC200U 的[缓冲 TCP 传输](desk_socket.py)，以 `AT+QIRD` 按长度取二进制数据。[STM32 串口适配](desk_uart.py) 使用当前固件已初始化的 USART6 和 1024 字节循环 DMA 接收区。录音、文件操作及网络收发依次使用同一串口。TLS 由 STM32 校验证书和域名。

实板以一段约 2.1 秒的固定语音提问“三加四等于几”。STM32 通过 4G 送出语音，接到智谱的音频事件，得到 72,438 字节 8 kHz 单声道 16 位 PCM，约 4.53 秒。回复经 J402 播放，EC200U 返回 `PLAY_END`。电脑通过 COM4 部署测试样本、查看日志。单独用 MIC1 录到一个 17,920 字节的 WAV，核对了文件头和 8,938 个采样。运行 `device_setup.py run --port COM4` 后已读到 `Voice: Ready`。当前交互按轮录音和播报，开机默认项目仍为振动检测。

如需试验边播边听，INMP441 接 Nucleo 底板 CN7 的 I²S2。SD 接 D17/PB15（第 3 脚），SCK 接 D18/PB13（第 5 脚），WS 接 D19/PB12（第 7 脚）。VDD 接 3V3，GND 和 L/R 都接 GND，使用左声道；喇叭仍接 EC200U 的 J402。当前板上的 MicroPython 没有暴露 `machine.I2S`，现有按键助手录音使用板载 MIC1。[ST 底板手册表 16](https://www.st.com/resource/en/user_manual/um1974-stm32-nucleo144-boards-mb1137-stmicroelectronics.pdf#page=50) · [INMP441 数据手册](https://product.tdk.com/system/files/dam/doc/product/sw_piezo/mic/mems-mic/data_sheet/inmp441.pdf)

[智谱 GLM-Realtime 协议及事件说明](https://docs.bigmodel.cn/cn/guide/models/sound-and-video/glm-realtime)
