@echo off
cd /d "%~dp0"
echo ============================================================
echo  元气桌面VIP破解工具包 - 推送到 GitHub
echo ============================================================
echo.
echo 说明: 本脚本在 publish 目录内运行，会初始化/使用本地 git 仓库并推送。
echo 首次推送需要 GitHub 凭据(HTTPS 用户名+Personal Access Token)。
echo.
set /p REPO=请输入 GitHub 仓库地址(HTTPS，如 https://github.com/用户名/仓库名.git):
if "%REPO%"=="" (echo 未输入地址，退出。 & pause & exit /b)
echo.
git rev-parse --is-inside-work-tree >nul 2>&1
if errorlevel 1 git init
git add -A
git commit -m "v4: dynamic locate + watchdog" 2>nul
git remote remove origin 2>nul
git remote add origin "%REPO%"
git branch -M main
echo 正在推送到 %REPO% ...
git push -u origin main
echo.
if errorlevel 1 (echo 推送失败: 请检查网络/仓库地址/凭据。) else (echo 推送成功!)
pause
