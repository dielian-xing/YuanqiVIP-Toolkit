@echo off
cd /d "%~dp0"
echo ============================================================
echo  元气桌面VIP工具包 - 新建 GitHub 公开仓库并推送
echo ============================================================
echo.
git --version >nul 2>&1
if errorlevel 1 (echo 错误: 未找到 git，请先安装 Git for Windows。 & pause & exit /b)
git branch -M main
gh --version >nul 2>&1
if errorlevel 1 goto NO_GH
gh auth status >nul 2>&1
if errorlevel 1 goto NO_GH_LOGIN
echo.
set /p REPONAME=请输入新仓库名(直接回车用默认 YuanqiVIP-Toolkit): 
if "%REPONAME%"=="" set "REPONAME=YuanqiVIP-Toolkit"
echo.
echo 正在创建公开仓库 %REPONAME% 并推送...
gh repo create "%REPONAME%" --public --source=. --remote=origin --push --confirm
if errorlevel 1 (
  echo 创建/推送失败: 可能是仓库名已存在或网络异常。
  echo 若仓库已存在，请改用 push_to_github.bat 输入该仓库地址推送。
) else (
  echo 完成! 仓库地址: https://github.com/你的用户名/%REPONAME%
)
pause
exit /b

:NO_GH
echo 未检测到 GitHub CLI (gh)。
echo 备用方案: 浏览器打开 https://github.com/new 新建【公开】空仓库
echo           (不要勾选 README / license，保持完全空仓库)，
echo           然后运行本目录的 push_to_github.bat，输入该仓库 HTTPS 地址。
pause
exit /b

:NO_GH_LOGIN
echo gh 已安装但未登录。请先运行: gh auth login
echo 登录后重新运行本脚本；或手动新建仓库后用 push_to_github.bat 推送。
pause
exit /b
