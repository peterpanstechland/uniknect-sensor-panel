# UniKnect 桌面语音助手

| 内容 | 运行位置 | 进度与入口 |
| --- | --- | --- |
| **小智官方平台桌面助手** | **STM32F413 原生 C + FreeRTOS**，EC200U 提供 4G 和板载录放音 | 开机取平台配置，首次按键建会话。STM32 编解码 Opus，COM4 可看首包和起播耗时。[小智版本实板操作](stm32/xiaozhi/README.md) |
| 智谱 GLM-Realtime 桌面助手 | STM32F413 原生 C + FreeRTOS，EC200U 提供 4G 和板载录放音 | 首次按键建立智谱 WSS 会话，后续按键沿用连接。[智谱版本和共用硬件说明](stm32/README.md) |
| 按键式 4G 语音助手 | STM32 MicroPython 通过 EC200U 录放音、联网 | [运行与实测记录](micropython/README.md)。已用固定语音提问，实板完整接收智谱回复并取得喇叭播放完成回执。 |
| 扬声器单独测试 | 电脑生成音频，STM32 控制模组播放 | [操作说明与样音](speaker-test/README.md)。用于先确认 J402 喇叭能够出声。 |
| PCM 双工测试 | EC200U 原生 QuecPython | [测试脚本](quecpython/quecpython_duplex_probe.py)。需要匹配的模组固件，当前套件尚未实测这条路径。 |

板载麦克风、扬声器接口和 STM32 到模组的串口接法见[共用硬件资料](../../shared/hardware/README.md)。
