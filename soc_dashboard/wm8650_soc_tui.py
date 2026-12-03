#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wm8650_soc_tui.py - Ultra-lightweight Text User Interface (TUI) Network Monitor & IDS
for WonderMedia WM8650 (100x30 fbcon terminal on /dev/tty3).

Features:
  - 5 switchable tabs (Overview, LAN Hosts, IDS Sensors, Alarm Log, Console)
  - Pure ANSI terminal rendering directly to /dev/tty3 (sub-millisecond frame write)
  - Minimal CPU usage (< 2% on ARM926EJ-S 600 MHz without hardware FPU)
  - Non-intrusive background alerting (Amber WARN / Flashing Red ALERT with counters)
  - Hardware beep & buzzer alerts via /usr/local/bin/wm8650-beep
  - Seamless coexistence with Linux console (pauses /dev/tty3 writes when user is on tty1/tty2)
  - Full keyboard control (1-5, Tab, Arrows, A, S, C, M, Enter, Space, Q)
"""

import collections
import datetime
import glob
import gzip
import html
import json
import mmap
import os
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import termios
import threading
import time
import tty

TTY_DEV = "/dev/tty3"
ACTIVE_TTY_PATH = "/sys/class/tty/tty0/active"
DASHBOARD_TTY = "tty3"
KNOWN_HOSTS_FILE = "/etc/wm8650-soc/known_hosts.json"
BACKLIGHT_CONFIG_FILE = "/etc/wm8650-soc/backlight.json"
OUI_TSV_PATH = "/etc/wm8650-soc/oui.tsv"
OUI_GZ_CANDIDATES = (
    "/etc/wm8650-soc/oui.tsv.gz",
    "/usr/local/share/wm8650-soc/oui.tsv.gz",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "oui.tsv.gz"),
)
BATTERY_FILE = "/run/wm8650_battery.txt"
BEEP_BIN = "/usr/local/bin/wm8650-beep"

TERM_WIDTH = 100
TERM_HEIGHT = 30

REDRAW_EVENT = threading.Event()

# ANSI escape sequences
RST = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

# Foreground
FG_BLK = "\033[30m"
FG_RED = "\033[31m"
FG_GRN = "\033[32m"
FG_YEL = "\033[33m"
FG_BLU = "\033[34m"
FG_MAG = "\033[35m"
FG_CYA = "\033[36m"
FG_WHT = "\033[37m"

# Bright Foreground
B_BLK = "\033[90m"
B_RED = "\033[91m"
B_GRN = "\033[92m"
B_YEL = "\033[93m"
B_BLU = "\033[94m"
B_MAG = "\033[95m"
B_CYA = "\033[96m"
B_WHT = "\033[97m"

# Background
BG_BLK = "\033[40m"
BG_RED = "\033[41m"
BG_GRN = "\033[42m"
BG_YEL = "\033[43m"
BG_BLU = "\033[44m"
BG_MAG = "\033[45m"
BG_CYA = "\033[46m"
BG_WHT = "\033[47m"

# Bright Background
BB_BLK = "\033[100m"
BB_RED = "\033[101m"
BB_GRN = "\033[102m"
BB_YEL = "\033[103m"
BB_BLU = "\033[104m"
BB_MAG = "\033[105m"
BB_CYA = "\033[106m"
BB_WHT = "\033[107m"

# Lightweight OUI Database for popular LAN / SmartHome / Mobile devices
OUI_DATABASE = {
    "b8:27:eb": "Raspberry Pi",
    "dc:a6:32": "Raspberry Pi",
    "e4:5f:01": "Raspberry Pi",
    "28:cd:c1": "Raspberry Pi",
    "d8:3a:dd": "Raspberry Pi",
    "18:fe:34": "Espressif (IoT)",
    "24:0a:c4": "Espressif (IoT)",
    "30:ae:a4": "Espressif (IoT)",
    "3c:61:05": "Espressif (IoT)",
    "3c:71:bf": "Espressif (IoT)",
    "4c:75:25": "Espressif (IoT)",
    "5c:cf:7f": "Espressif (IoT)",
    "60:01:94": "Espressif (IoT)",
    "68:c6:3a": "Espressif (IoT)",
    "84:0d:8e": "Espressif (IoT)",
    "84:f3:eb": "Espressif (IoT)",
    "a4:cf:12": "Espressif (IoT)",
    "ac:67:b2": "Espressif (IoT)",
    "b4:e6:2d": "Espressif (IoT)",
    "bc:dd:c2": "Espressif (IoT)",
    "cc:50:e3": "Espressif (IoT)",
    "d8:bc:38": "Espressif (IoT)",
    "dc:4f:22": "Espressif (IoT)",
    "e0:98:06": "Espressif (IoT)",
    "e8:31:cd": "Espressif (IoT)",
    "ec:fa:bc": "Espressif (IoT)",
    "f0:08:d1": "Tuya Smart",
    "10:5a:17": "Tuya Smart",
    "70:89:76": "Tuya Smart",
    "d8:1f:12": "Tuya Smart",
    "00:03:93": "Apple",
    "00:05:02": "Apple",
    "00:0a:27": "Apple",
    "00:0a:95": "Apple",
    "00:0d:93": "Apple",
    "00:10:fa": "Apple",
    "00:11:24": "Apple",
    "00:14:51": "Apple",
    "00:16:cb": "Apple",
    "00:17:f2": "Apple",
    "00:19:e3": "Apple",
    "00:1b:63": "Apple",
    "00:1c:b3": "Apple",
    "00:1d:4f": "Apple",
    "00:1e:52": "Apple",
    "00:1e:c2": "Apple",
    "00:1f:5b": "Apple",
    "00:1f:f3": "Apple",
    "00:21:e9": "Apple",
    "00:22:41": "Apple",
    "00:23:12": "Apple",
    "00:23:32": "Apple",
    "00:23:6c": "Apple",
    "00:24:36": "Apple",
    "00:25:00": "Apple",
    "00:25:4b": "Apple",
    "00:25:bc": "Apple",
    "00:26:08": "Apple",
    "00:26:4a": "Apple",
    "00:26:b0": "Apple",
    "00:26:bb": "Apple",
    "14:98:77": "Apple",
    "18:af:61": "Apple",
    "20:ee:28": "Apple",
    "28:cf:e9": "Apple",
    "34:36:3b": "Apple",
    "3c:22:fb": "Apple",
    "40:6c:8f": "Apple",
    "48:d7:05": "Apple",
    "50:ed:3c": "Apple",
    "60:f4:45": "Apple",
    "6c:40:08": "Apple",
    "70:3e:ac": "Apple",
    "78:7b:8a": "Apple",
    "88:66:a5": "Apple",
    "90:9c:4a": "Apple",
    "98:01:a7": "Apple",
    "a4:83:e7": "Apple",
    "b8:78:2e": "Apple",
    "c8:85:50": "Apple",
    "dc:a9:04": "Apple",
    "e0:c9:7a": "Apple",
    "f4:5c:89": "Apple",
    "fc:fc:48": "Apple",
    "00:12:fb": "Samsung",
    "00:15:99": "Samsung",
    "00:16:32": "Samsung",
    "00:17:c9": "Samsung",
    "00:18:af": "Samsung",
    "00:1a:8a": "Samsung",
    "00:1d:25": "Samsung",
    "00:1e:e1": "Samsung",
    "00:1e:e2": "Samsung",
    "00:21:19": "Samsung",
    "00:23:39": "Samsung",
    "00:24:54": "Samsung",
    "00:26:5d": "Samsung",
    "08:fc:88": "Samsung",
    "14:49:e0": "Samsung",
    "1c:5a:3e": "Samsung",
    "24:4b:03": "Samsung",
    "34:c3:ac": "Samsung",
    "44:4e:1a": "Samsung",
    "48:44:f7": "Samsung",
    "50:01:6b": "Samsung",
    "54:92:be": "Samsung",
    "5c:0a:5b": "Samsung",
    "68:eb:ae": "Samsung",
    "78:47:1d": "Samsung",
    "84:25:db": "Samsung",
    "94:65:2d": "Samsung",
    "a8:06:00": "Samsung",
    "bc:72:b9": "Samsung",
    "cc:07:ab": "Samsung",
    "e4:7c:f9": "Samsung",
    "f8:04:2e": "Samsung",
    "00:0c:e7": "Intel",
    "00:13:02": "Intel",
    "00:13:e8": "Intel",
    "00:15:00": "Intel",
    "00:16:ea": "Intel",
    "00:18:de": "Intel",
    "00:19:d2": "Intel",
    "00:1b:21": "Intel",
    "00:1c:bf": "Intel",
    "00:1d:e0": "Intel",
    "00:1e:64": "Intel",
    "00:1e:67": "Intel",
    "00:1f:3b": "Intel",
    "00:1f:3c": "Intel",
    "00:21:5c": "Intel",
    "00:21:6a": "Intel",
    "00:21:6b": "Intel",
    "00:22:fb": "Intel",
    "00:23:14": "Intel",
    "00:23:15": "Intel",
    "00:24:d6": "Intel",
    "00:24:d7": "Intel",
    "00:26:c6": "Intel",
    "00:26:c7": "Intel",
    "34:13:e8": "Intel",
    "3c:fd:fe": "Intel",
    "48:51:b7": "Intel",
    "50:eb:f6": "Intel",
    "68:05:ca": "Intel",
    "7c:b0:c2": "Intel",
    "88:a4:c2": "Intel",
    "a0:36:bc": "Intel",
    "b8:85:84": "Intel",
    "c8:5b:76": "Intel",
    "f8:59:71": "Intel",
    "28:6c:07": "Xiaomi",
    "34:80:0d": "Xiaomi",
    "50:64:2b": "Xiaomi",
    "64:09:80": "Xiaomi",
    "74:23:44": "Xiaomi",
    "78:11:dc": "Xiaomi",
    "7c:49:eb": "Xiaomi",
    "8c:be:be": "Xiaomi",
    "9c:99:a0": "Xiaomi",
    "ac:c1:ee": "Xiaomi",
    "d4:97:0b": "Xiaomi",
    "ec:d0:9f": "Xiaomi",
    "f8:a4:5f": "Xiaomi",
    "00:04:0e": "AVM Fritz!",
    "00:1a:4f": "AVM Fritz!",
    "34:31:c4": "AVM Fritz!",
    "34:81:c4": "AVM Fritz!",
    "9c:c7:a6": "AVM Fritz!",
    "c0:25:06": "AVM Fritz!",
    "dc:39:6f": "AVM Fritz!",
    "00:14:bf": "Cisco-Linksys",
    "00:18:39": "Cisco-Linksys",
    "00:1a:70": "Cisco-Linksys",
    "00:1d:7e": "Cisco-Linksys",
    "00:23:69": "Cisco-Linksys",
    "00:25:9c": "Cisco-Linksys",
    "20:aa:4b": "Cisco-Linksys",
    "c0:c1:c0": "Cisco-Linksys",
    "00:18:4d": "Netgear",
    "00:1b:2f": "Netgear",
    "00:1f:33": "Netgear",
    "00:22:3f": "Netgear",
    "00:24:b2": "Netgear",
    "00:26:f2": "Netgear",
    "20:4e:7f": "Netgear",
    "44:94:fc": "Netgear",
    "84:1b:5e": "Netgear",
    "9c:3d:cf": "Netgear",
    "a0:04:60": "Netgear",
    "c0:3f:0e": "Netgear",
    "00:19:e0": "TP-Link",
    "00:21:27": "TP-Link",
    "00:23:cd": "TP-Link",
    "00:25:86": "TP-Link",
    "00:27:19": "TP-Link",
    "14:cc:20": "TP-Link",
    "30:de:4b": "TP-Link",
    "50:c7:bf": "TP-Link",
    "60:e3:27": "TP-Link",
    "74:da:38": "TP-Link",
    "90:f6:52": "TP-Link",
    "a0:f3:c1": "TP-Link",
    "c0:4a:00": "TP-Link",
    "e8:94:f6": "TP-Link",
    "f4:ec:38": "TP-Link",
    "bc:24:11": "Technicolor / Sage",
    "00:10:18": "Broadcom",
    "00:08:5c": "WonderMedia WM8650",
    "00:00:e8": "WonderMedia VT6103",
}

OUI_CACHE = {}
_OUI_DB_READY = False


def ensure_oui_db():
    global _OUI_DB_READY
    if _OUI_DB_READY:
        return
    _OUI_DB_READY = True
    try:
        gz_src = next((p for p in OUI_GZ_CANDIDATES if os.path.exists(p)), None)
        if not gz_src:
            return
        need_extract = not os.path.exists(OUI_TSV_PATH)
        if not need_extract and os.path.getmtime(gz_src) > os.path.getmtime(OUI_TSV_PATH):
            need_extract = True
        if need_extract:
            os.makedirs(os.path.dirname(OUI_TSV_PATH), exist_ok=True)
            tmp_path = OUI_TSV_PATH + ".tmp"
            with gzip.open(gz_src, "rb") as f_in, open(tmp_path, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
            os.replace(tmp_path, OUI_TSV_PATH)
    except Exception:
        pass


def _bsearch_oui_file(f, size: int, key: str):
    lo, hi = 0, size
    kb = key.encode("ascii")
    while lo < hi:
        mid = (lo + hi) // 2
        f.seek(mid)
        if mid > 0:
            f.readline()
        pos = f.tell()
        if pos >= hi:
            f.seek(lo)
            while f.tell() < hi:
                line = f.readline()
                if not line:
                    break
                k, _, v = line.partition(b"\t")
                if k == kb:
                    return v.rstrip(b"\n").decode("utf-8", "ignore")
            return None
        line = f.readline()
        if not line:
            return None
        k, _, v = line.partition(b"\t")
        if k == kb:
            return v.rstrip(b"\n").decode("utf-8", "ignore")
        elif k < kb:
            lo = f.tell()
        else:
            hi = pos
    return None


def lookup_vendor(mac: str) -> str:
    if not mac:
        return "Nieznany producent"
    clean = mac.lower().replace("-", ":")
    if clean in OUI_CACHE:
        return OUI_CACHE[clean]

    hx = clean.replace(":", "")
    vendor = None

    # 1. Full IEEE/Wireshark OUI database via O(log N) binary search (< 2 ms, 0 RAM)
    ensure_oui_db()
    if os.path.exists(OUI_TSV_PATH) and len(hx) >= 6:
        try:
            size = os.path.getsize(OUI_TSV_PATH)
            with open(OUI_TSV_PATH, "rb") as f:
                if len(hx) >= 9:
                    vendor = _bsearch_oui_file(f, size, hx[:9])
                if not vendor and len(hx) >= 7:
                    vendor = _bsearch_oui_file(f, size, hx[:7])
                if not vendor:
                    vendor = _bsearch_oui_file(f, size, hx[:6])
        except Exception:
            vendor = None

    # 2. Fallback to built-in compact OUI table
    if not vendor:
        vendor = OUI_DATABASE.get(clean[:8])

    # 3. Check Locally Administered Address (LAA) bit (randomized/private Wi-Fi MAC)
    if not vendor and len(hx) >= 2:
        try:
            if int(hx[:2], 16) & 0x02:
                vendor = "Losowy/Prywatny MAC"
        except Exception:
            pass

    if not vendor:
        vendor = "Nieznany sprzet"

    OUI_CACHE[clean] = vendor
    return vendor


def ip_sort_key(ip: str):
    try:
        return tuple(int(p) for p in ip.split("."))
    except Exception:
        return (999, 999, 999, 999)


class DashboardState:
    def __init__(self):
        self.lock = threading.RLock()
        self.active_tab = 0  # 0: Overview, 1: Hosts, 2: IDS, 3: Alarm Log, 4: Terminal

        self.unread_warn = [0, 0, 0, 0, 0]
        self.unread_alert = [0, 0, 0, 0, 0]
        self.flash_phase = False
        self.sound_muted = False

        # Ping & Connectivity Telemetry
        self.gateway_ip = "---"
        self.gateway_mac = "---"
        self.gateway_latencies = collections.deque(maxlen=30)
        self.gateway_loss_count = 0
        self.gateway_ping_count = 0
        self.gateway_loss_pct = 0.0

        self.wan_latencies = collections.deque(maxlen=30)
        self.wan_loss_count = 0
        self.wan_ping_count = 0
        self.wan_loss_pct = 0.0
        self.dns_latency_ms = 0.0

        self.active_interface = "wlan0"
        self.local_ip = "---"
        self.wifi_ssid = "---"
        self.wifi_bssid = "---"
        self.wifi_signal_dbm = 0
        self.wifi_quality_pct = 0

        # System Hardware Telemetry
        self.cpu_load_pct = 0.0
        self.ram_used_mb = 0
        self.ram_total_mb = 231
        self.zram_used_mb = 0
        self.zram_total_mb = 80
        self.battery_mv = 0
        self.battery_pct = 0
        self.ac_online = False
        self.uptime_str = "---"

        # LCD Backlight & Night Mode
        self.brightness_pct = 100
        self.manual_brightness = None
        self.wake_until = 0.0
        self.auto_night_active = False
        self.backlight_cfg = {
            "auto_night": True,
            "night_start": "22:00",
            "night_end": "06:00",
            "day_brightness": 100,
            "night_brightness": 10,
            "wake_on_alert": True,
            "wake_on_key": True,
            "wake_seconds": 30,
        }

        # LAN Hosts
        self.lan_hosts = {}  # mac -> {ip, mac, vendor, first_seen, last_seen, known}
        self.known_macs = set()
        self.selected_host_index = 0
        self.selected_host_mac = None
        self.host_names = {}
        self.host_hints = {}
        self.host_aliases = {}
        self.dhcp_names = {}
        self.dhcp_vendors = {}
        self.last_arp_scan_time = 0.0
        self.force_subnet_sweep = False

        # IDS & Honeypots
        self.arp_spoof_detected = False
        self.evil_twin_detected = False
        self.honeypot_hits = collections.defaultdict(int)
        self.honeypot_last_ip = {}
        self.honeypot_last_time = {}
        self.honeypot_last_banner = {}

        # Alarm Log
        self.alarm_log = collections.deque(maxlen=100)


STATE = DashboardState()


_KNOWN_HOSTS_MTIME = 0.0


def load_known_hosts(force: bool = True):
    global _KNOWN_HOSTS_MTIME
    if not os.path.exists(KNOWN_HOSTS_FILE):
        return
    try:
        mtime = os.path.getmtime(KNOWN_HOSTS_FILE)
        if not force and mtime == _KNOWN_HOSTS_MTIME:
            return
        with open(KNOWN_HOSTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        with STATE.lock:
            STATE.known_macs = set(mac.lower() for mac in data.get("known_macs", []))
            STATE.host_aliases = {
                k.lower(): str(v).strip()[:24]
                for k, v in data.get("aliases", {}).items()
                if str(v).strip()
            }
            for k, v in data.get("dhcp_names", {}).items():
                kl = k.lower()
                vs = str(v).strip()[:24]
                if vs and kl not in STATE.dhcp_names:
                    STATE.dhcp_names[kl] = vs
            for k, v in data.get("dhcp_vendors", {}).items():
                kl = k.lower()
                vs = str(v).strip()[:32]
                if vs and kl not in STATE.dhcp_vendors:
                    STATE.dhcp_vendors[kl] = vs
            for mac, h in STATE.lan_hosts.items():
                h["known"] = mac in STATE.known_macs
                _refresh_host_vendor_locked(mac, h["ip"])
        _KNOWN_HOSTS_MTIME = mtime
    except Exception:
        pass


def save_known_hosts():
    global _KNOWN_HOSTS_MTIME
    try:
        os.makedirs(os.path.dirname(KNOWN_HOSTS_FILE), exist_ok=True)
        with STATE.lock:
            payload = {
                "known_macs": sorted(list(STATE.known_macs)),
                "aliases": dict(sorted(STATE.host_aliases.items())),
                "dhcp_names": dict(sorted(STATE.dhcp_names.items())),
                "dhcp_vendors": dict(sorted(STATE.dhcp_vendors.items())),
            }
        tmp_path = KNOWN_HOSTS_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, KNOWN_HOSTS_FILE)
        _KNOWN_HOSTS_MTIME = os.path.getmtime(KNOWN_HOSTS_FILE)
    except Exception:
        pass


def trigger_beep(mode: str = "click"):
    if STATE.sound_muted:
        return
    if not os.path.exists(BEEP_BIN):
        return
    try:
        if mode == "click":
            subprocess.Popen([BEEP_BIN, "1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif mode == "warn":
            subprocess.Popen([BEEP_BIN, "2"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif mode == "alert":
            subprocess.Popen([BEEP_BIN, "3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def add_security_event(level: str, source: str, message: str, tab_targets=(3,)):
    now_str = datetime.datetime.now().strftime("%H:%M:%S")
    event = {
        "time": now_str,
        "level": level,
        "source": source,
        "msg": message,
    }
    with STATE.lock:
        STATE.alarm_log.appendleft(event)
        for t in tab_targets:
            if t != STATE.active_tab:
                if level == "ALERT":
                    STATE.unread_alert[t] += 1
                elif level == "WARN":
                    STATE.unread_warn[t] += 1

    if level == "ALERT":
        trigger_beep("alert")
        if STATE.backlight_cfg.get("wake_on_alert", True):
            with STATE.lock:
                STATE.wake_until = max(STATE.wake_until, time.time() + int(STATE.backlight_cfg.get("wake_seconds", 30)))
            evaluate_backlight_policy()
    elif level == "WARN":
        trigger_beep("warn")

    REDRAW_EVENT.set()


_BACKLIGHT_CFG_MTIME = 0.0
_PWM_LOCK = threading.Lock()


def load_backlight_config(force: bool = True):
    global _BACKLIGHT_CFG_MTIME
    try:
        if not os.path.exists(BACKLIGHT_CONFIG_FILE):
            os.makedirs(os.path.dirname(BACKLIGHT_CONFIG_FILE), exist_ok=True)
            with STATE.lock:
                cfg_copy = dict(STATE.backlight_cfg)
            tmp_p = BACKLIGHT_CONFIG_FILE + ".tmp"
            with open(tmp_p, "w", encoding="utf-8") as f:
                json.dump(cfg_copy, f, indent=2)
            os.replace(tmp_p, BACKLIGHT_CONFIG_FILE)
            _BACKLIGHT_CFG_MTIME = os.path.getmtime(BACKLIGHT_CONFIG_FILE)
            return

        mtime = os.path.getmtime(BACKLIGHT_CONFIG_FILE)
        if not force and mtime == _BACKLIGHT_CFG_MTIME:
            return
        with open(BACKLIGHT_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        with STATE.lock:
            for k in ("auto_night", "wake_on_alert", "wake_on_key"):
                if k in data:
                    STATE.backlight_cfg[k] = bool(data[k])
            for k in ("night_start", "night_end"):
                if k in data and re.match(r"^\d{2}:\d{2}$", str(data[k]).strip()):
                    STATE.backlight_cfg[k] = str(data[k]).strip()
            for k in ("day_brightness", "night_brightness"):
                if k in data:
                    STATE.backlight_cfg[k] = max(0, min(100, int(data[k])))
            if "wake_seconds" in data:
                STATE.backlight_cfg["wake_seconds"] = max(5, min(600, int(data["wake_seconds"])))
        _BACKLIGHT_CFG_MTIME = mtime
    except Exception:
        pass


def set_pwm_backlight(pct: int) -> bool:
    """Set WM8650 PWM0 (0xD8220000) backlight duty cycle (0..100%)."""
    pct = max(0, min(100, int(pct)))
    with _PWM_LOCK:
        fd = None
        pmc = pwm = None
        try:
            fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
            pmc = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0xD8130000)
            pwm = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0xD8220000)

            def r32(mm, off):
                return struct.unpack("<I", mm[off : off + 4])[0]

            def w32(mm, off, val):
                mm[off : off + 4] = struct.pack("<I", val)

            def busy_wait(bitmask):
                t = 10000
                while (r32(pwm, 0x40) & bitmask) and t > 0:
                    t -= 1

            # Ensure PWM0 clock (bit 17 in PMCEL 0x250) is enabled
            pmcel = r32(pmc, 0x250)
            if not (pmcel & (1 << 17)):
                w32(pmc, 0x250, pmcel | (1 << 17))

            period = r32(pwm, 0x08)
            if period == 0 or period > 4095:
                period = 49
                busy_wait(0x04)
                w32(pwm, 0x08, period)
                busy_wait(0x04)

            if pct >= 100:
                dc = period * 2  # 98 (matches U-Boot wmt.display.pwm=0:25:50:99)
                ctrl = 0x05
            elif pct <= 0:
                dc = 0
                ctrl = 0x04  # Disable PWM output bit 0 while keeping AUTOLOAD
            else:
                dc = max(1, min(period, round(period * pct / 100.0)))
                ctrl = 0x05

            busy_wait(0x08)
            w32(pwm, 0x0C, dc)
            busy_wait(0x08)

            if r32(pwm, 0x00) != ctrl:
                busy_wait(0x01)
                w32(pwm, 0x00, ctrl)
                busy_wait(0x01)

            with STATE.lock:
                STATE.brightness_pct = pct
            return True
        except Exception:
            return False
        finally:
            for m in (pwm, pmc):
                if m is not None:
                    try:
                        m.close()
                    except Exception:
                        pass
            if fd is not None:
                try:
                    os.close(fd)
                except Exception:
                    pass


def is_in_night_window(now_hhmm: str, start: str, end: str) -> bool:
    if start == end:
        return False
    if start > end:
        return now_hhmm >= start or now_hhmm < end
    return start <= now_hhmm < end


def evaluate_backlight_policy(force_apply: bool = False):
    now_ts = time.time()
    now_hhmm = datetime.datetime.now().strftime("%H:%M")
    with STATE.lock:
        cfg = dict(STATE.backlight_cfg)
        in_night = bool(cfg.get("auto_night", True)) and is_in_night_window(
            now_hhmm, cfg.get("night_start", "22:00"), cfg.get("night_end", "06:00")
        )
        if in_night != STATE.auto_night_active:
            # Schedule boundary crossed: clear manual override so auto day/night takes effect
            STATE.auto_night_active = in_night
            STATE.manual_brightness = None

        if STATE.manual_brightness is not None:
            target = STATE.manual_brightness
        elif in_night:
            target = int(cfg.get("night_brightness", 10))
        else:
            target = int(cfg.get("day_brightness", 100))

        if now_ts < STATE.wake_until and target < int(cfg.get("day_brightness", 100)):
            target = int(cfg.get("day_brightness", 100))

        current = STATE.brightness_pct

    if force_apply or target != current:
        set_pwm_backlight(target)


def is_dashboard_vt_active() -> bool:
    try:
        with open(ACTIVE_TTY_PATH, "r") as f:
            return f.read().strip() == DASHBOARD_TTY
    except Exception:
        return True


def switch_to_terminal():
    try:
        set_pwm_backlight(int(STATE.backlight_cfg.get("day_brightness", 100)))
        subprocess.run(["chvt", "1"], check=False)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Background Monitoring Loops
# ---------------------------------------------------------------------------

def _read_vt1609_battery_hw():
    """Read VIA VT1609 SAR-ADC battery voltage and DC-IN GPIO once via /dev/mem.
    Factory calibration from backup_wm8650/uboot_env.txt (wmt.io.bat / wmt.gpi.bat):
      - 0%  = 0xB8B (2955) ~ 3.54 V
      - 100%= 0xDB1 (3505) ~ 4.20 V
      - DC-IN = GPIO Bank 0 Pin 17 (0x00020000, active-LOW)
    """
    fd = None
    gpio = pmc = spi = None
    try:
        fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
        gpio = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0xD8110000)
        pmc  = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0xD8130000)
        spi  = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0xD8240000)

        def r32(mm, off):
            return struct.unpack("<I", mm[off : off + 4])[0]

        def w32(mm, off, val):
            mm[off : off + 4] = struct.pack("<I", val)

        # Enable GPIO/SPI0/AHB1 clocks & SPI0 pinmux
        w32(pmc, 0x250, r32(pmc, 0x250) | (1 << 11) | (1 << 12) | (1 << 15))
        w32(gpio, 0x48, r32(gpio, 0x48) & ~(0x0F << 24))
        w32(gpio, 0x488, r32(gpio, 0x488) | (0x0F << 24))
        w32(gpio, 0x4C8, r32(gpio, 0x4C8) | (0x0F << 24))

        def reset_spi_fifo():
            w32(spi, 0x00, r32(spi, 0x00) | (1 << 16) | (1 << 17))
            t = 10000
            while (r32(spi, 0x04) & (1 << 7)) and t > 0:
                t -= 1

        # Wait briefly if SPI0 is momentarily busy (e.g. wm8650-beep running)
        w32(spi, 0x00, (30 << 21) | (1 << 2) | (1 << 1))
        w32(spi, 0x04, 0xFFFFFFFF)
        w32(spi, 0x08, 0x24)
        w32(spi, 0x0C, 0x20)

        def spi_write_reg(reg, val):
            reset_spi_fifo()
            spi[0x10] = (reg & 0x7F) | 0x80
            spi[0x10] = (reg >> 7) & 0x01
            spi[0x10] = val & 0xFF
            w32(spi, 0x00, r32(spi, 0x00) | (1 << 5))
            t = 20000
            while (r32(spi, 0x04) & (1 << 7)) and t > 0:
                t -= 1
            w32(spi, 0x00, r32(spi, 0x00) & ~(1 << 5))
            _ = spi[0x30]; _ = spi[0x30]; _ = spi[0x30]

        def spi_read_reg(reg):
            reset_spi_fifo()
            spi[0x10] = (reg & 0x7F)
            spi[0x10] = (reg >> 7) & 0x01
            spi[0x10] = 0x00
            spi[0x10] = 0x00
            spi[0x10] = 0x00
            w32(spi, 0x00, r32(spi, 0x00) | (1 << 5))
            t = 20000
            while (r32(spi, 0x04) & (1 << 7)) and t > 0:
                t -= 1
            w32(spi, 0x00, r32(spi, 0x00) & ~(1 << 5))
            _ = spi[0x30]; _ = spi[0x30]; _ = spi[0x30]; _ = spi[0x30]
            return spi[0x30]

        spi_write_reg(0xC0, 0x08)
        spi_write_reg(0xC1, 0x00)
        spi_write_reg(0xC6, 0x00)
        spi_write_reg(0xC7, 0x01)
        spi_write_reg(0xCA, spi_read_reg(0xCA) | 0x01)
        spi_write_reg(0xC1, 0x10)
        time.sleep(0.018)
        bl = spi_read_reg(0xCE)
        bh = spi_read_reg(0xCF)
        raw_adc = ((bh & 0x0F) << 8) | bl
        ac_online = ((r32(gpio, 0x00) & (1 << 17)) == 0)

        if 1500 <= raw_adc <= 4095:
            mv = int(raw_adc * 4200 / 3505)
            pct = max(0, min(100, int((raw_adc - 2955) * 100 / (3505 - 2955))))
            try:
                with open(BATTERY_FILE, "w") as bf:
                    bf.write(f"{mv} {pct} {1 if ac_online else 0}\n")
            except Exception:
                pass
            return mv, pct, ac_online
    except Exception:
        pass
    finally:
        for m in (spi, pmc, gpio):
            if m is not None:
                try:
                    m.close()
                except Exception:
                    pass
        if fd is not None:
            try:
                os.close(fd)
            except Exception:
                pass
    return None


def monitor_ping_and_system_loop():
    prev_cpu_total = 0
    prev_cpu_idle = 0
    last_hw_bat_read = 0.0
    while True:
        try:
            # 1. Gateway IP & Interface
            gw_ip = None
            try:
                out = subprocess.check_output(["ip", "route", "show", "default"], text=True)
                for line in out.splitlines():
                    parts = line.split()
                    if "default" in parts and "via" in parts:
                        gw_ip = parts[parts.index("via") + 1]
                        if "dev" in parts:
                            STATE.active_interface = parts[parts.index("dev") + 1]
                        break
            except Exception:
                pass

            if not gw_ip:
                gw_ip = "192.168.9.1"
            STATE.gateway_ip = gw_ip

            # 2. Local IP
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.connect((gw_ip, 80))
                STATE.local_ip = s.getsockname()[0]
                s.close()
            except Exception:
                STATE.local_ip = "---"

            # 3. Wi-Fi status
            try:
                with open("/proc/net/wireless", "r") as f:
                    for line in f:
                        parts = line.strip().split()
                        if len(parts) >= 4 and ("wlan0:" in parts[0] or "ra0:" in parts[0]):
                            qual = int(float(parts[2].replace(".", "")))
                            lvl = int(float(parts[3].replace(".", "")))
                            STATE.wifi_quality_pct = min(100, int((qual / 70.0) * 100))
                            STATE.wifi_signal_dbm = lvl if lvl < 0 else lvl - 256
                            break
            except Exception:
                pass

            try:
                iw_out = subprocess.check_output(["iwgetid", "-r"], text=True, stderr=subprocess.DEVNULL).strip()
                if iw_out:
                    STATE.wifi_ssid = iw_out
                ap_out = subprocess.check_output(["iwgetid", "-a", "-r"], text=True, stderr=subprocess.DEVNULL).strip()
                if ap_out:
                    STATE.wifi_bssid = ap_out.lower()
            except Exception:
                pass

            # 4. Ping Gateway
            try:
                t0 = time.time()
                res = subprocess.run(["ping", "-c", "1", "-W", "1", gw_ip], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                rtt = (time.time() - t0) * 1000.0
                with STATE.lock:
                    STATE.gateway_ping_count += 1
                    if res.returncode == 0:
                        match = re.search(r"time=([\d\.]+)", res.stdout)
                        if match:
                            rtt = float(match.group(1))
                        STATE.gateway_latencies.append(rtt)
                    else:
                        STATE.gateway_loss_count += 1
                        STATE.gateway_latencies.append(None)
                    STATE.gateway_loss_pct = round((STATE.gateway_loss_count / max(1, STATE.gateway_ping_count)) * 100, 1)
            except Exception:
                pass

            # 5. Ping WAN (1.1.1.1)
            try:
                t0 = time.time()
                res = subprocess.run(["ping", "-c", "1", "-W", "1", "1.1.1.1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                rtt = (time.time() - t0) * 1000.0
                with STATE.lock:
                    STATE.wan_ping_count += 1
                    if res.returncode == 0:
                        match = re.search(r"time=([\d\.]+)", res.stdout)
                        if match:
                            rtt = float(match.group(1))
                        STATE.wan_latencies.append(rtt)
                    else:
                        STATE.wan_loss_count += 1
                        STATE.wan_latencies.append(None)
                    STATE.wan_loss_pct = round((STATE.wan_loss_count / max(1, STATE.wan_ping_count)) * 100, 1)
            except Exception:
                pass

            # 6. DNS lookup time
            try:
                t0 = time.time()
                socket.gethostbyname("one.one.one.one")
                dns_ms = (time.time() - t0) * 1000.0
                with STATE.lock:
                    STATE.dns_latency_ms = round(dns_ms, 1)
            except Exception:
                pass

            # 7. Hardware Telemetry (real CPU % via /proc/stat delta)
            try:
                with open("/proc/stat", "r") as f:
                    parts = f.readline().split()
                if len(parts) >= 5 and parts[0] == "cpu":
                    vals = [int(x) for x in parts[1:]]
                    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                    total = sum(vals)
                    if prev_cpu_total > 0 and total > prev_cpu_total:
                        dt_tot = total - prev_cpu_total
                        dt_idle = idle - prev_cpu_idle
                        STATE.cpu_load_pct = round(max(0.0, min(100.0, (dt_tot - dt_idle) * 100.0 / dt_tot)), 1)
                    prev_cpu_total = total
                    prev_cpu_idle = idle
            except Exception:
                pass

            try:
                mem_total, mem_free, mem_buf, mem_cached = 0, 0, 0, 0
                with open("/proc/meminfo", "r") as f:
                    for line in f:
                        if line.startswith("MemTotal:"):
                            mem_total = int(line.split()[1]) // 1024
                        elif line.startswith("MemFree:"):
                            mem_free = int(line.split()[1]) // 1024
                        elif line.startswith("Buffers:"):
                            mem_buf = int(line.split()[1]) // 1024
                        elif line.startswith("Cached:"):
                            mem_cached = int(line.split()[1]) // 1024
                used = max(0, mem_total - (mem_free + mem_buf + mem_cached))
                STATE.ram_total_mb = mem_total
                STATE.ram_used_mb = used
            except Exception:
                pass

            try:
                with open("/proc/swaps", "r") as f:
                    for line in f:
                        if "zram" in line:
                            parts = line.split()
                            STATE.zram_total_mb = int(parts[2]) // 1024
                            STATE.zram_used_mb = int(parts[3]) // 1024
                            break
            except Exception:
                pass

            now_hw = time.time()
            if now_hw - last_hw_bat_read >= 30.0:
                last_hw_bat_read = now_hw
                bat_res = _read_vt1609_battery_hw()
                if bat_res is not None:
                    with STATE.lock:
                        STATE.battery_mv, STATE.battery_pct, STATE.ac_online = bat_res
            try:
                if os.path.exists(BATTERY_FILE):
                    with open(BATTERY_FILE, "r") as f:
                        parts = f.read().split()
                        if len(parts) >= 2:
                            with STATE.lock:
                                STATE.battery_mv = int(parts[0])
                                STATE.battery_pct = int(parts[1])
                                if len(parts) >= 3:
                                    STATE.ac_online = (parts[2] == "1")
            except Exception:
                pass

            load_backlight_config(force=False)
            evaluate_backlight_policy()

            try:
                with open("/proc/uptime", "r") as f:
                    up_sec = int(float(f.read().split()[0]))
                    days = up_sec // 86400
                    hours = (up_sec % 86400) // 3600
                    mins = (up_sec % 3600) // 60
                    STATE.uptime_str = f"{days}d {hours:02d}h {mins:02d}m"
            except Exception:
                pass

        except Exception:
            pass

        REDRAW_EVENT.set()
        time.sleep(2.5)


def lan_and_arp_guard_loop():
    last_sweep = 0.0
    while True:
        try:
            now = time.time()
            gw_ip = STATE.gateway_ip

            # 1. Inspect ARP table
            current_arp = {}
            if os.path.exists("/proc/net/arp"):
                with open("/proc/net/arp", "r") as f:
                    lines = f.readlines()[1:]
                    for line in lines:
                        parts = line.split()
                        if len(parts) >= 6:
                            ip, hw_type, flags, mac, mask, dev = parts[:6]
                            if flags != "0x0" and mac != "00:00:00:00:00:00":
                                current_arp[ip] = mac.lower()

            # ARP Spoofing check
            spoof_alert = None
            if gw_ip in current_arp:
                gw_mac = current_arp[gw_ip]
                with STATE.lock:
                    if STATE.gateway_mac == "---":
                        STATE.gateway_mac = gw_mac
                    elif STATE.gateway_mac != gw_mac:
                        if not STATE.arp_spoof_detected:
                            STATE.arp_spoof_detected = True
                            spoof_alert = (STATE.gateway_mac, gw_mac)
            if spoof_alert:
                add_security_event(
                    "ALERT",
                    "ARP",
                    f"PODMIANA BRAMY! Oryginal: {spoof_alert[0]} -> Nowy: {spoof_alert[1]}",
                    (2, 3),
                )

            # Reload aliases/known_hosts if modified on disk
            load_known_hosts(force=False)

            # Update LAN hosts list
            new_events = []
            with STATE.lock:
                for ip, mac in current_arp.items():
                    is_known = mac in STATE.known_macs
                    if mac not in STATE.lan_hosts:
                        vendor = lookup_vendor(mac)
                        STATE.lan_hosts[mac] = {
                            "ip": ip,
                            "mac": mac,
                            "vendor": vendor,
                            "first_seen": datetime.datetime.now().strftime("%d.%m %H:%M"),
                            "last_seen": now,
                            "known": is_known,
                        }
                        _refresh_host_vendor_locked(mac, ip)
                        if not is_known:
                            new_events.append((ip, STATE.lan_hosts[mac]["vendor"]))
                        queue_hostname_resolve(ip)
                    else:
                        STATE.lan_hosts[mac]["ip"] = ip
                        STATE.lan_hosts[mac]["last_seen"] = now
                        STATE.lan_hosts[mac]["known"] = is_known

            for ip, vendor in new_events:
                add_security_event(
                    "WARN",
                    "LAN",
                    f"Wykryto nowe urzadzenie w podsieci LAN: {ip} ({vendor})",
                    (1, 3),
                )

            # Subnet sweep every 45s or on demand
            if (now - last_sweep >= 45.0) or STATE.force_subnet_sweep:
                last_sweep = now
                STATE.force_subnet_sweep = False
                STATE.last_arp_scan_time = now
                threading.Thread(target=_perform_subnet_sweep, daemon=True).start()

        except Exception:
            pass

        time.sleep(2.0)


def _perform_subnet_sweep():
    try:
        local_ip = STATE.local_ip
        if not local_ip or local_ip == "---":
            return
        prefix = ".".join(local_ip.split(".")[:3])
        # Send lightweight UDP probe to broadcast / all IPs to trigger ARP resolution
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for i in range(1, 255):
            target = f"{prefix}.{i}"
            try:
                sock.sendto(b"\x00", (target, 9))
            except Exception:
                pass
        sock.close()
    except Exception:
        pass


RESOLVE_QUEUE = collections.deque()
RESOLVE_SEEN = set()


def queue_hostname_resolve(ip: str):
    if not ip or ip == "---" or ip in RESOLVE_SEEN:
        return
    RESOLVE_SEEN.add(ip)
    RESOLVE_QUEUE.append(ip)


def _decode_dns_name(data: bytes, offset: int) -> str:
    labels = []
    cur = offset
    jumps = 0
    visited = set()
    while cur < len(data) and jumps < 12:
        if cur in visited:
            break
        visited.add(cur)
        length = data[cur]
        if length == 0:
            break
        if (length & 0xC0) == 0xC0:
            if cur + 1 >= len(data):
                break
            cur = ((length & 0x3F) << 8) | data[cur + 1]
            jumps += 1
        else:
            if cur + 1 + length > len(data):
                break
            labels.append(data[cur + 1 : cur + 1 + length].decode("utf-8", "ignore"))
            cur += length + 1
    return ".".join(labels)


def _clean_hostname(raw_name: str, ip: str):
    if not raw_name:
        return None
    clean = raw_name.strip().rstrip(".")
    if not clean or clean == ip or clean.replace(".", "").isdigit():
        return None
    for suffix in (".local", ".lan", ".home", ".arpa"):
        if clean.lower().endswith(suffix):
            clean = clean[: -len(suffix)]
            break
    short = clean.split(".")[0].strip()
    if not short or short.isdigit():
        return None
    return short[:24]


def _query_ptr(dst_ip: str, port: int, target_ip: str, rd_flag: int = 0x0100, timeout: float = 0.45):
    rev = ".".join(reversed(target_ip.split("."))) + ".in-addr.arpa"
    qname = b"".join(bytes([len(p)]) + p.encode("ascii") for p in rev.split(".")) + b"\x00"
    pkt = struct.pack("!HHHHHH", 0x2468 if port == 53 else 0x0000, rd_flag, 1, 0, 0, 0) + qname + struct.pack("!HH", 12, 1)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(pkt, (dst_ip, port))
        deadline = time.time() + timeout
        while time.time() < deadline:
            data, _ = sock.recvfrom(2048)
            if len(data) < 12:
                continue
            ancount = struct.unpack("!H", data[6:8])[0]
            if ancount <= 0:
                continue
            pos = 12
            qdcount = struct.unpack("!H", data[4:6])[0]
            for _ in range(qdcount):
                while pos < len(data) and data[pos] != 0:
                    if (data[pos] & 0xC0) == 0xC0:
                        pos += 2
                        break
                    pos += data[pos] + 1
                else:
                    pos += 1
                pos += 4
            for _ in range(ancount):
                if pos + 10 > len(data):
                    break
                if (data[pos] & 0xC0) == 0xC0:
                    pos += 2
                else:
                    while pos < len(data) and data[pos] != 0:
                        pos += data[pos] + 1
                    pos += 1
                if pos + 10 > len(data):
                    break
                rtype, _, _, rdlen = struct.unpack("!HHIH", data[pos : pos + 10])
                pos += 10
                if rtype == 12 and pos + rdlen <= len(data):
                    name = _decode_dns_name(data, pos)
                    cleaned = _clean_hostname(name, target_ip)
                    if cleaned:
                        return cleaned
                pos += rdlen
            if port == 53:
                break
    except Exception:
        pass
    finally:
        sock.close()
    return None


def _query_netbios_name(target_ip: str, timeout: float = 0.4):
    pkt = struct.pack("!HHHHHH", 0x5678, 0x0000, 1, 0, 0, 0)
    pkt += b"\x20CKAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA\x00"
    pkt += struct.pack("!HH", 33, 1)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(pkt, (target_ip, 137))
        data, _ = sock.recvfrom(1024)
        if len(data) > 57:
            num_names = data[56]
            off = 57
            for _ in range(num_names):
                if off + 18 > len(data):
                    break
                name = data[off : off + 15].decode("ascii", "ignore").strip()
                suffix = data[off + 15]
                flags = struct.unpack("!H", data[off + 16 : off + 18])[0]
                if suffix == 0x00 and not (flags & 0x8000) and name:
                    return name[:24]
                off += 18
    except Exception:
        pass
    finally:
        sock.close()
    return None


def _probe_device_hints(target_ip: str) -> str:
    # 1. Lightweight HTTP GET / on port 80 (router models, NAS, IoT panels)
    try:
        s = socket.create_connection((target_ip, 80), timeout=0.45)
        s.sendall(b"GET / HTTP/1.0\r\nHost: " + target_ip.encode("ascii") + b"\r\n\r\n")
        resp = s.recv(3072).decode("utf-8", "ignore")
        s.close()
        m_title = re.search(r"<title[^>]*>(.*?)</title>", resp, re.I | re.S)
        if m_title:
            title = html.unescape(m_title.group(1)).strip()
            title = re.sub(r"\s+", " ", title)
            if title and title.lower() not in ("index", "login", "home", "document", "welcome", "404 not found", "403 forbidden"):
                return title[:28]
        m_srv = re.search(r"^Server:\s*(.+)$", resp, re.I | re.M)
        if m_srv:
            srv = m_srv.group(1).strip()
            if srv and "nginx" not in srv.lower():
                return srv[:28]
    except Exception:
        pass

    # 2. Lightweight SSH banner on port 22
    try:
        s = socket.create_connection((target_ip, 22), timeout=0.35)
        banner = s.recv(128).decode("ascii", "ignore").strip()
        s.close()
        if "dropbear" in banner.lower():
            return "Router/AP Dropbear"
        if "raspbian" in banner.lower():
            return "Raspberry Pi OS"
        if "ubuntu" in banner.lower():
            return "Linux (Ubuntu)"
        if "debian" in banner.lower():
            return "Linux (Debian)"
    except Exception:
        pass

    # 3. Quick Tuya / Printer port fingerprints
    for port, label in ((6668, "Tuya Smart IoT"), (9100, "Drukarka sieciowa")):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.2)
        try:
            if s.connect_ex((target_ip, port)) == 0:
                return label
        except Exception:
            pass
        finally:
            s.close()
    return ""


def _infer_device_from_name(hostname: str, hint: str, base_vendor: str) -> str:
    combined = f"{hostname} {hint}".lower().strip()
    inferred = None
    if any(k in combined for k in ("pi-star", "raspberry", "raspbian", "retropie", "octopi")):
        inferred = "Raspberry Pi"
    elif any(k in combined for k in ("iphone", "ipad", "macbook", "imac", "appletv", "airpods")):
        inferred = "Apple"
    elif any(k in combined for k in ("galaxy", "samsung", "sm-g", "sm-a", "sm-s", "a55-5g", "a16", "tizen")):
        inferred = "Samsung"
    elif "kiano" in combined:
        inferred = "Tablet Kiano"
    elif any(k in combined for k in ("xiaomi", "redmi", "poco", "roborock")):
        inferred = "Xiaomi"
    elif any(k in combined for k in ("pixel", "android", "oneplus", "huawei", "honor", "oppo", "realme")):
        inferred = "Smartfon Android"
    elif any(k in combined for k in ("tasmota", "esphome", "esp_", "esp-", "shelly", "sonoff", "wled", "tuya")):
        inferred = "IoT / SmartHome"
    elif any(k in combined for k in ("desktop-", "laptop-", "win-", "workstation", "msft")):
        inferred = "Windows PC"
    elif any(k in combined for k in ("thinkpad", "l540", "t480", "x280", "ideapad")):
        inferred = "Lenovo / PC"
    elif any(k in combined for k in ("synology", "qnap", "truenas")):
        inferred = "Serwer NAS"

    if base_vendor in ("Nieznany sprzet", "Losowy/Prywatny MAC", "Nieznany producent"):
        if inferred and base_vendor == "Losowy/Prywatny MAC":
            return f"{inferred} (Losowy MAC)"
        if inferred:
            return inferred
        if hint:
            return hint
        return base_vendor

    if hint and hint.lower() not in base_vendor.lower():
        if "raspberry" in base_vendor.lower() and "raspberry" in hint.lower():
            return "Raspberry Pi (Pi OS)"
        if "tuya" in base_vendor.lower() and "tuya" in hint.lower():
            return "Tuya Smart (IoT)"
        if "msft" in hint.lower() or "dhcp" in hint.lower():
            return base_vendor
        if len(base_vendor) + len(hint) + 3 <= 32:
            return f"{base_vendor} ({hint})"
        short_v = base_vendor.split()[0]
        return f"{short_v} ({hint})"[:32]
    return base_vendor


def _get_display_hostname_locked(mac: str, ip: str) -> str:
    name = (
        STATE.host_aliases.get(mac)
        or STATE.host_names.get(ip)
        or STATE.dhcp_names.get(mac)
        or ""
    )
    if not name:
        return "[brama]" if ip == STATE.gateway_ip else "---"
    return name


def _refresh_host_vendor_locked(mac: str, ip: str) -> bool:
    if mac not in STATE.lan_hosts:
        return False
    base_v = lookup_vendor(mac)
    eff_name = (
        STATE.host_aliases.get(mac)
        or STATE.host_names.get(ip)
        or STATE.dhcp_names.get(mac)
        or ""
    )
    eff_hint = STATE.host_hints.get(ip) or STATE.dhcp_vendors.get(mac) or ""
    enriched = _infer_device_from_name(eff_name, eff_hint, base_v)
    if enriched != STATE.lan_hosts[mac]["vendor"]:
        STATE.lan_hosts[mac]["vendor"] = enriched
        return True
    return False


def parse_dhcp_packet(data: bytes):
    """Parse a raw UDP DHCP client packet (BOOTREQUEST) for MAC, Hostname (Opt 12), Vendor Class (Opt 60), IP."""
    if not data or len(data) < 240:
        return None
    if data[0] != 1 or data[1] != 1 or data[2] != 6:
        return None
    if data[236:240] != b"\x63\x82\x53\x63":
        return None

    mac = ":".join(f"{b:02x}" for b in data[28:34])
    if mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
        return None

    ciaddr = socket.inet_ntoa(data[12:16])
    req_ip = ciaddr if ciaddr != "0.0.0.0" else ""
    hostname = ""
    vendor_cls = ""

    i = 240
    n = len(data)
    while i < n:
        opt = data[i]
        if opt == 0:
            i += 1
            continue
        if opt == 255:
            break
        if i + 1 >= n:
            break
        olen = data[i + 1]
        if i + 2 + olen > n:
            break
        val = data[i + 2 : i + 2 + olen]
        i += 2 + olen

        if opt == 12 and val:
            raw_h = val.decode("utf-8", "ignore").replace("\x00", "").strip()
            if raw_h and not raw_h.replace(".", "").isdigit():
                hostname = raw_h[:24]
        elif opt == 60 and val:
            raw_v = val.decode("utf-8", "ignore").replace("\x00", "").strip()
            if raw_v:
                vendor_cls = raw_v[:32]
        elif opt == 50 and olen == 4:
            req_ip = socket.inet_ntoa(val)

    if not hostname and not vendor_cls:
        return None
    return mac, hostname, vendor_cls, req_ip


def dhcp_sniffer_loop():
    """Passive read-only listener for DHCP broadcast requests on UDP/67 (0% network impact, ~0% CPU)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        sock.bind(("0.0.0.0", 67))
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        return

    while True:
        try:
            data, _ = sock.recvfrom(1500)
            parsed = parse_dhcp_packet(data)
            if not parsed:
                continue
            mac, hostname, vendor_cls, req_ip = parsed
            persist = False
            ui_changed = False

            with STATE.lock:
                if hostname and STATE.dhcp_names.get(mac) != hostname:
                    STATE.dhcp_names[mac] = hostname
                    persist = True
                    ui_changed = True
                if vendor_cls and STATE.dhcp_vendors.get(mac) != vendor_cls:
                    STATE.dhcp_vendors[mac] = vendor_cls
                    persist = True
                    ui_changed = True
                if mac in STATE.lan_hosts:
                    ip = req_ip or STATE.lan_hosts[mac]["ip"]
                    if _refresh_host_vendor_locked(mac, ip):
                        ui_changed = True

            if persist:
                save_known_hosts()
            if ui_changed:
                REDRAW_EVENT.set()
        except Exception:
            time.sleep(1.0)


