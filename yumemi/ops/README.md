# Windows 快捷启动与重连

先用同目录的 `deploy.ps1 Install` 和 `deploy.ps1 Init` 创建 MaiBot 环境与工作区。准备独立配置的 NapCat Node，目录内应有 `node.exe`、`index.js`、`profile/Documents` 和 `napcat/config/webui.json`。路径须为 ASCII。将 NapCat WebUI 和 OneBot V11 正向 WebSocket 绑定到回环地址，填写你自己的 WebUI 凭据，并让 OneBot 的端口及可选凭据与 SnowLuma 配置一致。脚本在本机读取这些值进行验证。

在仓库根目录运行以下命令。这里的 `$NapCatDirectory` 和 `$NapCatWebUIPort` 由本机操作者提供。

```powershell
.\yumemi\ops\connect.ps1 -NapCatDirectory $NapCatDirectory -NapCatWebUIPort $NapCatWebUIPort
```

默认工作区为 `workspace`，MaiBot WebUI 端口为 `18001`，OneBot 端口为 `3001`。实际配置不同时传入 `-Workspace`、`-BotPort` 和 `-OneBotPort`。

脚本复用已启动的指定 NapCat。需要扫码时，它打开 NapCat 生成的二维码。MaiBot 停止时，脚本通过现有部署入口启动它。已启动时，脚本等待适配器重新建立连接，并以 OneBot 在线状态及对应进程间的双向 TCP 连接为成功条件。加 `-VerifyOnly` 可只探测当前状态，且跳过启动和扫码。

如需桌面快捷方式，可以将上述 PowerShell 命令作为快捷方式的启动命令，将起始位置设为仓库根目录，并加上 `-KeepOpen`，便于查看连接结果。快捷方式的参数只需保存路径、工作区和端口。
