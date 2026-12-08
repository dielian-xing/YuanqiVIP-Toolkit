
# 元气桌面 VIP 破解 - 一键还原脚本
$ErrorActionPreference = 'Stop'
$DLL = "kvipsdk3rd.dll"
$PROCS = @("kwallpaper","kwallpaperui","kdesk64","kdeskassist","kwallpaperex","kwallpaperplayer","kvipgui","kvipgui3rd")

function Find-Dirs {
    $dirs = @()
    foreach ($root in @("HKLM:/Software/Microsoft/Windows/CurrentVersion/Uninstall",
                        "HKLM:/Software/WOW6432Node/Microsoft/Windows/CurrentVersion/Uninstall",
                        "HKCU:/Software/Microsoft/Windows/CurrentVersion/Uninstall")) {
        if (Test-Path $root) {
            Get-ChildItem $root -ErrorAction SilentlyContinue | ForEach-Object {
                try {
                    $n = (Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue).DisplayName
                    if ($n -and ($n -match "元气|kdesk")) {
                        $loc = (Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue).InstallLocation
                        if ($loc -and (Test-Path $loc)) { $dirs += $loc }
                    }
                } catch {}
            }
        }
    }
    Get-Process kwallpaper,kwallpaperui,kdesk64 -ErrorAction SilentlyContinue | Where-Object { $_.Path } | ForEach-Object {
        $d = Split-Path $_.Path
        if (Test-Path $d) { $dirs += $d }
    }
    foreach ($d in @("C","D","E","F","G")) {
        foreach ($c in @("\yuanqizhuomianbizhilianxiangban\kdesk","\Program Files (x86)\kdesk","\Program Files\kdesk","\kdesk")) {
            $p = "$d`:$c"
            if (Test-Path $p) { $dirs += $p }
        }
    }
    $seen = @{}; $res = @()
    foreach ($d in $dirs) { if (-not $seen.Contains($d)) { $seen[$d] = 1; $res += $d } }
    return $res
}

$dirs = Find-Dirs
$dll = $null; $instdir = $null
foreach ($d in $dirs) {
    $p = Join-Path $d $DLL
    if (Test-Path $p) { $dll = $p; $instdir = $d; break }
}
if (-not $dll) { Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show("未找到 $DLL，无法还原 DLL（注册表仍会尝试还原）。") }

$orig = $dll + ".orig"
foreach ($n in $PROCS) { Get-Process -Name $n -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 3

if ($dll -and (Test-Path $orig)) {
    Copy-Item $orig $dll -Force
    Write-Host "已用备份还原 DLL: $dll"
} elseif ($dll -and -not (Test-Path $orig)) {
    Write-Host "未找到 $orig，跳过 DLL 还原（仅还原注册表）"
}

try {
    Set-ItemProperty -Path "HKCU:/Software/Kingsoft/KVip/lenovo" -Name "vip_status" -Value 0 -Type DWord -ErrorAction SilentlyContinue
    Set-ItemProperty -Path "HKCU:/Software/KDesk" -Name "key_kdesk_purchased" -Value 0 -Type DWord -ErrorAction SilentlyContinue
    Write-Host "注册表 VIP 标记已清零"
} catch { Write-Host "注册表还原失败: $_" }

foreach ($exe in @("kwallpaper.exe","kdesk64.exe")) {
    $p = Join-Path $instdir $exe
    if ($instdir -and (Test-Path $p)) { Start-Process $p }
}
Start-Sleep -Seconds 2
Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.MessageBox]::Show("还原完成！`n`nDLL 已恢复为官方原版（若有备份）`n注册表 VIP 标记已清零`n元气桌面进程已重启`n`n现在应为未破解的官方状态。", "元气桌面 VIP 还原")