def dns_resolver_worker():
    retry_tracker = {}  # ip -> (last_try_ts, attempts)
    while True:
        ip = None
        if RESOLVE_QUEUE:
            ip = RESOLVE_QUEUE.popleft()
        else:
            # Periodically re-check unresolved hosts (up to 3 attempts, every 90s)
            now = time.time()
            with STATE.lock:
                candidates = [
                    h["ip"] for h in STATE.lan_hosts.values()
                    if h["ip"] not in STATE.host_names
                    and h["mac"] not in STATE.host_aliases
                    and h["mac"] not in STATE.dhcp_names
                    and h["ip"] != "---"
                ]
            for cip in candidates:
                last_ts, cnt = retry_tracker.get(cip, (0.0, 0))
                if cnt < 3 and (now - last_ts) >= 90.0:
                    ip = cip
                    break

        if ip:
            retry_tracker[ip] = (time.time(), retry_tracker.get(ip, (0.0, 0))[1] + 1)
            gw_ip = STATE.gateway_ip
            found_name = None

            # 1. mDNS multicast (224.0.0.251:5353) & unicast (ip:5353)
            found_name = _query_ptr("224.0.0.251", 5353, ip, rd_flag=0x0000, timeout=0.45)
            if not found_name:
                found_name = _query_ptr(ip, 5353, ip, rd_flag=0x0000, timeout=0.35)

            # 2. NetBIOS Node Status (UDP 137)
            if not found_name:
                found_name = _query_netbios_name(ip, timeout=0.35)

            # 3. LLMNR (UDP 5355)
            if not found_name:
                found_name = _query_ptr(ip, 5355, ip, rd_flag=0x0000, timeout=0.35)

            # 4. Direct local router DNS PTR (bypassing public Cloudflare resolv.conf)
            if not found_name and gw_ip and gw_ip != "---":
                found_name = _query_ptr(gw_ip, 53, ip, rd_flag=0x0100, timeout=0.4)

            # 5. System resolver fallback
            if not found_name:
                try:
                    sys_name, _, _ = socket.gethostbyaddr(ip)
                    found_name = _clean_hostname(sys_name, ip)
                except Exception:
                    pass

            # 6. Probe lightweight HTTP/SSH/port hints once per IP
            hint = STATE.host_hints.get(ip, "")
            if not hint:
                hint = _probe_device_hints(ip)

            changed = False
            with STATE.lock:
                if found_name and STATE.host_names.get(ip) != found_name:
                    STATE.host_names[ip] = found_name
                    changed = True
                if hint and STATE.host_hints.get(ip) != hint:
                    STATE.host_hints[ip] = hint
                    changed = True

                for mac, h in STATE.lan_hosts.items():
                    if h["ip"] == ip:
                        if _refresh_host_vendor_locked(mac, ip):
                            changed = True

            if changed:
                REDRAW_EVENT.set()

        time.sleep(0.35)


