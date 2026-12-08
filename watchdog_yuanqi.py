#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
元气桌面(联想版 / kdesk) VIP 看门狗 —— 自动复发防护 v2
- 静默自检：定位 kvipsdk3rd.dll，检查 4 个 VIP 判定函数是否仍是恒返回 true。
- 已破解 -> 直接退出（单次模式），或继续睡（循环模式），不做任何干扰。
- 未破解(被自动更新覆盖) -> 一键补刀：杀进程 -> 重备份 .orig -> 打补丁 -> 写注册表 -> 重启。
- 壁纸缓存守护：限免下载的动态壁纸缓存会被程序定期清理，开机恢复时找不到
  缓存 -> 黑屏。本守护自动快照缓存文件，发现缺失就回填并重启壁纸进程，
  免去每次开机手动重选壁纸。
- 全部日志写入安装目录 crack_watchdog.log，供事后核查。
- 支持 --loop 常驻守护：每隔 --interval 秒自检一次（默认 3600 秒=1 小时）。
仅针对 kdesk 3.0.5 (kvipsdk3rd.dll ImageBase=0x10000000)。
"""
import os, sys, struct, shutil, subprocess, time, winreg, traceback, argparse, json, ctypes
import vipcore  # 动态定位核心：软件更新换了函数地址也能自动适配

DLL_NAME = "kvipsdk3rd.dll"
TARGET_IMAGE_BASE = 0x10000000
PROC_NAMES = ["kwallpaper", "kwallpaperui", "kdesk64", "kdeskassist",
              "kwallpaperex", "kwallpaperplayer", "kvipgui", "kvipgui3rd"]
# 壁纸渲染相关进程（缓存回填后需重启的子集，不动主程序 UI）
WALLPAPER_PROCS = ["kwallpaper", "kwallpaperex", "kwallpaperplayer"]

REG_VIP = [
    (r"Software\Kingsoft\KVip\lenovo", "vip_status", 1),
    (r"Software\KDesk", "key_kdesk_purchased", 1),
]

# ---------- 壁纸缓存守护参数 ----------
WALLPAPER_SUBDIRS = ["dynamic", "img"]   # 视频壁纸缓存 + 静态壁纸缓存
BACKUP_KEEP_MAX = 20                     # 备份目录最多保留文件数（超出删最旧）
RESTORE_TOP_N = 5                        # 回填候选：备份中 mtime 最新的 N 个
TMP_EXTS = (".tmp", ".part", ".download")

# ---------- 开机壁纸修复参数 ----------
# 现象：kwallpaper 在开机瞬间(桌面/显卡上下文尚未就绪)抢跑启动，动态壁纸渲染
# 失败且不会自愈，表现为“每次开机黑屏，手动重启/重选才恢复”。
# 对策：检测到“新的一次开机”后，等系统就绪(BOOT_SETTLE_SEC 秒)再重启一次壁纸进程，
# 每个开机周期只做一次。
BOOT_SETTLE_SEC = 45                     # 开机后等待系统/桌面就绪的秒数
BOOT_STATE_FILE = "wallpaper_boot_state.json"

LOG_PATH = None
LOCK_PATH = None

def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    if LOG_PATH:
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

# ---------- PE 解析 (纯标准库) ----------
def parse_pe(data):
    if data[:2] != b"MZ":
        raise Exception("不是有效的 PE 文件")
    e_lfanew = struct.unpack("<I", data[0x3C:0x40])[0]
    if data[e_lfanew:e_lfanew + 2] != b"PE":
        raise Exception("PE 签名缺失")
    num_sec = struct.unpack("<H", data[e_lfanew + 4 + 2:e_lfanew + 4 + 4])[0]
    size_opt = struct.unpack("<H", data[e_lfanew + 4 + 16:e_lfanew + 4 + 18])[0]
    opt = e_lfanew + 24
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

# ---------- 检测/补丁（动态定位，调用 vipcore） ----------
# 关键：定位依赖函数体内的日志字符串引用，函数一旦被补丁引用即消失、定位会漂移。
# 因此始终用未破解的 .orig 备份作定位参考，再对目标 DLL 的相同偏移做校验/补丁。
def _locate_for(dll):
    ref = dll + ".orig"
    ref_data = open(ref, "rb").read() if os.path.isfile(ref) else open(dll, "rb").read()
    return vipcore.locate_functions(ref_data)

def is_patched(dll):
    data = open(dll, "rb").read()
    locations, image_base, _ = _locate_for(dll)
    ok, detail = vipcore.is_patched(data, locations)
    if ok:
        return True, "all_patched(dynamic)"
    failed = [n for n, v in detail.items() if not v]
    locs = " ".join("%s@0x%X" % (n, locations[n]["va"]) for n in failed)
    return False, "unpatched(dynamic): " + locs

def patch_dll(path):
    data = open(path, "rb").read()
    locations, image_base, _ = _locate_for(path)
    newdata, applied = vipcore.patch(data, locations)
    if applied:
        open(path, "wb").write(newdata)
    return applied

# ---------- 注册表 ----------
def set_reg():
    for sub, name, val in REG_VIP:
        try:
            k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub)
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, val)
        except OSError as e:
            log("注册表写入失败 %s\\%s: %s" % (sub, name, e))

def get_cache_root():
    """读注册表里的壁纸缓存根目录，如 E:\\元气壁纸缓存"""
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\KDesk\KWallpaper")
        root, _ = winreg.QueryValueEx(k, "key_kwallpaper_image_cache_directory")
        if root:
            root = root.rstrip("\\/")
            if os.path.isdir(root):
                return root
    except OSError:
        pass
    return None

# ---------- 进程 ----------
def kill_procs():
    for n in PROC_NAMES:
        subprocess.run(["taskkill", "/F", "/IM", n + ".exe"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def kill_wallpaper_procs():
    for n in WALLPAPER_PROCS:
        subprocess.run(["taskkill", "/F", "/IM", n + ".exe"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def _user_start(exe_path):
    """用 Win32 ShellExecuteW(open) 启动 GUI 程序——等同用户在桌面双击，
    进程落在用户交互会话、拥有正确窗口上下文，避免 Popen/os.startfile 自退。
    不经过 cmd.exe（部分环境对 cmd 调用有限制）。"""
    import ctypes
    workdir = os.path.dirname(exe_path)
    ctypes.windll.shell32.ShellExecuteW(0, "open", exe_path, None, workdir, 1)

def start_procs(instdir):
    for exe in ["kwallpaper.exe", "kdesk64.exe"]:
        p = os.path.join(instdir, exe)
        if os.path.isfile(p):
            try:
                _user_start(p)
                log("已启动: " + exe)
            except Exception as e:
                log("启动失败 %s: %s" % (exe, e))

def start_wallpaper_proc(instdir):
    p = os.path.join(instdir, "kwallpaper.exe")
    if os.path.isfile(p):
        try:
            _user_start(p)
            log("已重启壁纸进程: kwallpaper.exe")
        except Exception as e:
            log("启动壁纸进程失败: %s" % e)

# ---------- 壁纸缓存守护 ----------
def _scan_files(d):
    """递归收集目录下文件: {相对路径: (绝对路径, size, mtime)}"""
    out = {}
    if not os.path.isdir(d):
        return out
    for root, dirs, files in os.walk(d):
        for fn in files:
            if fn.lower().endswith(TMP_EXTS):
                continue
            p = os.path.join(root, fn)
            try:
                st = os.stat(p)
                out[os.path.relpath(p, d)] = (p, st.st_size, st.st_mtime)
            except OSError:
                pass
    return out

def guard_wallpaper_cache(instdir, log_skip_ok):
    """
    快照 + 回填壁纸缓存：
    1) 现目录有而备份没有/内容不同的文件 -> 更新备份（用户换了新壁纸也能跟上）
    2) 备份里有而现目录缺失的文件（且属最新 RESTORE_TOP_N）-> 杀壁纸进程 -> 回填 -> 重启
    首次运行只建立备份，不回填。
    """
    root = get_cache_root()
    if not root:
        if not log_skip_ok:
            log("壁纸缓存目录未配置或不存在，跳过缓存守护。")
        return
    backup_root = os.path.join(instdir, "wallpaper_cache_backup")
    first_run = not os.path.isdir(backup_root)
    any_action = False

    for sub in WALLPAPER_SUBDIRS:
        cur_dir = os.path.join(root, sub)
        bak_dir = os.path.join(backup_root, sub)
        if not os.path.isdir(cur_dir):
            continue
        cur = _scan_files(cur_dir)
        bak = _scan_files(bak_dir)

        # -- 1) 更新备份 --
        os.makedirs(bak_dir, exist_ok=True)
        updated = 0
        for rel, (p, size, mtime) in cur.items():
            bp = os.path.join(bak_dir, rel)
            if rel not in bak or bak[rel][1] != size:
                try:
                    os.makedirs(os.path.dirname(bp) or bak_dir, exist_ok=True)
                    shutil.copy2(p, bp)
                    updated += 1
                except OSError:
                    pass
        # 裁剪备份：超过上限删最旧
        if len(bak) + updated > BACKUP_KEEP_MAX:
            all_bak = _scan_files(bak_dir)
            by_mtime = sorted(all_bak.items(), key=lambda kv: kv[1][2])
            for rel, (p, _, _) in by_mtime[:max(0, len(all_bak) - BACKUP_KEEP_MAX)]:
                try:
                    os.remove(p)
                except OSError:
                    pass

        # -- 2) 回填缺失 --
        if first_run:
            continue  # 首次只建快照
        bak_now = _scan_files(bak_dir)
        # 回填候选：备份中 mtime 最新的 N 个（对应最近使用的壁纸）
        candidates = sorted(bak_now.items(), key=lambda kv: kv[1][2], reverse=True)[:RESTORE_TOP_N]
        missing = []
        for rel, (bp, _, _) in candidates:
            cp = os.path.join(cur_dir, rel)
            if not os.path.exists(cp):
                missing.append((rel, bp, cp))
        if missing:
            log("缓存守护：检测到壁纸缓存缺失 %d 个文件，自动回填…" % len(missing))
            kill_wallpaper_procs()
            time.sleep(5)
            done = 0
            for rel, bp, cp in missing:
                try:
                    os.makedirs(os.path.dirname(cp) or cur_dir, exist_ok=True)
                    shutil.copy2(bp, cp)
                    done += 1
                except OSError as e:
                    log("回填失败 %s: %s" % (rel, e))
            if done:
                start_wallpaper_proc(instdir)
                log("缓存守护：已回填 %d 个文件并重启壁纸进程。" % done)
                any_action = True

    if first_run and not any_action and not log_skip_ok:
        log("缓存守护：首次快照完成(备份目录 %s)。" % backup_root)
    elif first_run and not log_skip_ok:
        log("缓存守护：首次快照完成。")

# ---------- 开机壁纸修复 ----------
def get_uptime_sec():
    """系统已开机时长(秒)，睡眠/休眠不重置（GetTickCount64 自上次启动累计）。"""
    try:
        return ctypes.windll.kernel32.GetTickCount64() / 1000.0
    except Exception:
        return 0.0

def boot_reapply_wallpaper(instdir, log_skip_ok):
    """
    每个开机周期只做一次：等系统就绪后重启壁纸进程，解决“开机抢跑黑屏”。
    通过记录上次处理过的 boot_time(=now-uptime) 实现每开机一次。
    """
    try:
        uptime = get_uptime_sec()
        boot_time = time.time() - uptime
        state_path = os.path.join(instdir, BOOT_STATE_FILE)
        state = {}
        if os.path.isfile(state_path):
            try:
                state = json.load(open(state_path, "r", encoding="utf-8"))
            except Exception:
                state = {}
        handled = state.get("handled_boot")
        if handled is not None and abs(handled - boot_time) < 60:
            return  # 本次开机已经处理过
        # 新开机：等系统就绪再重启（若尚早则原地等待，最长不超过 BOOT_SETTLE_SEC）
        if uptime < BOOT_SETTLE_SEC:
            wait = BOOT_SETTLE_SEC - uptime
            if wait > 0 and wait < 600:
                if not log_skip_ok:
                    log("开机壁纸修复：距离系统就绪还需等待 %.0f 秒…" % wait)
                time.sleep(wait)
        if not log_skip_ok:
            log("开机壁纸修复：重启壁纸进程（修复开机抢跑黑屏）…")
        kill_wallpaper_procs()
        time.sleep(5)
        start_wallpaper_proc(instdir)
        try:
            state["handled_boot"] = boot_time
            with open(state_path, "w", encoding="utf-8") as f:
                json.dump(state, f)
        except Exception:
            pass
        if not log_skip_ok:
            log("开机壁纸修复：完成。")
    except Exception as e:
        log("开机壁纸修复异常: " + str(e))

# ---------- 单次自检 ----------
def run_once(log_skip_ok=False):
    global LOG_PATH
    dirs = find_install_dirs()
    if not dirs:
        log("未找到安装目录，跳过。")
        return
    dll, instdir = find_dll(dirs)
    if not dll:
        log("未找到 %s，跳过。" % DLL_NAME)
        return
    LOG_PATH = os.path.join(instdir, "crack_watchdog.log")
    if not log_skip_ok:
        log("目标 DLL: " + dll)

    patched, reason = is_patched(dll)
    set_reg()  # 注册表为轻量幂等操作，每次都确保开启
    if patched:
        if not log_skip_ok:
            log("检测通过：4 处补丁完整，无需操作。")
        guard_wallpaper_cache(instdir, log_skip_ok)
        # 开机壁纸修复：每开机一次，系统就绪后重启壁纸进程（解决抢跑黑屏）
        boot_reapply_wallpaper(instdir, log_skip_ok)
        return

    log("检测到补丁失效(%s)，开始自动修复…" % reason)
    kill_procs()
    time.sleep(3)

    backup = dll + ".orig"
    need_backup = True
    if os.path.exists(backup):
        try:
            if open(backup, "rb").read() == open(dll, "rb").read():
                need_backup = False
        except Exception:
            pass
    if need_backup:
        shutil.copy2(dll, backup)
        log("原 DLL 已备份: " + backup)

    try:
        applied = patch_dll(dll)
    except Exception as e:
        log("补丁失败: " + str(e))
        return
    log("补丁写入成功，共 %d 处。" % len(applied))
    # 补刀后也确保壁纸缓存可用，再启动进程
    guard_wallpaper_cache(instdir, log_skip_ok=True)
    start_procs(instdir)
    log("自动修复完成。")

# ---------- 单实例锁 (循环模式) ----------
def acquire_lock(lock_path):
    global LOCK_PATH
    LOCK_PATH = lock_path
    if os.path.exists(lock_path):
        try:
            with open(lock_path, "r") as f:
                old_pid = int(f.read().strip())
            # 检查进程是否还活着
            out = subprocess.run(["tasklist", "/FI", "PID eq %d" % old_pid],
                                 capture_output=True, text=True)
            if str(old_pid) in out.stdout:
                log("已有守护进程(PID=%d)在运行，退出避免重复。" % old_pid)
                return False
        except Exception:
            pass
    with open(lock_path, "w") as f:
        f.write(str(os.getpid()))
    return True

def release_lock():
    if LOCK_PATH and os.path.exists(LOCK_PATH):
        try:
            os.remove(LOCK_PATH)
        except Exception:
            pass

# ---------- 主流程 ----------
def main():
    parser = argparse.ArgumentParser(description="元气桌面 VIP 看门狗")
    parser.add_argument("--loop", action="store_true", help="常驻守护：循环自检")
    parser.add_argument("--interval", type=int, default=3600, help="循环间隔秒数(默认3600=1小时)")
    args = parser.parse_args()

    if args.loop:
        lock = os.path.join(os.path.dirname(os.path.abspath(__file__)), "watchdog.lock")
        # 安装目录锁更稳妥，但脚本可能在别处；用脚本同目录
        if not acquire_lock(lock):
            sys.exit(0)
        log("=== 看门狗 v2 进入常驻守护模式 (间隔 %d 秒) ===" % args.interval)
        try:
            while True:
                try:
                    run_once(log_skip_ok=True)
                except Exception as e:
                    log("本轮自检异常: " + str(e))
                time.sleep(args.interval)
        except KeyboardInterrupt:
            pass
        finally:
            release_lock()
    else:
        log("=== 元气桌面 VIP 看门狗 v2 单次自检 ===")
        run_once(log_skip_ok=False)

if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("运行出错:\n" + traceback.format_exc())
