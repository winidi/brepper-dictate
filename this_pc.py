"""What this computer can do, so that the set-up chooses and the person does
not have to: the speech recognition that fits, whether the graphics card can
carry a language model, and whether the microphone can be used.

Everything is read from what Windows has written down. The graphics card does
nothing for it, and the microphone is not opened."""
import os
import subprocess
import sys

import core
from i18n import tr

DISPLAY_CLASS = "{4d36e968-e325-11ce-bfc1-08002be10318}"
CLASSES = "SYSTEM\\CurrentControlSet\\Control\\Class"
MIC_RIGHTS = "Software\\Microsoft\\Windows\\CurrentVersion\\CapabilityAccessManager\\ConsentStore\\microphone"
FEW_CORES = 4                   # with so many or fewer, English alone gets the small, quick recognition
# What a language model needs on the card, from the measurements in docs/do-it.md: (GB, model). Below the last one a small
# model managed 4 of 43 tasks: that is no help, so none is offered.
CARRIES = ((9.8, "gemma4-12b-q4"), (7.5, "gemma4-e4b-q4"))
CUDA_FROM = 580                 # the NVIDIA driver the llama.cpp build wants; an older one works through Vulkan

# The microphone.
OK, NONE, BLOCKED, MUTED = "ok", "none", "blocked", "muted"


def _value(root, path, name):
    import winreg
    try:
        with winreg.OpenKey(root, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


# --- the graphics card ----------------------------------------------------------------------------------------------

def _present_cards() -> list:
    """The device ids of the graphics cards that are in the computer now: the registry remembers earlier ones too."""
    import ctypes
    cfg, size, flags = ctypes.WinDLL("cfgmgr32"), ctypes.c_ulong(), 0x200 | 0x100      # of this class, present
    if cfg.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), DISPLAY_CLASS, flags) or not size.value:
        return []
    buf = ctypes.create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_ID_ListW(DISPLAY_CLASS, buf, size, flags):
        return []
    return [x for x in buf[:].split("\0") if x]


def graphics() -> tuple:
    """(name, memory in GB, driver version) of the card with the most memory of its own; ("", 0.0, "") when it cannot be told."""
    best = ("", 0.0, "")
    try:
        if sys.platform == "win32":
            import winreg
            for device in _present_cards():
                driver = _value(winreg.HKEY_LOCAL_MACHINE, f"SYSTEM\\CurrentControlSet\\Enum\\{device}", "Driver")
                key = f"{CLASSES}\\{driver}"
                memory = _value(winreg.HKEY_LOCAL_MACHINE, key, "HardwareInformation.qwMemorySize") if driver else None
                if isinstance(memory, bytes):
                    memory = int.from_bytes(memory[:8], "little")
                if memory and memory / 1e9 > best[1]:
                    best = (str(_value(winreg.HKEY_LOCAL_MACHINE, key, "DriverDesc") or ""), memory / 1e9,
                            str(_value(winreg.HKEY_LOCAL_MACHINE, key, "DriverVersion") or ""))
        elif sys.platform.startswith("linux"):
            out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5).stdout
            for line in out.splitlines():
                name, mib, driver = (x.strip() for x in line.split(","))
                if int(mib) * 1.048576 / 1000 > best[1]:
                    best = (name, int(mib) * 1.048576 / 1000, driver)
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError) as e:
        core.log.info("graphics card: %s", e)
    return best


def nvidia_driver(name, version) -> int:
    """The number NVIDIA gives the driver (596), from the one Windows does (32.0.15.9636); 0: not an NVIDIA card."""
    if "nvidia" not in name.lower():
        return 0
    digits = version.replace(".", "") if version.count(".") == 3 else version.split(".")[0] + "00"
    return int(digits[-5:-2] or 0) if digits.isdigit() else 0


def text_model(card=None) -> tuple:
    """(model, where it runs) of the language model Brepper itself can run well here (polish.py), or ("", "")."""
    name, gb, version = card or graphics()
    model = next((m for need, m in CARRIES if gb >= need), "")
    return (model, "cuda" if nvidia_driver(name, version) >= CUDA_FROM else "vulkan") if model else ("", "")


# --- the speech recognition ------------------------------------------------------------------------------------------

def speech_model(language="", tongue="", cores=0) -> str:
    """The one to load for this person and computer: the German one, the small English one where it would be slow, else the
    one for 25 languages."""
    import i18n
    import local_stt
    if (language or i18n.language()) == "de":
        return local_stt.DEFAULT_MODEL
    if (tongue or system_tongue()) == "en" and (cores or os.cpu_count() or 8) <= FEW_CORES:
        return "parakeet-tdt-110m-en"
    return local_stt.MULTILINGUAL_MODEL


# What Parakeet v3 was trained with.
UNDERSTOOD = set("bg hr cs da nl en et fi fr de el hu it lv lt mt pl pt ro ru sk sl es sv uk".split())


def system_tongue() -> str:
    """The two letters of the language this computer is set to, "" when it does not say."""
    from PyQt6.QtCore import QLocale
    names = QLocale.system().uiLanguages()
    return names[0][:2].lower() if names else ""


# --- the microphone ----------------------------------------------------------------------------------------------------

def microphone() -> str:
    """OK, or why nothing would be heard: NONE (there is none), BLOCKED (Windows does not let programs use it), MUTED.
    What cannot be told is OK: the recording itself will say."""
    if sys.platform != "win32":
        return OK
    import winreg
    asked = ((winreg.HKEY_LOCAL_MACHINE, MIC_RIGHTS), (winreg.HKEY_CURRENT_USER, MIC_RIGHTS), (winreg.HKEY_CURRENT_USER, MIC_RIGHTS + "\\NonPackaged"))
    if any(_value(root, path, "Value") == "Deny" for root, path in asked):
        return BLOCKED
    try:
        loud = _microphone_volume()
    except OSError as e:
        return NONE if "0x80070490" in str(e) else OK           # "element not found": no device to record with
    except Exception as e:  # noqa: BLE001
        core.log.info("microphone: %s", e)
        return OK
    return MUTED if loud <= 0 else OK


def _microphone_volume() -> int:
    """How loud the microphone in use is set, in percent; 0: muted. OSError 0x80070490 when there is none."""
    import ctypes

    import pc_windows
    with pc_windows.Com() as com:
        devices = com.create("{BCDE0395-E52F-467C-8E3D-C4579291692E}", "{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        device = com.obj(devices, 4, (ctypes.c_int, 1), (ctypes.c_int, 0))           # GetDefaultAudioEndpoint: recording
        iid = com.guid("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        volume = com.obj(device, 3, (ctypes.c_void_p, ctypes.addressof(iid)), (ctypes.c_uint32, 23), (ctypes.c_void_p, None))
        if com.value(volume, 15, ctypes.c_int):                                       # GetMute
            return 0
        return round(com.value(volume, 9, ctypes.c_float) * 100)


def microphone_trouble(state) -> str:
    """What is wrong with it, for the person; "" when nothing is."""
    return {
        NONE: tr("This computer has no microphone. Plug one in, or a headset."),
        BLOCKED: tr("Windows does not let Brepper use the microphone. Switch on “Microphone access” and, further down, "
                    "“Let desktop apps access your microphone”."),
        MUTED: tr("The microphone is muted. Turn it up in the sound settings, or press the microphone key on the keyboard."),
    }.get(state, "")


def open_microphone_settings(state) -> None:
    if sys.platform == "win32":
        os.startfile("ms-settings:privacy-microphone" if state == BLOCKED else "ms-settings:sound")