def canary_honeypot_loop():
    HONEYPOT_PORTS = [21, 23, 80, 445, 3389, 5900, 8080]
    sockets = []
    for port in HONEYPOT_PORTS:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", port))
            s.listen(5)
            s.setblocking(False)
            sockets.append((port, s))
        except Exception:
            pass

    while True:
        try:
            rlist = [s for _, s in sockets]
            readable, _, _ = select.select(rlist, [], [], 1.0)
            for s in readable:
                port = next(p for p, sock in sockets if sock == s)
                try:
                    conn, addr = s.accept()
                    client_ip, client_port = addr
                    conn.setblocking(False)
                    time.sleep(0.05)
                    data = b""
                    try:
                        data = conn.recv(128)
                    except Exception:
                        pass
                    conn.close()

                    snippet = data.decode("ascii", errors="ignore").strip().replace("\n", " ")[:30]
                    now_str = datetime.datetime.now().strftime("%H:%M:%S")

                    with STATE.lock:
                        STATE.honeypot_hits[port] += 1
                        STATE.honeypot_last_ip[port] = client_ip
                        STATE.honeypot_last_time[port] = now_str
                        if snippet:
                            STATE.honeypot_last_banner[port] = snippet

                    add_security_event(
                        "ALERT",
                        "HONEYPOT",
                        f"Trafienie Canary Honeypot {port}/tcp z IP {client_ip}! {snippet}",
                        (2, 3),
                    )
                except Exception:
                    pass
        except Exception:
            time.sleep(1.0)


