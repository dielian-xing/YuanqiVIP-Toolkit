#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
元气桌面(联想版 / kdesk) VIP 一键破解工具
- 自动定位安装目录与 kvipsdk3rd.dll
- 备份原 DLL, 将 4 个 VIP 判定函数改为恒返回 true
- 修改注册表 vip_status / purchased
- 自动处理进程占用并重启
仅针对 kdesk 3.0.5 (kvipsdk3rd.dll ImageBase=0x10000000)；其它版本会自动跳过并提示。
"""
import os, sys, ctypes, struct, shutil, subprocess, time, winreg, traceback
import vipcore  # 动态定位核心：软件更新换了函数地址也能自动适配

DLL_NAME = "kvipsdk3rd.dll"
PROC_NAMES = ["kwallpaper", "kwallpaperui", "kdesk64", "kdeskassist",
              "kwallpaperex", "kwallpaperplayer", "kvipgui", "kvipgui3rd"]

REG_VIP = [
    (r"Software\Kingsoft\KVip\lenovo", "vip_status", 1),
    (r"Software\KDesk", "key_kdesk_purchased", 1),
]

logs = []

def log(msg):
    logs.append(str(msg))
    print(msg)

# ---------- PE 解析 (纯标准库) ----------
def parse_pe(data):
    if data[:2] != b"MZ":
        raise Exception("不是有效的 PE 文件")
    e_lfanew = struct.unpack("<I", data[0x3C:0x40])[0]
    if data[e_lfanew:e_lfanew + 2] != b"PE":
        raise Exception("PE 签名缺失")
    # IMAGE_FILE_HEADER 位于 e_lfanew+4；NumberOfSections 在 +2，SizeOfOptionalHeader 在 +16
    num_sec = struct.unpack("<H", data[e_lfanew + 4 + 2:e_lfanew + 4 + 4])[0]
    size_opt = struct.unpack("<H", data[e_lfanew + 4 + 16:e_lfanew + 4 + 18])[0]
    opt = e_lfanew + 24  # IMAGE_OPTIONAL_HEADER 起始
    magic = struct.unpack("<H", data[opt:opt + 2])[0]
    image_base = struct.unpack("<I", data[opt + 28:opt + 32])[0]
    sec_start = opt + size_opt
    sections = []
    for i in range(num_sec):
        sh = sec_start + i * 40
        name = data[sh:sh + 8].split(b"\x00")[0].decode("latin1", "ignore")
        vaddr = struct.unpack("<I", data[sh + 12:sh + 16])[0]
        vsize = struct.unpack("<I", data[sh + 8:sh + 12])[0]
        raw = struct.unpack("<I", data[sh + 20:sh + 24])[0]
        rawsize = struct.unpack("<I", data[sh + 16:sh + 20])[0]
        sections.append((name, vaddr, vsize, raw, rawsize))
    return image_base, sections

def va_to_off(va, image_base, sections):
    rva = va - image_base
    for name, vaddr, vsize, raw, rawsize in sections:
        if vaddr <= rva < vaddr + vsize:
            return raw + (rva - vaddr)
    return None

# ---------- 定位安装目录 ----------
def find_install_dirs():
    dirs = []
    # 1) 注册表卸载项
    for root, flag in [(winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY | winreg.KEY_READ),
                       (winreg.HKEY_CURRENT_USER, 0)]:
        for upath in (r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                      r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
            try:
                k = winreg.OpenKey(root, upath, 0, flag)
            except OSError:
                continue
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    sk = winreg.OpenKey(k, winreg.EnumKey(k, i))
                    name = winreg.QueryValueEx(sk, "DisplayName")[0]
                    if name and ("元气" in name or "kdesk" in name.lower()):
                        try:
                            loc = winreg.QueryValueEx(sk, "InstallLocation")[0]
                            if loc and os.path.isdir(loc):
                                dirs.append(loc)
                        except OSError:
                            pass
                except OSError:
                    pass
    # 2) 进程路径
    try:
        ps = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process kwallpaper,kwallpaperui,kdesk64 -ErrorAction SilentlyContinue | %{ $_.Path }"],
            text=True, stderr=subprocess.DEVNULL)
        for line in ps.splitlines():
            line = line.strip()
            if line and os.path.isfile(line):
                dirs.append(os.path.dirname(line))
    except Exception:
        pass
    # 3) 常见路径扫描
    for d in [f"{c}:\\" for c in "CDEFGH"]:
        for cand in [os.path.join(d, "yuanqizhuomianbizhilianxiangban", "kdesk"),
                     os.path.join(d, "Program Files (x86)", "kdesk"),
                     os.path.join(d, "Program Files", "kdesk"),
                     os.path.join(d, "kdesk")]:
            if os.path.isdir(cand):
                dirs.append(cand)
    seen, res = set(), []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            res.append(d)
    return res

def find_dll(dirs):
    for d in dirs:
        p = os.path.join(d, DLL_NAME)
        if os.path.isfile(p):
            return p, d
    return None, None

# ---------- 补丁（动态定位，调用 vipcore） ----------
def _locate_for(path):
    """用未破解的参考文件(.orig)定位函数地址，避免已破解 DLL 上定位漂移。
    没有 .orig 时才用目标文件本身（首次破解场景）。"""
    ref = path + ".orig"
    ref_data = open(ref, "rb").read() if os.path.isfile(ref) else open(path, "rb").read()
    return vipcore.locate_functions(ref_data)

def patch_dll(path):
    data = open(path, "rb").read()
    locations, image_base, _ = _locate_for(path)
    log("DLL ImageBase=0x%X，动态定位到 4 个 VIP 函数:" % image_base)
    for name, loc in locations.items():
        log("  %s @ 0x%08X (ret %d)%s" %
            (name, loc["va"], loc["retn"], " [兜底地址]" if loc.get("fallback") else ""))
    already, _ = vipcore.is_patched(data, locations)
    if already:
        return "already", []
    newdata, applied = vipcore.patch(data, locations)
    if applied:
        open(path, "wb").write(newdata)
        return "patched", applied
    return "nothing", []

# ---------- 注册表 ----------
def set_reg():
    for sub, name, val in REG_VIP:
        try:
            k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub)
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, val)
            log("注册表已设置: %s\\%s = %d" % (sub, name, val))
        except OSError as e:
            log("注册表写入失败 %s\\%s: %s" % (sub, name, e))

# ---------- 进程 ----------
def kill_procs():
    for n in PROC_NAMES:
        subprocess.run(["taskkill", "/F", "/IM", n + ".exe"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def start_procs(instdir):
    for exe in ["kwallpaper.exe", "kdesk64.exe"]:
        p = os.path.join(instdir, exe)
        if os.path.isfile(p):
            try:
                # Win32 ShellExecuteW(open) 等同用户双击，落在用户交互会话
                ctypes.windll.shell32.ShellExecuteW(0, "open", p, None, instdir, 1)
                log("已启动: " + exe)
            except Exception as e:
                log("启动失败 %s: %s" % (exe, e))

def msgbox(text, title="元气桌面 VIP 破解"):
    try:
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)
    except Exception:
        pass

# ---------- 主流程 ----------
def main():
    global logs
    log("=== 元气桌面 VIP 一键破解 ===")
    log("时间: " + time.strftime("%Y-%m-%d %H:%M:%S"))
    dirs = find_install_dirs()
    if not dirs:
        msgbox("未找到元气桌面安装目录。\n请确认元气桌面已安装后再运行本工具。")
        return
    log("候选安装目录:")
    for d in dirs:
        log("  " + d)
    dll, instdir = find_dll(dirs)
    if not dll:
        msgbox("在以下目录中均未发现 %s：\n%s" % (DLL_NAME, "\n".join(dirs)))
        return
    log("目标 DLL: " + dll)

    kill_procs()
    log("已结束相关进程，准备写入补丁…")
    time.sleep(3)

    backup = dll + ".orig"
    if not os.path.exists(backup):
        shutil.copy2(dll, backup)
        log("原 DLL 已备份: " + backup)
    else:
        log("备份已存在，跳过: " + backup)

    try:
        status, info = patch_dll(dll)
    except Exception as e:
        log("补丁失败: " + str(e))
        msgbox("补丁写入失败：\n" + str(e))
        return

    if status == "already":
        log("DLL 此前已破解，无需重复操作。")
    elif status == "patched":
        log("DLL 补丁写入成功，共 %d 处。" % len(info))
    else:
        log("无需操作。")

    set_reg()
    start_procs(instdir)
    time.sleep(2)
    msgbox("破解完成！\n\n• DLL 状态: %s\n• 注册表 VIP 标记已开启\n• 元气桌面进程已重启\n\n如仍提示付费，请彻底退出元气桌面后重跑本工具。\n原文件备份: kvipsdk3rd.dll.orig" %
           ("已破解" if status in ("already", "patched") else "未改动"))
    log("完成。")

if __name__ == "__main__":
    try:
        main()
    except Exception:
        msgbox("运行出错:\n" + traceback.format_exc())
