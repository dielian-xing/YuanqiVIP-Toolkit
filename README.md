# 元气桌面 VIP 解锁工具包

针对元气桌面（KDesk / kwallpaper）付费壁纸 VIP 限制的解锁工具，附带自动守护进程。v4 起采用**动态定位**，软件更新后函数地址变化也能自动适配。

## 功能

- **一键破解**：解除付费壁纸的 VIP 校验（注册表 + KVip SDK 判定函数补丁）
- **动态定位**：现场解析 `kvipsdk3rd.dll`，通过日志字符串引用回溯自动定位 4 个 VIP 判定函数，不依赖硬编码地址
- **看门狗守护**：
  - 补丁被自动更新覆盖时自动重新定位并补刀
  - 壁纸缓存被清理时自动回填
  - 开机后自动重启壁纸进程，避免动态壁纸黑屏
- **一键还原**：恢复 DLL 官方原版并清除注册表标记

## 文件清单

| 文件 | 说明 |
|---|---|
| `YuanqiVIP_Crack.exe` | 破解工具，双击运行即自动定位并破解 |
| `vipcore.py` | 动态定位核心模块（v4 新增） |
| `crack_yuanqi.py` | 破解工具源码 |
| `watchdog_yuanqi.py` | 自动看门狗 v4 |
| `YuanqiVIP_Watchdog_Startup.cmd` | 登录自启脚本（放入启动文件夹） |
| `install_watchdog_task.bat` | 可选：管理员计划任务安装脚本 |
| `restore_yuanqi.ps1` | DLL 还原脚本 |
| `运行还原.bat` | 一键还原入口 |
| `backup/restore_vip.ps1` | 注册表标记还原 |
| `YuanqiVIP_使用与还原说明.md` | 完整使用与还原说明 |
| `create_and_push_github.bat` | 一键新建 GitHub 公开仓库并推送（需本机装 gh CLI 并登录） |
| `push_to_github.bat` | 推送到已有仓库（输入仓库 HTTPS 地址） |

## 使用

1. 双击 `YuanqiVIP_Crack.exe`，等待自动完成破解。
2. 如需自动守护，把 `YuanqiVIP_Watchdog_Startup.cmd` 复制到：
   `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`
3. 还原时双击 `运行还原.bat`。

详细原理、参数与故障排查见 `YuanqiVIP_使用与还原说明.md`。

## 发布到 GitHub

本目录本身就是一个独立的 git 仓库（已完成首次提交）。在你**本机**（GitHub 网络正常、已安装并登录 GitHub CLI）双击 `create_and_push_github.bat`，输入仓库名（默认 `YuanqiVIP-Toolkit`），脚本会自动创建公开仓库并把本目录推送上去。

若本机没装 gh CLI：先在 github.com 网页手动新建一个空公开仓库，再运行 `push_to_github.bat` 输入该仓库 HTTPS 地址即可。