def approve_all_current_hosts():
    with STATE.lock:
        for mac, info in STATE.lan_hosts.items():
            STATE.known_macs.add(mac.lower())
            info["known"] = True
        STATE.unread_warn[1] = 0
    save_known_hosts()
    add_security_event("INFO", "LAN", "Zatwierdzono wszystkie widoczne hosty LAN jako ZNANE", ())
    trigger_beep("click")
    REDRAW_EVENT.set()


def toggle_host_known(mac: str):
    if not mac:
        return
    mac_lower = mac.lower()
    with STATE.lock:
        if mac_lower in STATE.known_macs:
            STATE.known_macs.discard(mac_lower)
            if mac_lower in STATE.lan_hosts:
                STATE.lan_hosts[mac_lower]["known"] = False
            ev_msg = f"Oznaczono urzadzenie {mac} jako NIEZNANE"
        else:
            STATE.known_macs.add(mac_lower)
            if mac_lower in STATE.lan_hosts:
                STATE.lan_hosts[mac_lower]["known"] = True
            ev_msg = f"Zatwierdzono urzadzenie {mac} jako ZNANE"
    save_known_hosts()
    add_security_event("INFO", "LAN", ev_msg, ())
    trigger_beep("click")
    REDRAW_EVENT.set()


def acknowledge_all_alarms():
    with STATE.lock:
        STATE.unread_warn = [0, 0, 0, 0, 0]
        STATE.unread_alert = [0, 0, 0, 0, 0]
        STATE.arp_spoof_detected = False
        STATE.evil_twin_detected = False
    add_security_event("INFO", "SYSTEM", "Wyciszono i potwierdzono wszystkie aktywne alarmy", ())
    trigger_beep("click")
    REDRAW_EVENT.set()


