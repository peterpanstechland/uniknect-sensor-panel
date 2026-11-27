# UniKnect 喇叭播放测试

板子用 4G 直接接收模型语音回复的版本见[独立桌面语音助手](../micropython/README.md)。

电脑用 Edge TTS 合成普通话 MP3。STM32 通过套件固件的 `quectel.File` 将音频写到 EC200U 的 UFS，再用 `quectel.Audio.play_local` 让模组从 J402 输出。合成好的文件可以离线重播。

## 第一次播放

把套件的 8 Ω 喇叭接到 EC200U 扩展板的 J402（SPK），给扩展板供电。电脑通过底板 ST-LINK 的 Micro-USB 口连接 STM32。在 QPYcom 里关闭当前串口，供传输工具使用。

在此目录的 Windows 终端运行以下命令。本机的 ST-LINK 是 COM4。换电脑时用实际端口号。

```powershell
python -m pip install mpremote
python send_and_play.py COM4
```

随附的 `edge-hello.mp3` 时长约 7.4 秒。程序校验模组里文件的 SHA-256，然后播放一次。终端打印 `PLAY_END` 表示模组报告播放完成；现场可以用句末的「一、二、三」确认整段都听清了。

## 重播或换一句话

同一个文件只需上传一次。重播这段样音可直接在本目录执行：

```powershell
python -m mpremote connect COM4 resume run play_edge.py
```

要换台词，在电脑联网时生成一个新的 MP3，再送到板上：

```powershell
python -m pip install edge-tts
python -m edge_tts --voice zh-CN-XiaoxiaoNeural --text "你好，欢迎来到我的工作台。" --write-media welcome.mp3
python send_and_play.py COM4 welcome.mp3
```

脚本面向短提示音。串口工具执行时会中断 STM32 前台程序。完成后可在 QPYcom 的交互页运行 `exec(open('/flash/main.py').read())`，运行板上当前配置的开机项目。
