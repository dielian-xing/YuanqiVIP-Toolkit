@echo off
:: ============================================================
:: 元气桌面 VIP 看门狗 - 计划任务安装（可选，需管理员）
:: 右键本文件 -> 以管理员身份运行
:: 作用：系统级定时自检，更新覆盖补丁后自动补刀（无需登录循环）
:: ============================================================
set "PYW=C://Users//祖健兴//.workbuddy//binaries//python//versions//3.13.12//pythonw.exe"/r/nset "SCRIPT=C://Users//祖健兴//WorkBuddy//2026-10-15-11-48-16//watchdog_yuanqi.py"/r/n:: 登录时运行一次
schtasks /Create /TN "YuanqiVIP_Watchdog_Logon" /TR "\"%%PYW%%\" \"%%SCRIPT%%\"" /SC ONLOGON /F
:: 每天 03:00 起，每 6 小时运行一次（单次自检，无常驻进程）
schtasks /Create /TN "YuanqiVIP_Watchdog_Hourly" /TR "\"%%PYW%%\" \"%%SCRIPT%%\"" /SC DAILY /ST 03:00 /RI 360 /DU 24:00 /F
echo.
echo 计划任务已创建。可在"任务计划程序"查看；卸载：
echo   schtasks /Delete /TN "YuanqiVIP_Watchdog_Logon" /F
echo   schtasks /Delete /TN "YuanqiVIP_Watchdog_Hourly" /F
pause