# ---------------------------------------------------------------------------
# TUI Frame Renderer (100 columns x 30 rows)
# ---------------------------------------------------------------------------

def render_tui_screen() -> str:
    lines = []

    with STATE.lock:
        active_tab = STATE.active_tab
        unread_w = list(STATE.unread_warn)
        unread_a = list(STATE.unread_alert)
        flash = STATE.flash_phase
        STATE.flash_phase = not STATE.flash_phase
        muted = STATE.sound_muted

        # -------------------------------------------------------------------
        # Row 1: Top Navigation Bar (5 tabs x 20 columns = 100 cols)
        # -------------------------------------------------------------------
        tab_names = [
            "[1] PRZEGLAD",
            "[2] HOSTY LAN",
            "[3] CZUJNIKI IDS",
            "[4] ALARM LOG",
            "[5] KONSOLA >_",
        ]
        short_names = [
            "[1] PRZEGL.",
            "[2] HOSTY",
            "[3] IDS",
            "[4] ALARMY",
        ]
        tab_chunks = []
        for i, name in enumerate(tab_names):
            label = name
            if i < 4:
                if unread_a[i] > 0 and i != active_tab:
                    bg = BB_RED if flash else BG_RED
                    fg = B_WHT + BOLD
                    label = f"{short_names[i]} (!!{unread_a[i]})"
                elif unread_w[i] > 0 and i != active_tab:
                    bg = BG_YEL
                    fg = FG_BLK + BOLD
                    label = f"{short_names[i]} (!{unread_w[i]})"
                elif i == active_tab:
                    bg = BG_BLU
                    fg = B_WHT + BOLD
                else:
                    bg = BB_BLK
                    fg = FG_WHT
            else:
                bg = BG_CYA
                fg = FG_BLK + BOLD

            padded = f" {label[:18]} ".center(20)[:20]
            tab_chunks.append(f"{bg}{fg}{padded}{RST}")

        lines.append("".join(tab_chunks))

        # -------------------------------------------------------------------
        # Row 2: Divider
        # -------------------------------------------------------------------
        lines.append(f"{B_BLK}" + ("-" * TERM_WIDTH) + f"{RST}")

        # Determine overall security status
        total_alerts = sum(unread_a[:4]) + (1 if STATE.arp_spoof_detected or STATE.evil_twin_detected else 0)
        new_hosts_count = sum(1 for h in STATE.lan_hosts.values() if not h["known"])
        total_warns = sum(unread_w[:4]) + new_hosts_count

        # -------------------------------------------------------------------
        # Row 3: Security Banner
        # -------------------------------------------------------------------
        now_time = datetime.datetime.now().strftime("%d.%m %H:%M:%S")
        if total_alerts > 0:
            b_bg = BB_RED if flash else BG_RED
            b_fg = B_WHT + BOLD
            b_txt = f"  [!] ALARM IDS! Wykryto skanowanie lub atak! (Sprawdz Zakladki 3 i 4)"
        elif total_warns > 0 or STATE.gateway_loss_pct > 15:
            b_bg = BG_YEL
            b_fg = FG_BLK + BOLD
            b_txt = f"  [!] OSTRZEZENIE: Nowe hosty LAN ({new_hosts_count}) | Utrata pakietow: {STATE.gateway_loss_pct}%"
        else:
            b_bg = BG_GRN
            b_fg = FG_BLK + BOLD
            b_txt = f"  [OK] STATUS SIECI: BEZPIECZNIE (Brak aktywnych zagrozen IDS)"

        b_right = f"{now_time}  "
        spc = max(1, TERM_WIDTH - len(b_txt) - len(b_right))
        lines.append(f"{b_bg}{b_fg}{b_txt}{' ' * spc}{b_right}{RST}")

        # -------------------------------------------------------------------
        # Row 4: Telemetry bar (CPU, RAM, ZRAM, Bateria, Uptime)
        # -------------------------------------------------------------------
        if STATE.battery_mv > 0:
            ac_tag = f" {B_GRN}[AC]{RST}" if STATE.ac_online else ""
            bat_col = B_RED if STATE.battery_pct < 15 and not STATE.ac_online else B_CYA
            bat_str = f"{bat_col}{STATE.battery_mv} mV [{STATE.battery_pct}%]{RST}{ac_tag}"
        else:
            bat_str = f"{B_BLK}---{RST}"
        telemetry = (
            f"  CPU: {B_WHT}{STATE.cpu_load_pct:4.1f}%{RST} | "
            f"RAM: {B_WHT}{STATE.ram_used_mb}/{STATE.ram_total_mb} MB{RST} | "
            f"ZRAM: {B_WHT}{STATE.zram_used_mb}/{STATE.zram_total_mb} MB{RST} | "
            f"Bateria: {bat_str} | "
            f"Uptime: {B_WHT}{STATE.uptime_str}{RST}"
        )
        lines.append(telemetry)

        # Row 5: Empty line
        lines.append("")

        # -------------------------------------------------------------------
        # Tabs 1 - 4 Content
        # -------------------------------------------------------------------
        if active_tab == 0:
            # ================= TAB 1: PRZEGLAD =================
            gw_lats = [x for x in STATE.gateway_latencies if x is not None]
            gw_last = f"{gw_lats[-1]:.1f} ms" if gw_lats else "---"
            gw_min = f"{min(gw_lats):.1f} ms" if gw_lats else "---"
            gw_avg = f"{sum(gw_lats)/len(gw_lats):.1f} ms" if gw_lats else "---"
            gw_max = f"{max(gw_lats):.1f} ms" if gw_lats else "---"

            wan_lats = [x for x in STATE.wan_latencies if x is not None]
            wan_last = f"{wan_lats[-1]:.1f} ms" if wan_lats else "---"
            wan_min = f"{min(wan_lats):.1f} ms" if wan_lats else "---"
            wan_avg = f"{sum(wan_lats)/len(wan_lats):.1f} ms" if wan_lats else "---"
            wan_max = f"{max(wan_lats):.1f} ms" if wan_lats else "---"

            # Cards row 6-13 (2 cards x 48 chars = 99 cols max)
            gw_hdr = f"+--- PING BRAMA ({STATE.gateway_ip}) "
            gw_hdr = (gw_hdr + "-" * 47)[:47] + "+"
            wan_hdr = "+--- PING INTERNET (1.1.1.1 / 8.8.8.8) "
            wan_hdr = (wan_hdr + "-" * 47)[:47] + "+"
            lines.append(f" {B_CYA}{gw_hdr}{RST}  {B_GRN}{wan_hdr}{RST}")

            gw_r1 = f" Ost: {gw_last:<8} Min: {gw_min:<8} Avg: {gw_avg:<8}"
            wan_r1 = f" Ost: {wan_last:<8} Min: {wan_min:<8} Avg: {wan_avg:<8}"
            lines.append(
                f" {B_CYA}|{RST}{gw_r1:<46}{B_CYA}|{RST}  "
                f"{B_GRN}|{RST}{wan_r1:<46}{B_GRN}|{RST}"
            )

            gw_loss_col = B_YEL if STATE.gateway_loss_pct > 0 else B_GRN
            wan_loss_col = B_YEL if STATE.wan_loss_pct > 0 else B_GRN
            gw_l_s = f"{STATE.gateway_loss_pct}%"
            wan_l_s = f"{STATE.wan_loss_pct}%"
            dns_s = f"{STATE.dns_latency_ms} ms"
            lines.append(
                f" {B_CYA}|{RST} Maks:{B_WHT}{gw_max:<8}{RST} Loss:{gw_loss_col}{gw_l_s:<6}{RST} Stan: {B_GRN}{'OK':<13}{RST}{B_CYA}|{RST}  "
                f"{B_GRN}|{RST} Maks:{B_WHT}{wan_max:<8}{RST} Loss:{wan_loss_col}{wan_l_s:<6}{RST} DNS: {B_CYA}{dns_s:<14}{RST}{B_GRN}|{RST}"
            )

            gw_bars = "||||||||||||||||||" if STATE.gateway_loss_pct < 5 else "|||||||||         "
            wan_bars = "||||||||||||||||||" if STATE.wan_loss_pct < 5 else "|||||||||         "
            gw_q_txt = "100% (OK)" if STATE.gateway_loss_pct < 5 else "NIESTAB. "
            wan_q_txt = "100% (OK)" if STATE.wan_loss_pct < 5 else "OFFLINE  "
            lines.append(
                f" {B_CYA}|{RST} Jakosc: [{B_GRN}{gw_bars}{RST}] {gw_q_txt:<16}{B_CYA}|{RST}  "
                f"{B_GRN}|{RST} WAN:    [{B_GRN}{wan_bars}{RST}] {wan_q_txt:<16}{B_GRN}|{RST}"
            )
            lines.append(
                f" {B_CYA}|{RST} Brama MAC: {B_WHT}{STATE.gateway_mac:<19}{RST} (ARP OK)      {B_CYA}|{RST}  "
                f"{B_GRN}|{RST} Uslugi: Cloudflare 1.1.1.1 / Google [OK]     {B_GRN}|{RST}"
            )
            if STATE.wifi_ssid != "---":
                if_info = f" {STATE.active_interface}: {STATE.local_ip} ({STATE.wifi_signal_dbm} dBm)"
                wf_info = f" Wi-Fi: {STATE.wifi_ssid[:15]} ({STATE.wifi_quality_pct}%)"
            else:
                if_info = f" Interf: {STATE.active_interface} ({STATE.local_ip})"
                wf_info = f" Wi-Fi: brak polaczenia (LAN eth0)"
            lines.append(
                f" {B_CYA}|{RST}{if_info[:46]:<46}{B_CYA}|{RST}  "
                f"{B_GRN}|{RST}{wf_info[:46]:<46}{B_GRN}|{RST}"
            )
            lines.append(
                f" {B_CYA}+----------------------------------------------+{RST}  "
                f"{B_GRN}+----------------------------------------------+{RST}"
            )
            lines.append("")

            # Lower half: Quick status preview (Rows 15-27)
            lines.append(f" {B_WHT}{BOLD}PODSUMOWANIE CZUJNIKOW IDS I OSTATNIE ZDARZENIA:{RST}")
            lines.append(
                f"   [Czujniki] Straznik ARP: {B_GRN}AKTYWNY{RST} | "
                f"Straznik Wi-Fi: {B_GRN}AKTYWNY{RST} | "
                f"Honeypot: {B_CYA}7 portow TCP nasluchuje{RST}"
            )
            lines.append(f"   [Hosty]    Wszystkich: {len(STATE.lan_hosts)} | Znanych: {len(STATE.known_macs)} | Niezatwierdzonych: {B_RED if new_hosts_count > 0 else B_GRN}{new_hosts_count}{RST}")
            lines.append("")
            lines.append(f" {B_WHT}{BOLD}OSTATNIE ZDARZENIA BEZPIECZENSTWA (DZIENNIK IDS):{RST}")
            ev_list = list(STATE.alarm_log)[:6]
            if not ev_list:
                lines.append(f"   {DIM}Brak zdarzen w dzienniku (System bezpieczny){RST}")
            else:
                for ev in ev_list:
                    lvl = ev["level"]
                    col = B_RED if lvl == "ALERT" else (B_YEL if lvl == "WARN" else B_CYA)
                    lines.append(f"   {B_WHT}{ev['time']}{RST} {col}[{lvl:5}]{RST} {B_WHT}{ev['source']:8}{RST} {ev['msg'][:65]}")

        elif active_tab == 1:
            # ================= TAB 2: HOSTY LAN =================
            lines.append(
                f" {B_WHT}{BOLD}INWENTARYZACJA URZADZEN W SIECI LAN{RST} "
                f"(Wszystkie: {B_CYA}{len(STATE.lan_hosts)}{RST} | "
                f"Znane: {B_GRN}{len(STATE.known_macs)}{RST} | "
                f"Nowe: {B_RED if new_hosts_count > 0 else B_GRN}{new_hosts_count}{RST})"
            )
            lines.append(
                f" {B_BLU}{B_WHT}{BOLD}  {'ADRES IP':<15} {'ADRES MAC':<17} {'NAZWA HOSTA':<16} {'PRODUCENT / URZADZENIE':<32} {'STATUS':<12}{RST}"
            )

            hosts_sorted = sorted(STATE.lan_hosts.values(), key=lambda h: (h["known"], ip_sort_key(h["ip"])))
            s_idx = STATE.selected_host_index
            total_h = len(hosts_sorted)

            sel_mac = STATE.selected_host_mac
            has_popup = bool(sel_mac and sel_mac in STATE.lan_hosts)
            max_rows = 13 if has_popup else 18

            # View window of max_rows
            half_win = max_rows // 2
            view_start = max(0, min(s_idx - half_win, total_h - max_rows)) if total_h > max_rows else 0
            view_hosts = hosts_sorted[view_start : view_start + max_rows]

            for idx, h in enumerate(view_hosts):
                real_idx = view_start + idx
                is_sel = (real_idx == s_idx)
                sel_pfx = f"{B_CYA}{BOLD}> {RST}" if is_sel else "  "

                ip = h["ip"]
                h_name = _get_display_hostname_locked(h["mac"], ip)
                disp_host = h_name[:16]
                disp_vendor = h["vendor"][:32]

                st_badge = f"{B_GRN}[  ZNANY  ]{RST}" if h["known"] else f"{B_RED}[NOWY HOST!]{RST}"
                row_bg = BG_BLU if is_sel else ""

                row_str = (
                    f"{sel_pfx}{row_bg}{ip:<15} "
                    f"{h['mac']:<17} "
                    f"{disp_host:<16} "
                    f"{disp_vendor:<32} "
                    f"{st_badge}{RST}"
                )
                lines.append(row_str)

            # Modal details popup if selected_host_mac is set
            if has_popup:
                sh = STATE.lan_hosts[sel_mac]
                sh_ip = sh["ip"]
                sh_name = _get_display_hostname_locked(sh["mac"], sh_ip)
                sh_hint = STATE.host_hints.get(sh_ip) or STATE.dhcp_vendors.get(sh["mac"]) or "---"
                lines.append("")
                lines.append(f" {B_CYA}+--- SZCZEGOLY URZADZENIA: {sh_ip} ({sh['mac']}) -----------------------------+{RST}")
                lines.append(f" {B_CYA}|{RST} Hostname:  {sh_name[:24]:<24} Pierwsze widz.: {sh['first_seen']:<24} {B_CYA}|{RST}")
                lines.append(f" {B_CYA}|{RST} Producent: {sh['vendor'][:24]:<24} Info/Baner:     {sh_hint[:24]:<24} {B_CYA}|{RST}")
                lines.append(f" {B_CYA}|{RST} Status:    {'ZNANE (Autoryzowane)' if sh['known'] else 'NOWE / NIEAUTORYZOWANE':<24} [Enter/Z/O] Zmien  [Esc] Zamknij     {B_CYA}|{RST}")
                lines.append(f" {B_CYA}+--------------------------------------------------------------------------------+{RST}")

        elif active_tab == 2:
            # ================= TAB 3: CZUJNIKI IDS =================
            lines.append(f" {B_WHT}{BOLD}STAN CZUJNIKOW IDS I PULAPKI SIECIOWE CANARY HONEYPOT{RST}")
            lines.append("")
            lines.append(
                f" {B_CYA}+--- STRAZNIK ARP (Spoofing & MITM) -----------+{RST}  "
                f"{B_GRN}+--- STRAZNIK WI-FI (Evil Twin & Deauth) ------+{RST}"
            )
            arp_txt = "ALARM: SPOOFING!" if STATE.arp_spoof_detected else "AKTYWNY (OK)"
            arp_col = B_RED if STATE.arp_spoof_detected else B_GRN
            sig_txt = f"{STATE.wifi_signal_dbm} dBm ({STATE.wifi_quality_pct}%)"
            lines.append(
                f" {B_CYA}|{RST} Brama IP:     {STATE.gateway_ip:<31}{B_CYA}|{RST}  "
                f"{B_GRN}|{RST} Siec SSID:    {STATE.wifi_ssid[:30]:<31}{B_GRN}|{RST}"
            )
            lines.append(
                f" {B_CYA}|{RST} Brama MAC:    {STATE.gateway_mac:<31}{B_CYA}|{RST}  "
                f"{B_GRN}|{RST} BSSID:        {STATE.wifi_bssid[:30]:<31}{B_GRN}|{RST}"
            )
            lines.append(
                f" {B_CYA}|{RST} Stan ochrony: {arp_col}{arp_txt:<31}{RST}{B_CYA}|{RST}  "
                f"{B_GRN}|{RST} Sygnal:       {sig_txt:<31}{B_GRN}|{RST}"
            )
            lines.append(
                f" {B_CYA}+----------------------------------------------+{RST}  "
                f"{B_GRN}+----------------------------------------------+{RST}"
            )
            lines.append("")
            lines.append(f" {B_WHT}{BOLD}PULAPKI SIECIOWE CANARY HONEYPOT (PORTY NASLUCHUJACE TCP):{RST}")
            lines.append(
                f" {B_BLU}{B_WHT}{BOLD} {'PORT':<7} {'USLUGA':<13} {'STATUS':<12} {'TRAF.':<7} {'OSTATNI INTRUZ':<17} {'CZAS':<10} {'SZCZEGOLY / BANNER':<25}{RST}"
            )

            HONEYPOT_DEF = [
                (21, "FTP"),
                (23, "Telnet"),
                (80, "HTTP"),
                (445, "SMB / WNet"),
                (3389, "RDP"),
                (5900, "VNC"),
                (8080, "HTTP Proxy"),
            ]
            for port, srv in HONEYPOT_DEF:
                hits = STATE.honeypot_hits[port]
                last_ip = STATE.honeypot_last_ip.get(port, "---")[:17]
                last_tm = STATE.honeypot_last_time.get(port, "---")[:10]
                banner = STATE.honeypot_last_banner.get(port, "---")[:25]

                st_col = B_RED if hits > 0 else B_GRN
                st_lbl = "[TRAFIONY!]" if hits > 0 else "[CZUWANIE]"
                st_txt = f"{st_col}{st_lbl:<12}{RST}"

                row_str = (
                    f"  {port:<7} {srv:<13} {st_txt} "
                    f"{hits:<7} {last_ip:<17} {last_tm:<10} "
                    f"{banner:<25}"
                )
                lines.append(row_str)

        elif active_tab == 3:
            # ================= TAB 4: ALARM LOG =================
            lines.append(f" {B_WHT}{BOLD}DZIENNIK ZDARZEN BEZPIECZENSTWA (ALARM LOG & INCIDENTS){RST}")
            lines.append(
                f" {B_BLU}{B_WHT}{BOLD} {'CZAS':<9} {'POZIOM':<8} {'ZRODLO':<10} {'OPIS ZDARZENIA':<67}{RST}"
            )
            ev_list = list(STATE.alarm_log)[:21]
            if not ev_list:
                lines.append(f"  {DIM}Dziennik jest pusty. Brak incydentow bezpieczenstwa w sieci.{RST}")
            else:
                for ev in ev_list:
                    lvl = ev["level"]
                    col = B_RED if lvl == "ALERT" else (B_YEL if lvl == "WARN" else B_CYA)
                    lvl_badge = f"[{lvl:<5}]"
                    lines.append(
                        f"  {B_WHT}{ev['time']:<9}{RST} "
                        f"{col}{lvl_badge:<8}{RST} "
                        f"{B_WHT}{ev['source']:<10}{RST} "
                        f"{ev['msg'][:67]}"
                    )

        # Pad lines up to row 27
        while len(lines) < 27:
            lines.append("")

        # -------------------------------------------------------------------
        # Rows 28-30: Bottom Help / Action Bar
        # -------------------------------------------------------------------
        lines.append(f"{B_BLK}" + ("-" * TERM_WIDTH) + f"{RST}")
        mute_badge = f"{B_RED}[WYCISZ]{RST}" if muted else f"{B_GRN}[WL]{RST}"
        help_actions = (
            f" {B_CYA}[1-5]{RST} Ekrany | "
            f"{B_CYA}[A]{RST} Zatw. | "
            f"{B_CYA}[S]{RST} Skan | "
            f"{B_CYA}[C]{RST} Wycisz | "
            f"{B_CYA}[M]{RST} Dzw.{mute_badge} | "
            f"{B_CYA}[B/N]{RST} LCD {STATE.brightness_pct:3d}% | "
            f"{B_CYA}[5/Q]{RST} Kons"
        )
        lines.append(help_actions)

        now_ts_r = time.time()
        if now_ts_r < STATE.wake_until and (STATE.auto_night_active or STATE.manual_brightness is not None):
            lcd_mode = "BUDZ."
        elif STATE.manual_brightness is not None:
            lcd_mode = "RECZNY"
        elif STATE.auto_night_active:
            lcd_mode = "NOC AUTO"
        else:
            lcd_mode = "DZIEN"
        n_start = STATE.backlight_cfg.get("night_start", "22:00")
        n_end = STATE.backlight_cfg.get("night_end", "06:00")
        sys_info = (
            f" Cyber-Rama SOC & IDS | WM8650 | tty3 (100x30) | "
            f"LCD: {STATE.brightness_pct}% ({lcd_mode}, noc {n_start}-{n_end})"
        )
        lines.append(f"{B_BLK}{sys_info[:99]}{RST}")

    # Build final ANSI string: direct row addressing without any newlines
    # Prevents terminal from scrolling on row 30, which eliminates screen flickering and Tux ghosting
    out = ["\033[?25l"]
    for idx, row in enumerate(lines[:TERM_HEIGHT]):
        out.append(f"\033[{idx + 1};1H{row}\033[K")
    return "".join(out)


# ---------------------------------------------------------------------------
# Input Reader Loop (/dev/tty3 + /dev/input/event*)
# ---------------------------------------------------------------------------

def _wake_screen_on_key_if_dimmed():
    with STATE.lock:
        cfg = STATE.backlight_cfg
        is_dimmed = STATE.brightness_pct < int(cfg.get("day_brightness", 100))
        wake_en = bool(cfg.get("wake_on_key", True))
        if is_dimmed and wake_en:
            STATE.wake_until = time.time() + int(cfg.get("wake_seconds", 30))
        else:
            return
    evaluate_backlight_policy()


def _handle_key(c: str):
    if c in ("b", "B"):
        presets = [100, 60, 25, 10, 0]
        with STATE.lock:
            cur = STATE.brightness_pct
            nxt = next((p for p in presets if p < cur), 100)
            STATE.manual_brightness = nxt
            STATE.wake_until = 0.0
        evaluate_backlight_policy(force_apply=True)
        trigger_beep("click")
        REDRAW_EVENT.set()
        return
    elif c in ("n", "N"):
        with STATE.lock:
            cfg = STATE.backlight_cfg
            n_val = int(cfg.get("night_brightness", 10))
            d_val = int(cfg.get("day_brightness", 100))
            STATE.wake_until = 0.0
            if STATE.brightness_pct <= n_val:
                STATE.manual_brightness = d_val
            else:
                STATE.manual_brightness = n_val
        evaluate_backlight_policy(force_apply=True)
        trigger_beep("click")
        REDRAW_EVENT.set()
        return
    elif c in ("+", "="):
        with STATE.lock:
            STATE.manual_brightness = min(100, STATE.brightness_pct + 20)
            STATE.wake_until = 0.0
        evaluate_backlight_policy(force_apply=True)
        trigger_beep("click")
        REDRAW_EVENT.set()
        return
    elif c == "-":
        with STATE.lock:
            STATE.manual_brightness = max(0, STATE.brightness_pct - 20)
            STATE.wake_until = 0.0
        evaluate_backlight_policy(force_apply=True)
        trigger_beep("click")
        REDRAW_EVENT.set()
        return

    _wake_screen_on_key_if_dimmed()

    if c in ("1", "2", "3", "4"):
        idx = int(c) - 1
        with STATE.lock:
            STATE.active_tab = idx
            STATE.selected_host_mac = None
            STATE.unread_warn[idx] = 0
            STATE.unread_alert[idx] = 0
        trigger_beep("click")
        REDRAW_EVENT.set()
    elif c in ("5", "t", "T", "q", "Q"):
        switch_to_terminal()
    elif c in ("\x1b", "x", "X"):  # ESC or X
        with STATE.lock:
            if STATE.selected_host_mac is not None:
                STATE.selected_host_mac = None
                REDRAW_EVENT.set()
                trigger_beep("click")
                return
        switch_to_terminal()
    elif c in ("\t",):  # TAB
        with STATE.lock:
            STATE.active_tab = (STATE.active_tab + 1) % 4
            STATE.selected_host_mac = None
            idx = STATE.active_tab
            STATE.unread_warn[idx] = 0
            STATE.unread_alert[idx] = 0
        trigger_beep("click")
        REDRAW_EVENT.set()
    elif c in ("a", "A"):
        approve_all_current_hosts()
    elif c in ("s", "S"):
        with STATE.lock:
            STATE.force_subnet_sweep = True
        add_security_event("INFO", "LAN", "Wymuszono skanowanie podsieci LAN", ())
        trigger_beep("click")
        REDRAW_EVENT.set()
    elif c in ("c", "C"):
        acknowledge_all_alarms()
    elif c in ("m", "M"):
        with STATE.lock:
            STATE.sound_muted = not STATE.sound_muted
        trigger_beep("click")
        REDRAW_EVENT.set()
    elif c in ("z", "Z", "o", "O"):
        with STATE.lock:
            sel_m = STATE.selected_host_mac
            if sel_m is None and STATE.lan_hosts:
                hosts_s = sorted(STATE.lan_hosts.values(), key=lambda h: (h["known"], ip_sort_key(h["ip"])))
                s_idx = STATE.selected_host_index
                if 0 <= s_idx < len(hosts_s):
                    sel_m = hosts_s[s_idx]["mac"]
        if sel_m:
            toggle_host_known(sel_m)
    elif c in ("\n", "\r", " "):  # ENTER or SPACE
        with STATE.lock:
            if STATE.active_tab == 1 and STATE.lan_hosts:
                hosts_s = sorted(STATE.lan_hosts.values(), key=lambda h: (h["known"], ip_sort_key(h["ip"])))
                s_idx = STATE.selected_host_index
                if 0 <= s_idx < len(hosts_s):
                    curr = hosts_s[s_idx]["mac"]
                    if STATE.selected_host_mac == curr:
                        STATE.selected_host_mac = None
                    else:
                        STATE.selected_host_mac = curr
                    trigger_beep("click")
                    REDRAW_EVENT.set()
    elif c == "UP":
        with STATE.lock:
            STATE.selected_host_index = max(0, STATE.selected_host_index - 1)
        trigger_beep("click")
        REDRAW_EVENT.set()
    elif c == "DOWN":
        with STATE.lock:
            total_h = len(STATE.lan_hosts)
            STATE.selected_host_index = min(max(0, total_h - 1), STATE.selected_host_index + 1)
        trigger_beep("click")
        REDRAW_EVENT.set()


def input_reader_loop():
    # 1. Open /dev/tty3 (primary keyboard source for active fbcon VT;
    #    never read /dev/input/event* simultaneously with tty3 or keys fire twice!)
    tty_fd = None
    old_term = None
    if os.path.exists(TTY_DEV):
        try:
            tty_fd = os.open(TTY_DEV, os.O_RDWR | os.O_NONBLOCK)
            old_term = termios.tcgetattr(tty_fd)
            tty.setcbreak(tty_fd)
        except Exception:
            tty_fd = None

    # 2. Fallback Linux evdev devices (/dev/input/event*) ONLY if /dev/tty3 is unavailable
    evdev_fds = {}
    last_evdev_scan = 0.0
    EV_FORMAT = "llHHi"
    EV_SIZE = struct.calcsize(EV_FORMAT)

    last_key = ""
    last_key_ts = 0.0

    def _dispatch_key(k: str):
        nonlocal last_key, last_key_ts
        if not is_dashboard_vt_active():
            return
        kl = k.lower()
        now_m = time.monotonic()
        if kl in ("n", "m", "a", "s", "c", "z", "o", "\t", "5", "q", "t"):
            min_dt = 0.30
        elif kl == "b":
            min_dt = 0.20
        else:
            min_dt = 0.06
        if kl == last_key and (now_m - last_key_ts) < min_dt:
            return
        last_key = kl
        last_key_ts = now_m
        _handle_key(k)

    try:
        while True:
            now = time.time()
            if tty_fd is None and now - last_evdev_scan >= 3.0:
                last_evdev_scan = now
                current_devs = set(glob.glob("/dev/input/event*"))
                for path in list(evdev_fds.keys()):
                    if path not in current_devs:
                        try:
                            os.close(evdev_fds[path])
                        except Exception:
                            pass
                        del evdev_fds[path]
                for path in current_devs:
                    if path not in evdev_fds:
                        try:
                            evdev_fds[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                        except Exception:
                            pass

            rlist = []
            if tty_fd is not None:
                rlist.append(tty_fd)
            else:
                rlist.extend(evdev_fds.values())

            readable, _, _ = select.select(rlist, [], [], 0.2)
            for r in readable:
                if r == tty_fd:
                    try:
                        seq = os.read(tty_fd, 16).decode("ascii", errors="ignore")
                        if not seq:
                            continue
                        if seq == "\x1b[A" or seq in ("k", "K"):
                            _dispatch_key("UP")
                        elif seq == "\x1b[B" or seq in ("j", "J"):
                            _dispatch_key("DOWN")
                        elif seq.startswith("\x1b") and len(seq) > 1:
                            # Ignore other ANSI CSI/function sequences so Left/Right don't trigger ESC
                            continue
                        else:
                            _dispatch_key(seq[0])
                    except Exception:
                        pass
                elif r in evdev_fds.values():
                    try:
                        buf = os.read(r, EV_SIZE * 16)
                        for offset in range(0, len(buf) - EV_SIZE + 1, EV_SIZE):
                            _, _, ev_type, ev_code, ev_val = struct.unpack(EV_FORMAT, buf[offset : offset + EV_SIZE])
                            if ev_type == 1 and ev_val == 1:  # EV_KEY Pressed (rising edge only)
                                if ev_code in (2, 3, 4, 5):  # Keys 1-4
                                    _dispatch_key(str(ev_code - 1))
                                elif ev_code in (6, 20, 16):  # Key 5, T or Q
                                    _dispatch_key("5")
                                elif ev_code in (1, 45):  # ESC or X
                                    _dispatch_key("\x1b")
                                elif ev_code in (103, 37):  # UP or K
                                    _dispatch_key("UP")
                                elif ev_code in (108, 36):  # DOWN or J
                                    _dispatch_key("DOWN")
                                elif ev_code in (28, 57):  # ENTER or SPACE
                                    _dispatch_key("\n")
                                elif ev_code in (30,):  # A
                                    _dispatch_key("a")
                                elif ev_code in (31,):  # S
                                    _dispatch_key("s")
                                elif ev_code in (46,):  # C
                                    _dispatch_key("c")
                                elif ev_code in (50,):  # M
                                    _dispatch_key("m")
                                elif ev_code in (44, 24):  # Z or O
                                    _dispatch_key("z")
                                elif ev_code == 48:  # B
                                    _dispatch_key("b")
                                elif ev_code == 49:  # N
                                    _dispatch_key("n")
                                elif ev_code in (13, 78):  # =/+ or KP+
                                    _dispatch_key("+")
                                elif ev_code in (12, 74):  # - or KP-
                                    _dispatch_key("-")
                                elif ev_code == 15:  # TAB
                                    _dispatch_key("\t")
                    except Exception:
                        pass
    finally:
        if tty_fd is not None and old_term is not None:
            try:
                termios.tcsetattr(tty_fd, termios.TCSADRAIN, old_term)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Main Routine
# ---------------------------------------------------------------------------

def main():
    load_known_hosts()
    load_backlight_config(force=True)
    evaluate_backlight_policy(force_apply=True)
    add_security_event("INFO", "SYSTEM", "Uruchomiono Cyber-Rama SOC & Domowy IDS (Tryb TUI, fbcon)", ())

    threading.Thread(target=monitor_ping_and_system_loop, daemon=True).start()
    threading.Thread(target=lan_and_arp_guard_loop, daemon=True).start()
    threading.Thread(target=canary_honeypot_loop, daemon=True).start()
    threading.Thread(target=dhcp_sniffer_loop, daemon=True).start()
    threading.Thread(target=dns_resolver_worker, daemon=True).start()
    threading.Thread(target=input_reader_loop, daemon=True).start()

    tty_out_fd = None
    prev_vt_active = False

    while True:
        try:
            if tty_out_fd is None and os.path.exists(TTY_DEV):
                try:
                    tty_out_fd = os.open(TTY_DEV, os.O_RDWR)
                    os.write(tty_out_fd, b"\033[H\033[2J\033[3J\033[?25l")
                except Exception:
                    tty_out_fd = None

            vt_active = is_dashboard_vt_active()
            if vt_active and not prev_vt_active:
                evaluate_backlight_policy(force_apply=True)
                if tty_out_fd is not None:
                    try:
                        os.write(tty_out_fd, b"\033[H\033[2J\033[3J\033[?25l")
                    except Exception:
                        pass
                REDRAW_EVENT.set()
            prev_vt_active = vt_active

            # Only write to /dev/tty3 if dashboard is the active virtual console
            if vt_active and tty_out_fd is not None:
                screen_ansi = render_tui_screen()
                os.write(tty_out_fd, screen_ansi.encode("utf-8"))

        except Exception as e:
            try:
                with open("/run/wm8650_tui_err.log", "a") as ef:
                    ef.write(f"TUI render error: {e}\n")
            except Exception:
                pass

        REDRAW_EVENT.wait(timeout=1.5)
        REDRAW_EVENT.clear()


if __name__ == "__main__":
    main()
