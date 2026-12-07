import tkinter as tk
from tkinter import ttk, colorchooser
import serial
import serial.tools.list_ports
import threading
import time
import json
import os
import re
import math
import colorsys
import datetime
import pyaudio
import vosk

try:
    import pystray
    from PIL import Image, ImageDraw
    TRAY_AVAILABLE = True
except ImportError:
    TRAY_AVAILABLE = False

try:
    import keyboard
    HOTKEY_AVAILABLE = True
except ImportError:
    HOTKEY_AVAILABLE = False

CONFIG_FILE = "led_hub_config.json"
VOSK_MODEL_PATH = "vosk-model-small-ru-0.22"

# Принудительно задать порт можно переменной окружения LED_HUB_PORT (например, COM5).
FORCED_PORT = os.environ.get("LED_HUB_PORT", "").strip() or None

# Скорости перебираются от максимальной к минимальной. Используется первая,
# на которой плата отвечает на команду "status" строкой [STATUS].
# Для нативного USB ESP32-S3 скорость виртуальная, для USB-UART моста — реальная.
BAUD_CANDIDATES = (2000000, 1500000, 921600, 460800, 230400, 115200, 57600)
PROBE_TIMEOUT = 1.2
DETECT_COOLDOWN = 10.0
STATUS_MARKER = "[STATUS]"
READY_MARKER = "[READY]"

# Скорость, до которой приложение поднимает канал после подключения.
# Прошивка подтверждает команду baud и сохраняет её в NVS.
NEGOTIATED_BAUD = 921600
BAUD_ACK_TIMEOUT = 1.5

# Файл диагностики: распознанная речь, разобранные команды и то, что ушло на плату.
# Помогает сравнить "что услышала модель" с "что получила плата".
DEBUG_LOG_FILE = "led_hub_debug.log"
DEBUG_LOG_MAX_BYTES = 2_000_000
_debug_lock = threading.Lock()


def debug_log(category, message):
    try:
        with _debug_lock:
            if os.path.exists(DEBUG_LOG_FILE) and os.path.getsize(DEBUG_LOG_FILE) > DEBUG_LOG_MAX_BYTES:
                os.replace(DEBUG_LOG_FILE, DEBUG_LOG_FILE + ".prev")
            stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(DEBUG_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{stamp} [{category}] {message}\n")
    except Exception:
        pass


def reset_debug_log():
    try:
        if os.path.exists(DEBUG_LOG_FILE):
            os.replace(DEBUG_LOG_FILE, DEBUG_LOG_FILE + ".prev")
    except Exception:
        pass


# USB VID, которые встречаются у ESP32-S3 и популярных USB-UART мостов.
KNOWN_VIDS = {0x303A, 0x1A86, 0x10C4, 0x0403}

# MAC-адреса BLE-лент LEDnetWF (совпадают с прошивкой firmware/led_hub/led_hub.ino).
STRIP_MACS = [
    "e4:98:bb:79:65:17",  # Лента #1
    "e4:98:bb:3d:af:aa",  # Лента #2
]

# ================= КЛАСС ДЛЯ ГОЛОСОВОГО ПОТОКА =================
class VoiceWorker(threading.Thread):
    def __init__(self, app_instance):
        super().__init__()
        self.app = app_instance
        self.daemon = True
        self._running = True
        self.stream = None
        self.p = None
        
    def run(self):
        try:
            self.app.root.after(0, self.app.log, "⏳ Загрузка модели Vosk (подождите 3-5 сек)...")
            model = vosk.Model(VOSK_MODEL_PATH)
            rec = vosk.KaldiRecognizer(model, 16000)
            
            self.p = pyaudio.PyAudio()
            self.stream = self.p.open(format=pyaudio.paInt16,
                            channels=1,
                            rate=16000,
                            input=True,
                            frames_per_buffer=8000)
            
            self.app.root.after(0, self.app.log, "🎤 Микрофон активирован. Слушаю...")
            self.app.root.after(0, self.app.on_voice_ready)

            pending_partial = ""
            pending_since = 0.0
            pending_sent = False

            while self._running:
                try:
                    data = self.stream.read(4000, exception_on_overflow=False)
                    now = time.monotonic()
                    if rec.AcceptWaveform(data):
                        result = json.loads(rec.Result())
                        text = result.get("text", "").strip()
                        # Если эту же фразу уже выполнили по стабильному partial,
                        # не выполняем её второй раз по финальному результату.
                        already_done = pending_sent and text == pending_partial
                        pending_partial = ""
                        pending_sent = False
                        if text and already_done:
                            debug_log("VOICE", f"FINAL (уже выполнено): {text}")
                        elif text:
                            debug_log("VOICE", f"FINAL: {text}")
                            self.app.root.after(0, self.app.process_voice_command, text)
                    else:
                        partial = json.loads(rec.PartialResult()).get("partial", "").strip()
                        if partial != pending_partial:
                            pending_partial = partial
                            pending_since = now
                            pending_sent = False
                            if partial:
                                debug_log("VOICE", f"PARTIAL: {partial}")
                        elif (partial and not pending_sent
                              and now - pending_since >= 1.0
                              and self.app.looks_like_voice_command(partial, partial=True)):
                            # Финальный результат не пришёл (шум, длинная пауза),
                            # но команда стабильно распознана — выполняем её.
                            pending_sent = True
                            debug_log("VOICE", f"STABLE PARTIAL: {partial}")
                            self.app.root.after(0, self.app.process_voice_command, partial)
                except IOError:
                    pass
                        
        except Exception as e:
            self.app.root.after(0, self.app.log, f"❌ Ошибка микрофона: {e}")
            self.app.root.after(0, self.app.stop_voice_listening)
        finally:
            self.cleanup()
            self.app.root.after(0, self.app.log, "🎤 Микрофон выключен.")

    def cleanup(self):
        if self.stream:
            try:
                self.stream.stop_stream()
                self.stream.close()
            except:
                pass
            self.stream = None
        if self.p:
            try:
                self.p.terminate()
            except:
                pass
            self.p = None

    def stop(self):
        self._running = False

# ================= ОСНОВНОЙ КЛАСС =================
class LEDHubGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("ESP32-S3 BLE LED Hub (Smart)")
        # Окно подстраивается под экран: не выше доступной высоты и чуть шире,
        # чтобы длинные подписи сцен не обрезались.
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        win_w = min(760, max(560, screen_w - 60))
        win_h = min(1000, max(600, screen_h - 130))
        self.root.geometry(f"{win_w}x{win_h}")
        self.root.minsize(520, 520)
        self.root.configure(bg="#1e1e1e")
        reset_debug_log()
        
        self.ser = None
        self.connected = False
        self.running = True
        self.lock = threading.Lock()

        # Подключение: последний удачный порт/скорость и текущие значения
        self.last_port = None
        self.last_baud = None
        self.port = None
        self.baudrate = None
        self._baud_raise_failed = False
        
        # ================= АРХИТЕКТУРА СОСТОЯНИЙ =================
        self.strip_states = [
            {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30},
            {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30}
        ]
        
        # Названия лент: подписи в интерфейсе и голосовые триггеры.
        # Меняются на вкладке "Управление" и сохраняются в led_hub_config.json.
        self.strip_names = ["Коридор", "Комната"]

        self.target_var = tk.IntVar(value=0)
        self.power_var = tk.BooleanVar(value=True)
        self.brightness_var = tk.IntVar(value=100)
        self.r_var = tk.IntVar(value=255)
        self.g_var = tk.IntVar(value=190)
        self.b_var = tk.IntVar(value=110)
        self.cct_var = tk.DoubleVar(value=30)
        
        # === ПЕРЕМЕННЫЕ СЦЕНАРИЕВ ===
        self.scn_motion_enabled = tk.BooleanVar(value=True)
        self.scn_motion_time = tk.IntVar(value=60)
        self.scn_motion_target = tk.IntVar(value=0)  # 0=обе, 1=лента1, 2=лента2
        self.scn_s1_fade = tk.IntVar(value=5)
        self.scn_s1_color = (255, 0, 0)
        self.scn_s2_fade = tk.IntVar(value=10)
        self.scn_s2_color = (0, 0, 255)
        
        self.scn_night_enabled = tk.BooleanVar(value=True)
        self.scn_night_start = tk.StringVar(value="23:00")
        self.scn_night_end = tk.StringVar(value="07:00")
        self.scn_night_target = tk.IntVar(value=1)  # 0=обе, 1=лента1, 2=лента2
        self.scn_night_color = (255, 40, 0)
        self.scn_night_bright = tk.IntVar(value=5)
        
        # Флаги
        self.motion_anim_id = None
        self.motion_anim_active = False
        self.found_devices = []  # список dict: {'mac':..., 'name':..., 'rssi':...}
        self.voice_anim_id = None
        self._restoring = False 
        self.updating_ui = False
        self.fade_after_id = None
        self.fade_steps = 10 
        
        # Голос
        self.voice_listening = False
        self.voice_thread = None
        self._last_voice_cmd_ts = 0.0
        self._voice_cmd_cooldown = 2.0
        
        self.load_config()
        self.setup_ui()
        
        self.target_var.trace_add("write", self.on_target_changed)
        self.start_serial_thread()
        
        if HOTKEY_AVAILABLE:
            keyboard.add_hotkey('ctrl+alt+l', self.toggle_power)
        
        if TRAY_AVAILABLE:
            self.setup_tray()
        
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.check_schedule_loop()

        # АВТОЗАПУСК МИКРОФОНА (через 1.5 секунды)
        self.root.after(1500, self.start_voice_listening)

    def load_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                    cfg = json.load(f)
                    saved_port = cfg.get('port')
                    if isinstance(saved_port, str) and saved_port.strip():
                        self.last_port = saved_port.strip()
                    saved_baud = cfg.get('baud')
                    if isinstance(saved_baud, int) and saved_baud > 0:
                        self.last_baud = saved_baud
                    if 'strip_states' in cfg and isinstance(cfg['strip_states'], list) and len(cfg['strip_states']) >= 2:
                        self.strip_states = cfg['strip_states']
                    raw_names = cfg.get('strip_names')
                    if isinstance(raw_names, list) and len(raw_names) >= 2:
                        cleaned = [" ".join(str(n).split()) for n in raw_names]
                        if all(cleaned) and len(set(n.casefold() for n in cleaned)) == len(cleaned):
                            self.strip_names = cleaned
                    self.target_var.set(cfg.get('target', 0))
                    
                    if 'scenarios' in cfg and isinstance(cfg['scenarios'], dict):
                        scn = cfg['scenarios']
                        if 'motion' in scn and isinstance(scn['motion'], dict):
                            m = scn['motion']
                            self.scn_motion_enabled.set(bool(m.get('enabled', True)))
                            self.scn_motion_time.set(m.get('total_time', 60))
                            self.scn_motion_target.set(int(m.get('target', 0)))
                            self.scn_s1_fade.set(m.get('s1_fade', 5))
                            raw_s1 = m.get('s1_color', [255, 0, 0])
                            if isinstance(raw_s1, (list, tuple)) and len(raw_s1) == 3:
                                self.scn_s1_color = tuple(map(int, raw_s1))
                            self.scn_s2_fade.set(m.get('s2_fade', 10))
                            raw_s2 = m.get('s2_color', [0, 0, 255])
                            if isinstance(raw_s2, (list, tuple)) and len(raw_s2) == 3:
                                self.scn_s2_color = tuple(map(int, raw_s2))
                        if 'night' in scn and isinstance(scn['night'], dict):
                            n = scn['night']
                            self.scn_night_enabled.set(bool(n.get('enabled', True)))
                            self.scn_night_start.set(n.get('start', "23:00"))
                            self.scn_night_end.set(n.get('end', "07:00"))
                            self.scn_night_target.set(int(n.get('target', 1)))
                            raw_night = n.get('color', [255, 40, 0])
                            if isinstance(raw_night, (list, tuple)) and len(raw_night) == 3:
                                self.scn_night_color = tuple(map(int, raw_night))
                            self.scn_night_bright.set(n.get('bright', 5))
            except Exception:
                pass

    def save_config(self):
        try:
            cfg = {
                'strip_states': self.strip_states,
                'strip_names': list(self.strip_names),
                'target': self.target_var.get(),
                'port': self.last_port,
                'baud': self.last_baud,
                'scenarios': {
                    'motion': {
                        'enabled': bool(self.scn_motion_enabled.get()),
                        'total_time': self.scn_motion_time.get(),
                        'target': int(self.scn_motion_target.get()),
                        's1_fade': self.scn_s1_fade.get(),
                        's1_color': list(self.scn_s1_color),
                        's2_fade': self.scn_s2_fade.get(),
                        's2_color': list(self.scn_s2_color)
                    },
                    'night': {
                        'enabled': bool(self.scn_night_enabled.get()),
                        'start': self.scn_night_start.get(),
                        'end': self.scn_night_end.get(),
                        'target': int(self.scn_night_target.get()),
                        'color': list(self.scn_night_color),
                        'bright': self.scn_night_bright.get()
                    }
                }
            }
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def setup_ui(self):
        style = ttk.Style()
        style.theme_use('clam')
        style.configure("TLabel", background="#1e1e1e", foreground="#ffffff", font=("Segoe UI", 10))
        style.configure("TFrame", background="#1e1e1e")
        style.configure("TRadiobutton", background="#1e1e1e", foreground="#ffffff", font=("Segoe UI", 10))
        style.configure("TCheckbutton", background="#1e1e1e", foreground="#ffffff", font=("Segoe UI", 10))
        style.configure("TScale", background="#1e1e1e")
        style.configure("TLabelframe", background="#1e1e1e", bordercolor="#555555")
        style.configure("TLabelframe.Label", background="#1e1e1e", foreground="#ffffff", font=("Segoe UI", 10, "bold"))
        style.configure("TNotebook", background="#1e1e1e", borderwidth=0)
        style.configure("TNotebook.Tab", background="#2d2d2d", foreground="#aaaaaa", padding=[10, 5], font=("Segoe UI", 10))
        style.map("TNotebook.Tab", background=[("selected", "#1e1e1e")], foreground=[("selected", "#ffffff")])
        
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # ================= ВКЛАДКА 1: УПРАВЛЕНИЕ =================
        self.tab_control = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_control, text=" Управление ")
        
        status_frame = ttk.Frame(self.tab_control, padding=10)
        status_frame.pack(fill=tk.X)
        _port_text = f"Порт: {self.last_port or 'поиск...'}" + (f" @ {self.last_baud}" if self.last_baud else "")
        self.lbl_port = ttk.Label(status_frame, text=_port_text, foreground="#ffaa00")
        self.lbl_port.pack(side=tk.LEFT)
        self.btn_reconnect = ttk.Button(status_frame, text="Переподключить", command=self.reconnect_serial)
        self.btn_reconnect.pack(side=tk.LEFT, padx=10)
        self.lbl_s1 = ttk.Label(status_frame, text="Лента #1: OFFLINE", foreground="red")
        self.lbl_s1.pack(side=tk.RIGHT, padx=10)
        self.lbl_s2 = ttk.Label(status_frame, text="Лента #2: OFFLINE", foreground="red")
        self.lbl_s2.pack(side=tk.RIGHT, padx=10)

        voice_frame = ttk.LabelFrame(self.tab_control, text=" Голосовое управление ", padding=10)
        voice_frame.pack(fill=tk.X, padx=10, pady=5)
        self.btn_voice = ttk.Button(voice_frame, text="🎤 Включить микрофон", command=self.toggle_voice)
        self.btn_voice.pack(fill=tk.X)
        self.lbl_voice_status = ttk.Label(voice_frame, text="Микрофон выключен", foreground="#aaaaaa")
        self.lbl_voice_status.pack(anchor=tk.W, pady=5)

        self.lbl_last_cmd = ttk.Label(voice_frame, text="Последняя команда: —", foreground="#888888")
        self.lbl_last_cmd.pack(anchor=tk.W)

        control_frame = ttk.LabelFrame(self.tab_control, text=" Управление ", padding=10)
        control_frame.pack(fill=tk.X, padx=10, pady=5)
        ttk.Checkbutton(control_frame, text="Питание ВКЛ", variable=self.power_var, command=self.send_power_state).pack(anchor=tk.W)
        target_frame = ttk.Frame(control_frame)
        self.target_frame = target_frame
        target_frame.pack(fill=tk.X, pady=5)
        ttk.Radiobutton(target_frame, text="Обе ленты", variable=self.target_var, value=0).pack(side=tk.LEFT, expand=True)
        self.rb_strip1 = ttk.Radiobutton(target_frame, text=f"Лента #1 ({self.strip_names[0]})", variable=self.target_var, value=1)
        self.rb_strip1.pack(side=tk.LEFT, expand=True)
        self.rb_strip2 = ttk.Radiobutton(target_frame, text=f"Лента #2 ({self.strip_names[1]})", variable=self.target_var, value=2)
        self.rb_strip2.pack(side=tk.LEFT, expand=True)
        self.rb_strips = [self.rb_strip1, self.rb_strip2]

        ttk.Button(control_frame, text="＋ Добавить ленту", command=self.add_new_strip).pack(anchor=tk.W, pady=8)

        bright_frame = ttk.LabelFrame(self.tab_control, text=" Яркость (1-100%) ", padding=10)
        bright_frame.pack(fill=tk.X, padx=10, pady=5)
        self.lbl_bright = ttk.Label(bright_frame, text="100%")
        self.lbl_bright.pack(anchor=tk.E)
        ttk.Scale(bright_frame, from_=1, to=100, orient=tk.HORIZONTAL, variable=self.brightness_var, command=self.on_brightness_change).pack(fill=tk.X)

        cct_frame = ttk.LabelFrame(self.tab_control, text=" Цветовая температура ", padding=10)
        cct_frame.pack(fill=tk.X, padx=10, pady=5)
        cct_labels_frame = ttk.Frame(cct_frame)
        cct_labels_frame.pack(fill=tk.X)
        ttk.Label(cct_labels_frame, text="Тёплый", foreground="#ffaa00").pack(side=tk.LEFT)
        ttk.Label(cct_labels_frame, text="Холодный", foreground="#00aaff").pack(side=tk.RIGHT)
        ttk.Scale(cct_frame, from_=0, to=100, orient=tk.HORIZONTAL, variable=self.cct_var, command=self.on_cct_change).pack(fill=tk.X)

        color_frame = ttk.LabelFrame(self.tab_control, text=" Ручная настройка цвета ", padding=10)
        color_frame.pack(fill=tk.X, padx=10, pady=5)
        ttk.Label(color_frame, text="R:").grid(row=0, column=0, sticky=tk.W)
        self.lbl_r = ttk.Label(color_frame, text="255", width=4)
        self.lbl_r.grid(row=0, column=1)
        ttk.Scale(color_frame, from_=0, to=255, orient=tk.HORIZONTAL, variable=self.r_var, command=self.on_color_change).grid(row=0, column=2, sticky="ew")
        ttk.Label(color_frame, text="G:").grid(row=1, column=0, sticky=tk.W)
        self.lbl_g = ttk.Label(color_frame, text="190", width=4)
        self.lbl_g.grid(row=1, column=1)
        ttk.Scale(color_frame, from_=0, to=255, orient=tk.HORIZONTAL, variable=self.g_var, command=self.on_color_change).grid(row=1, column=2, sticky="ew")
        ttk.Label(color_frame, text="B:").grid(row=2, column=0, sticky=tk.W)
        self.lbl_b = ttk.Label(color_frame, text="110", width=4)
        self.lbl_b.grid(row=2, column=1)
        ttk.Scale(color_frame, from_=0, to=255, orient=tk.HORIZONTAL, variable=self.b_var, command=self.on_color_change).grid(row=2, column=2, sticky="ew")
        color_frame.columnconfigure(2, weight=1)

        presets_frame = ttk.Frame(self.tab_control, padding=5)
        presets_frame.pack(fill=tk.X, padx=10)
        presets = [("Красный", (255, 0, 0)), ("Зелёный", (0, 255, 0)), ("Синий", (0, 0, 255)), ("Тёплый", (255, 190, 110)), ("Холодный", (255, 255, 255))]
        for i, (name, rgb) in enumerate(presets):
            tk.Button(presets_frame, text=name, bg=f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}", fg="white" if sum(rgb) < 400 else "black", relief=tk.FLAT, command=lambda r=rgb: self.apply_preset(r)).grid(row=0, column=i, padx=2, sticky="ew")
            presets_frame.columnconfigure(i, weight=1)

        log_frame = ttk.Frame(self.tab_control, padding=10)
        log_frame.pack(fill=tk.BOTH, expand=True)
        self.log_text = tk.Text(log_frame, height=3, bg="#2d2d2d", fg="#aaaaaa", font=("Consolas", 9), state=tk.DISABLED)
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # ================= ВКЛАДКА 2: СЦЕНАРИИ =================
        self.tab_scenarios = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_scenarios, text=" Настройка сценариев ")

        self.tab_devices = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_devices, text=" Устройства ")

        names_frame = ttk.LabelFrame(self.tab_devices, text=" Названия лент (голосовые триггеры) ", padding=10)
        names_frame.pack(fill=tk.X, padx=10, pady=5)
        self.names_inner_frame = ttk.Frame(names_frame)
        self.names_inner_frame.pack(fill=tk.X, pady=2)
        self.name_row_widgets = []
        self.name_vars = []
        self._rebuild_name_rows()
        ttk.Button(names_frame, text="💾 Сохранить названия", command=self.apply_strip_names).pack(fill=tk.X, pady=(6, 0), anchor=tk.W)
        ttk.Label(names_frame, text="Скажите: «включи <название>» — сработает лента с этим именем",
                  foreground="#888888", font=("Segoe UI", 8)).pack(anchor=tk.W, pady=(4, 0))

        devices_frame = ttk.LabelFrame(self.tab_devices, text="Поиск и подключение устройств", padding=10)
        devices_frame.pack(fill=tk.X, padx=10, pady=5)

        btns = ttk.Frame(devices_frame)
        btns.pack(fill=tk.X, pady=(0, 6))
        ttk.Button(btns, text="🔍 Сканировать BLE", command=self.scan_devices).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text="ℹ Статус (JSON)", command=self.request_status_json).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text="Очистить", command=self.clear_devices_log).pack(side=tk.LEFT)

        self.devices_text = tk.Text(devices_frame, height=8, bg="#2d2d2d", fg="#aaaaaa", font=("Consolas", 9), state=tk.DISABLED)
        self.devices_text.pack(fill=tk.BOTH, expand=True)

        found_frame = ttk.Frame(devices_frame)
        found_frame.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(found_frame, text="Найденные устройства (MAC):").pack(side=tk.LEFT)
        self.found_combo = ttk.Combobox(found_frame, state="readonly", width=36)
        self.found_combo.pack(side=tk.LEFT, padx=6)

        bind_frame = ttk.Frame(devices_frame)
        bind_frame.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(bind_frame, text="Привязать к Ленте #1", command=lambda: self.bind_found_device(1)).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(bind_frame, text="Привязать к Ленте #2", command=lambda: self.bind_found_device(2)).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(bind_frame, text="Показать MAC", command=self.request_mac_show).pack(side=tk.LEFT)

        motion_frame = ttk.LabelFrame(self.tab_scenarios, text=" Датчик Движения (PIR) ", padding=10)
        motion_frame.pack(fill=tk.X, padx=10, pady=10)

        ttk.Checkbutton(motion_frame, text="Включить сценарий датчика движения", variable=self.scn_motion_enabled, command=self.save_config).grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 6))

        ttk.Label(motion_frame, text="Общее время работы (сек):").grid(row=1, column=0, sticky=tk.W, pady=2)
        ttk.Spinbox(motion_frame, from_=5, to=300, textvariable=self.scn_motion_time, width=5, command=self.save_config).grid(row=1, column=1, sticky=tk.W, pady=2)

        self.lbl_motion_s1 = ttk.Label(motion_frame, text=f"Лента #1 ({self.strip_names[0]}):")
        self.lbl_motion_s1.grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=(10,2))
        self.lbl_s1_fade = ttk.Label(motion_frame, text="  Время на цел.цвет (сек):")
        self.lbl_s1_fade.grid(row=3, column=0, sticky=tk.W, pady=2)
        self.spn_s1_fade = ttk.Spinbox(motion_frame, from_=1, to=60, textvariable=self.scn_s1_fade, width=5, command=self.save_config)
        self.spn_s1_fade.grid(row=3, column=1, sticky=tk.W, pady=2)

        self.lbl_s1_color = ttk.Label(motion_frame, text="  Целевой цвет:")
        self.lbl_s1_color.grid(row=4, column=0, sticky=tk.W, pady=2)
        self.btn_s1_color = tk.Button(motion_frame, text="Выбрать", command=lambda: self.pick_scn_color(1), width=10)
        self.btn_s1_color.grid(row=4, column=1, sticky=tk.W, pady=2)
        self.update_scn_color_btn(self.btn_s1_color, self.scn_s1_color)

        self.lbl_motion_s2 = ttk.Label(motion_frame, text=f"Лента #2 ({self.strip_names[1]}):")
        self.lbl_motion_s2.grid(row=5, column=0, columnspan=2, sticky=tk.W, pady=(10,2))
        self.lbl_s2_fade = ttk.Label(motion_frame, text="  Время на цел.цвет (сек):")
        self.lbl_s2_fade.grid(row=6, column=0, sticky=tk.W, pady=2)
        self.spn_s2_fade = ttk.Spinbox(motion_frame, from_=1, to=60, textvariable=self.scn_s2_fade, width=5, command=self.save_config)
        self.spn_s2_fade.grid(row=6, column=1, sticky=tk.W, pady=2)

        self.lbl_s2_color = ttk.Label(motion_frame, text="  Целевой цвет:")
        self.lbl_s2_color.grid(row=7, column=0, sticky=tk.W, pady=2)
        self.btn_s2_color = tk.Button(motion_frame, text="Выбрать", command=lambda: self.pick_scn_color(2), width=10)
        self.btn_s2_color.grid(row=7, column=1, sticky=tk.W, pady=2)
        self.update_scn_color_btn(self.btn_s2_color, self.scn_s2_color)

        ttk.Label(motion_frame, text="Для ленты:").grid(row=8, column=0, sticky=tk.W, pady=2)
        self.scn_motion_target_cb = ttk.Combobox(motion_frame, state="readonly", width=18,
            values=["Обе ленты", "Лента #1", "Лента #2"])
        self.scn_motion_target_cb.grid(row=8, column=1, sticky=tk.W, pady=2)
        self.scn_motion_target_cb.bind("<<ComboboxSelected>>", self._on_motion_target_changed)
        self._sync_motion_target_cb()

        ttk.Button(motion_frame, text="▶ Тест: Имитировать датчик движения", command=self.simulate_motion).grid(row=9, column=0, columnspan=2, pady=15, sticky="ew")

        self._motion_s1_widgets = [self.lbl_motion_s1, self.lbl_s1_fade, self.spn_s1_fade, self.lbl_s1_color, self.btn_s1_color]
        self._motion_s2_widgets = [self.lbl_motion_s2, self.lbl_s2_fade, self.spn_s2_fade, self.lbl_s2_color, self.btn_s2_color]
        self._apply_motion_target_visibility()

        self.night_frame = ttk.LabelFrame(self.tab_scenarios, text=f" Ночной режим ({self.strip_names[0]}) ", padding=10)
        night_frame = self.night_frame
        night_frame.pack(fill=tk.X, padx=10, pady=5)

        ttk.Checkbutton(night_frame, text="Включить ночной режим", variable=self.scn_night_enabled, command=self.save_config).pack(anchor=tk.W, pady=(0, 6))
        
        time_frame = ttk.Frame(night_frame)
        time_frame.pack(fill=tk.X, pady=5)
        ttk.Label(time_frame, text="Работает с:").pack(side=tk.LEFT)
        ttk.Entry(time_frame, textvariable=self.scn_night_start, width=6).pack(side=tk.LEFT, padx=5)
        ttk.Label(time_frame, text="до:").pack(side=tk.LEFT)
        ttk.Entry(time_frame, textvariable=self.scn_night_end, width=6).pack(side=tk.LEFT, padx=5)
        
        ttk.Label(night_frame, text="Для ленты:").pack(anchor=tk.W, pady=2)
        self.scn_night_target_cb = ttk.Combobox(night_frame, state="readonly", width=18,
            values=["Обе ленты", "Лента #1", "Лента #2"])
        self.scn_night_target_cb.pack(anchor=tk.W, pady=2)
        self.scn_night_target_cb.bind("<<ComboboxSelected>>", self._on_night_target_changed)
        self._sync_night_target_cb()

        ttk.Label(night_frame, text="Цвет ночного режима:").pack(anchor=tk.W, pady=2)
        self.btn_night_color = tk.Button(night_frame, text="Выбрать", command=lambda: self.pick_scn_color(3), width=10)
        self.btn_night_color.pack(anchor=tk.W, pady=2)
        self.update_scn_color_btn(self.btn_night_color, self.scn_night_color)
        
        ttk.Label(night_frame, text="Яркость (%):").pack(anchor=tk.W, pady=2)
        ttk.Spinbox(night_frame, from_=1, to=100, textvariable=self.scn_night_bright, width=5, command=self.save_config).pack(anchor=tk.W, pady=2)

        save_btn_frame = ttk.Frame(self.tab_scenarios)
        save_btn_frame.pack(fill=tk.X, padx=10, pady=15)
        ttk.Button(save_btn_frame, text="💾 Сохранить все настройки", command=self.manual_save_action).pack(fill=tk.X)

        self.on_target_changed()

    # --- НАЗВАНИЯ ЛЕНТ И ГОЛОСОВЫЕ ТРИГГЕРЫ ---
    def update_strip_name_labels(self):
        n1 = self.strip_names[0]
        n2 = self.strip_names[1] if len(self.strip_names) > 1 else ""
        self.rb_strip1.config(text=f"Лента #1 ({n1})")
        self.rb_strip2.config(text=f"Лента #2 ({n2})")
        self.lbl_motion_s1.config(text=f"Лента #1 ({n1}):")
        self.lbl_motion_s2.config(text=f"Лента #2 ({n2}):")
        self.night_frame.config(text=f" Ночной режим ({n1}) ")

    def _rebuild_name_rows(self):
        """Перестраивает строки имён лент под текущее количество лент."""
        for w in list(getattr(self, "name_row_widgets", None) or []):
            try:
                w.destroy()
            except Exception:
                pass
        self.name_row_widgets = []
        self.name_vars = []
        for i in range(1, len(self.strip_names) + 1):
            var = tk.StringVar(value=self.strip_names[i - 1])
            row = ttk.Frame(self.names_inner_frame)
            row.pack(fill=tk.X, pady=2)
            ttk.Label(row, text=f"Лента #{i}:").pack(side=tk.LEFT)
            ent = ttk.Entry(row, textvariable=var, width=18)
            ent.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
            self.name_row_widgets.append(row)
            self.name_vars.append(var)

    def add_new_strip(self):
        """Добавляет новую ленту: сначала выбираем подходящее устройство (Лента / MAC)."""
        idx = len(self.strip_states) + 1
        name = f"Лента {idx}"

        devices = []
        for i, nm in enumerate(self.strip_names, start=1):
            mac = STRIP_MACS[i - 1] if (i - 1) < len(STRIP_MACS) else "—"
            devices.append((f"Лента #{i} — {nm} — MAC {mac}", i))

        confirmed = False
        chosen_i = None
        if devices:
            dialog = tk.Toplevel(self.root)
            dialog.title("Добавить ленту")
            dialog.geometry("460x200")
            dialog.transient(self.root)
            dialog.grab_set()
            ttk.Label(dialog, text="Выберите подходящее устройство (Лента / MAC):").pack(pady=12)
            combo = ttk.Combobox(dialog, state="readonly", values=[d[0] for d in devices])
            combo.current(0)
            combo.pack(fill=tk.X, padx=20)
            btns = ttk.Frame(dialog)
            btns.pack(pady=12)

            def _ok():
                nonlocal confirmed, chosen_i
                confirmed = True
                text = combo.get()
                for disp, i in devices:
                    if disp == text:
                        chosen_i = i
                        break
                dialog.destroy()

            def _cancel():
                dialog.destroy()

            ttk.Button(btns, text="Добавить", command=_ok).pack(side=tk.LEFT, padx=5)
            ttk.Button(btns, text="Отмена", command=_cancel).pack(side=tk.LEFT, padx=5)
            self.root.wait_window(dialog)

        if devices and not confirmed:
            return

        state = {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30}
        if chosen_i is not None and chosen_i <= len(STRIP_MACS):
            state["mac"] = STRIP_MACS[chosen_i - 1]
        self.strip_states.append(state)
        self.strip_names.append(name)
        self._rebuild_name_rows()
        try:
            rb = ttk.Radiobutton(
                self.target_frame,
                text=f"Лента #{idx} ({name})",
                variable=self.target_var,
                value=idx,
            )
            rb.pack(side=tk.LEFT, expand=True)
            self.rb_strips.append(rb)
        except Exception as e:
            self.log(f"Ошибка добавления ленты: {e}")
            return
        self.log(f"✅ Добавлена лента #{idx} «{name}»" + (f" (устройство: Лента #{chosen_i})" if chosen_i else ""))

    def apply_strip_names(self):
        names = [" ".join(v.get().split()) for v in self.name_vars]
        if any(not name for name in names):
            self.log("⚠️ Название ленты не может быть пустым")
            return
        if len(set(n.casefold() for n in names)) != len(names):
            self.log("⚠️ Названия лент должны быть разными")
            return
        if any(len(name) > 40 for name in names):
            self.log("⚠️ Слишком длинное название (максимум 40 символов)")
            return
        self.strip_names = names
        for var, name in zip(self.name_vars, names):
            var.set(name)
        self.update_strip_name_labels()
        self.save_config()
        self.log("✅ Названия лент: " + ", ".join(f"«{n}»" for n in names))


    @staticmethod
    def _normalize_text(value):
        """Приводит распознанный текст к нижнему регистру без знаков препинания."""
        value = value.lower().replace("ё", "е")
        value = re.sub(r"[^a-zа-я0-9 ]+", " ", value)
        return " ".join(value.split())

    @staticmethod
    def _has_root(text, roots):
        """True, если хотя бы одно слово начинается с одного из корней."""
        words = text.split()
        return any(word.startswith(root) for word in words for root in roots)

    @staticmethod
    def _word_stem(word):
        """Отбрасывает типичные русские окончания, чтобы ловить падежи."""
        endings = (
            "ами", "ями", "ого", "его", "ому", "ему", "ыми", "ими",
            "ых", "их", "ым", "им", "ою", "ею",
            "ов", "ев", "ей", "ой", "ый", "ий", "ая", "яя", "ое", "ее",
            "ые", "ие", "ую", "юю", "ом", "ем", "ах", "ях", "ам", "ям",
            "а", "я", "ы", "и", "о", "е", "у", "ю", "ь",
        )
        for ending in endings:
            if word.endswith(ending) and len(word) - len(ending) >= 3:
                return word[:-len(ending)]
        return word

    @classmethod
    def _name_matches(cls, name, text):
        """True, если в тексте есть название ленты с учётом падежей."""
        name_norm = cls._normalize_text(name)
        if not name_norm:
            return False
        text_stems = {cls._word_stem(word) for word in text.split()}
        checked = False
        for word in name_norm.split():
            if len(word) < 2:
                continue
            checked = True
            if cls._word_stem(word) not in text_stems:
                return False
        return checked

    # Корень, отображаемое имя и RGB для голосовых команд цвета.
    COLOR_ENTRIES = (
        ("красн", "красный", (255, 0, 0)),
        ("зелен", "зелёный", (0, 255, 0)),
        ("син", "синий", (0, 0, 255)),
        ("желт", "жёлтый", (255, 255, 0)),
        ("фиолетов", "фиолетовый", (180, 0, 255)),
        ("оранжев", "оранжевый", (255, 85, 0)),
        ("бел", "белый", (255, 255, 255)),
        ("тепл", "тёплый", (255, 190, 110)),
        ("холодн", "холодный", (190, 220, 255)),
    )

    @classmethod
    def _colors_in(cls, text):
        """Список (имя, RGB) для цветов, найденных в тексте по корням слов."""
        stems = {cls._word_stem(word) for word in cls._normalize_text(text).split()}
        return [(name, rgb) for stem, name, rgb in cls.COLOR_ENTRIES
                if stem in stems]

    def looks_like_voice_command(self, text, partial=False):
        """Быстрая проверка, что в тексте есть команда, имя ленты или цвет."""
        norm = self._normalize_text(text)
        if not norm:
            return False
        if any(self._name_matches(name, norm) for name in self.strip_names):
            return True
        colors = self._colors_in(norm)
        if colors:
            return True
        roots = (
            "включ", "выключ", "вруб", "выруб", "зажг", "погас", "гас",
            "отключ", "туш", "потуш", "ярк", "свет", "цвет", "перелив", "мига",
        )
        if not self._has_root(norm, roots):
            return False
        # Не выполняем односложные частичные фразы ("включи"): скорее всего,
        # пользователь ещё не договорил имя ленты. Ждём финальный результат.
        if partial and len(norm.split()) < 2:
            return False
        return True

    # --- ГОЛОСОВОЕ УПРАВЛЕНИЕ И ПАРСИНГ КОМАНД ---
    def toggle_voice(self):
        if self.voice_listening:
            self.stop_voice_listening()
        else:
            self.start_voice_listening()

    def start_voice_listening(self):
        if self.voice_listening: return
        self.voice_listening = True
        self.btn_voice.config(text="🛑 Выключить микрофон")
        self.lbl_voice_status.config(text="Загрузка модели...", foreground="#ffaa00")
        self.voice_thread = VoiceWorker(self)
        self.voice_thread.start()

    def on_voice_ready(self):
        if self.voice_listening:
            self.lbl_voice_status.config(text="🎤 Слушаю...", foreground="#00ff00")

    def stop_voice_listening(self):
        self.voice_listening = False
        if self.voice_thread:
            self.voice_thread.stop()
            self.voice_thread = None
        self.btn_voice.config(text="🎤 Включить микрофон")
        self.lbl_voice_status.config(text="Микрофон выключен", foreground="#aaaaaa")

    def process_voice_command(self, text):
        if not getattr(self, "running", True):
            return
        text = text.lower()
        norm_text = self._normalize_text(text)
        self.lbl_voice_status.config(text=f"Услышано: {text}", foreground="#00ff00")

        if not self.looks_like_voice_command(text):
            self.lbl_voice_status.config(text=f"Игнор: {text}", foreground="#888888")
            return
        now = time.monotonic()
        if now - self._last_voice_cmd_ts < self._voice_cmd_cooldown:
            self.lbl_voice_status.config(text=f"Cooldown: {text}", foreground="#ffaa00")
            return
        self._last_voice_cmd_ts = now
        if hasattr(self, "lbl_last_cmd"):
            self.lbl_last_cmd.config(text=f"Последняя команда: {text}")

        # 1. Включение / Выключение: сравниваем корни слов, чтобы ловить
        # "включи", "включить", "включай", "выключите" и т.п.
        turn_on = self._has_root(norm_text, ("включ", "вруб", "зажг", "дай"))
        turn_off = self._has_root(norm_text, ("выключ", "выруб", "погаси", "гаси", "отключ", "туш", "потуш"))

        # Затухание/переливание распознаём заранее: "погаснет через 10 секунд"
        # не должно сработать как обычное выключение.
        is_fade = self._has_root(norm_text, ("потухн", "затухн", "затухан", "погасн"))
        if "выключись через" in norm_text:
            is_fade = True
        # "выключи через десять секунд" — это тоже затухание, а не мгновенное off.
        if turn_off and self._has_root(norm_text, ("через",)):
            is_fade = True
        is_cycle = self._has_root(norm_text, ("перелив", "мига"))
        if "по кругу" in norm_text or "плавно меняет" in norm_text:
            is_cycle = True
        if is_fade:
            turn_off = False

        # 2. Выбор цели: имя ленты из настроек или "первая/вторая".
        # Если в команде нет ни того, ни другого — применяем к ОБЕИМ лентам.
        matched = [i for i, name in enumerate(self.strip_names, start=1)
                   if self._name_matches(name, norm_text)]

        target = 0
        if len(matched) == 2:
            target = 0
            self.log("🗣 [Голос]: Услышаны обе ленты — выбраны обе")
        elif len(matched) == 1:
            target = matched[0]
        elif self._has_root(norm_text, ("перв",)):
            target = 1
        elif self._has_root(norm_text, ("втор",)):
            target = 2

        # Отменяем предыдущие анимации при новой команде
        self.cancel_voice_anim()
        self.cancel_motion_anim()

        self.target_var.set(target)
        debug_log("CMD", (
            f"heard={text!r} target={target} on={turn_on} off={turn_off} "
            f"names={matched}"
        ))

        if turn_off:
            self.power_var.set(False)
            self.send_power_state()
            self.log(f"🗣 [Голос]: Выключено")
            debug_log("ACTION", f"off target={target}")
            return

        if turn_on:
            self.power_var.set(True)
            self.send_power_state()
            self.log(f"🗣 [Голос]: Включено")
            debug_log("ACTION", f"on target={target}")

        # 3. Разбор яркости: слова сравниваем целиком, чтобы "два" не
        # срабатывало внутри "двадцать", плюс поддерживаем цифры.
        number_map = {
            "десять": 10, "двадцать": 20, "тридцать": 30, "сорок": 40,
            "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80,
            "девяносто": 90, "сто": 100, "полную": 100, "минимум": 5,
            "один": 1, "два": 2, "три": 3, "четыре": 4, "пять": 5,
            "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
            "ноль": 0, "нуль": 0,
        }
        words = set(norm_text.split())
        found_brightness = next((num for word, num in number_map.items()
                                 if word in words), None)

        if found_brightness is None:
            for word in words:
                if word.isdigit() and 0 <= int(word) <= 100:
                    found_brightness = int(word)
                    break

        # В командах про затухание число — это длительность, а не яркость.
        if is_fade:
            found_brightness = None

        if found_brightness is not None:
            if found_brightness <= 0:
                self.power_var.set(False)
                self.send_power_state()
                self.log("🗣 [Голос]: Выключено (яркость 0)")
                debug_log("ACTION", f"off (brightness 0) target={target}")
                return
            # Голосовая команда яркости должна и включить ленту, если она была
            # выключена: иначе "яркость пятьдесят" не даст видимого эффекта.
            self.brightness_var.set(found_brightness)
            self.power_var.set(True)
            self.lbl_bright.config(text=f"{found_brightness}%")
            self.update_states(bright=found_brightness, power=True)
            self.send_power_state()

        # 4. Разбор цветов по корням слов: "красный/красную/красного" и т.п.
        colors = self._colors_in(norm_text)
        if colors:
            found_color_name, found_color = colors[0]
        else:
            found_color_name, found_color = "", None

        # 5. Длительность для затухания: число отдельно, единица отдельно.
        duration = 0
        duration_words = {
            "один": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5,
            "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10,
            "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50,
            "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
        }
        for word, val in duration_words.items():
            if word in words:
                duration = val
                break
        if duration == 0:
            for word in words:
                if word.isdigit() and 1 <= int(word) <= 3600:
                    duration = int(word)
                    break
        if duration == 0:
            duration = 1  # "через секунду/минуту"
        if self._has_root(norm_text, ("минут",)):
            duration *= 60

        # 6-7. Затухание и переливание уже распознаны выше (is_fade/is_cycle).

        debug_log("PARSE", (
            f"target={target} bright={found_brightness} "
            f"color={found_color_name or '-'} fade={is_fade} "
            f"cycle={is_cycle} duration={duration}"
        ))

        # Если ни действия, ни цвета, ни яркости, ни имени ленты нет —
        # это фоновые слова, ничего не выполняем.
        if not (turn_on or turn_off or found_color or found_brightness is not None
                or is_fade or is_cycle or matched):
            self.log(f"🗣 [Голос]: Не распознал команду: «{text}»")
            debug_log("CMD", f"IGNORED: {text!r}")
            return

        # ВЫПОЛНЕНИЕ
        if is_fade:
            if found_color is None:
                found_color = (self.r_var.get(), self.g_var.get(), self.b_var.get())
                found_color_name = "текущий"
            if duration == 0: duration = 60
            self.log(f"🗣 [Голос]: Затухание '{found_color_name}' за {duration}с")
            debug_log("ACTION", f"fade {found_color_name} {duration}s target={target}")
            self.start_voice_fade_out(found_color, duration)
        elif is_cycle:
            c1 = found_color if found_color else (255, 190, 110)
            c2 = (255, 255, 255)
            for name, rgb in colors:
                if rgb != c1:
                    c2 = rgb
                    break
            self.log(f"🗣 [Голос]: Переливание по кругу")
            debug_log("ACTION", f"cycle target={target}")
            self.start_voice_cycle(c1, c2, 10)
        elif found_color:
            self.apply_preset(found_color)
            self.log(f"🗣 [Голос]: Установлен цвет {found_color_name}")
            debug_log("ACTION", f"color {found_color_name} target={target}")

    # --- ГОЛОСОВЫЕ АНИМАЦИИ ---
    def cancel_voice_anim(self):
        if self.voice_anim_id:
            self.root.after_cancel(self.voice_anim_id)
            self.voice_anim_id = None
            self.log("🛑 Голосовая анимация отменена")

    def start_voice_fade_out(self, target_rgb, duration_sec):
        self.cancel_voice_anim()
        self.cancel_fade()
        self.power_var.set(True)
        self.send_power_state()
        
        steps = duration_sec * 10
        
        def fade_step(step):
            if not self.running: return
            
            factor = 1.0 - (step / steps)
            if factor < 0: factor = 0
            
            r, g, b = target_rgb
            fr = int(r * factor)
            fg = int(g * factor)
            fb = int(b * factor)
            
            self.send_raw(f"{self.get_target_prefix()}rgb {fr} {fg} {fb}")
            
            self.updating_ui = True
            self.brightness_var.set(int(factor * 100))
            self.lbl_bright.config(text=f"{int(factor * 100)}%")
            self.updating_ui = False
            
            if step < steps:
                self.voice_anim_id = self.root.after(100, fade_step, step + 1)
            else:
                self.send_raw(f"{self.get_target_prefix()}off")
                self.power_var.set(False)
                self.voice_anim_id = None
                
        fade_step(0)

    def start_voice_cycle(self, color1, color2, duration_sec):
        self.cancel_voice_anim()
        self.cancel_fade()
        self.power_var.set(True)
        self.send_power_state()
        
        steps = duration_sec * 10
        
        def cycle_step(step):
            if not self.running: return
            
            progress = (step % steps) / steps
            factor = (math.sin(progress * math.pi * 2) + 1.0) / 2.0
            
            r = int(color1[0] + (color2[0] - color1[0]) * factor)
            g = int(color1[1] + (color2[1] - color1[1]) * factor)
            b = int(color1[2] + (color2[2] - color1[2]) * factor)
            
            global_factor = self.brightness_var.get() / 100.0
            fr = int(r * global_factor)
            fg = int(g * global_factor)
            fb = int(b * global_factor)
            
            self.send_raw(f"{self.get_target_prefix()}rgb {fr} {fg} {fb}")
            
            self.updating_ui = True
            self.r_var.set(r)
            self.g_var.set(g)
            self.b_var.set(b)
            self.lbl_r.config(text=str(r))
            self.lbl_g.config(text=str(g))
            self.lbl_b.config(text=str(b))
            self.updating_ui = False
            
            self.voice_anim_id = self.root.after(100, cycle_step, step + 1)
            
        cycle_step(0)

    # --- ОБРАБОТКА ЦВЕТОВ СЦЕНАРИЕВ ---
    def update_scn_color_btn(self, btn, rgb):
        try:
            hex_color = f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"
            fg_color = "white" if sum(rgb) < 400 else "black"
            btn.config(bg=hex_color, fg=fg_color, text=hex_color.upper())
        except Exception:
            pass

    def _sync_motion_target_cb(self):
        v = int(self.scn_motion_target.get() or 0)
        self.scn_motion_target_cb.current(max(0, min(2, v)))

    def _on_motion_target_changed(self, _event=None):
        self.scn_motion_target.set(int(self.scn_motion_target_cb.current()))
        self._apply_motion_target_visibility()
        self.save_config()

    def _apply_motion_target_visibility(self):
        target = int(self.scn_motion_target.get() or 0)
        show_s1 = target in (0, 1)
        show_s2 = target in (0, 2)
        for w in getattr(self, '_motion_s1_widgets', []):
            if show_s1:
                w.grid()
            else:
                w.grid_remove()
        for w in getattr(self, '_motion_s2_widgets', []):
            if show_s2:
                w.grid()
            else:
                w.grid_remove()

    def _sync_night_target_cb(self):
        v = int(self.scn_night_target.get() or 1)
        self.scn_night_target_cb.current(max(0, min(2, v)))

    def _on_night_target_changed(self, _event=None):
        self.scn_night_target.set(int(self.scn_night_target_cb.current()))
        self.save_config()

    def pick_scn_color(self, target):
        if target == 1:
            initial = self.scn_s1_color
        elif target == 2:
            initial = self.scn_s2_color
        else:
            initial = self.scn_night_color
            
        color = colorchooser.askcolor(initialcolor=initial)
        if color[0]:
            rgb = tuple(map(int, color[0]))
            if target == 1:
                self.scn_s1_color = rgb
                self.update_scn_color_btn(self.btn_s1_color, rgb)
            elif target == 2:
                self.scn_s2_color = rgb
                self.update_scn_color_btn(self.btn_s2_color, rgb)
            else:
                self.scn_night_color = rgb
                self.update_scn_color_btn(self.btn_night_color, rgb)
            self.save_config()

    def manual_save_action(self):
        self.save_config()
        self.log("💾 Настройки сценариев сохранены.")

    # --- АВТОМАТИЗАЦИЯ: РАСПИСАНИЕ И ДВИЖЕНИЕ ---
    def check_schedule_loop(self):
        if not self.running: return
        is_night_now = self.is_night_time()
        
        if self.scn_night_enabled.get() and is_night_now and not self.motion_anim_active:
            self.apply_night_mode_to_hallway()
                
        self.root.after(30000, self.check_schedule_loop)

    def is_night_time(self):
        try:
            now = datetime.datetime.now().time()
            start = datetime.datetime.strptime(self.scn_night_start.get(), "%H:%M").time()
            end = datetime.datetime.strptime(self.scn_night_end.get(), "%H:%M").time()
            if start <= end:
                return start <= now <= end
            else:
                return start <= now or now <= end
        except:
            return False

    def apply_night_mode_to_hallway(self):
        try:
            bright = int(self.scn_night_bright.get())
        except Exception:
            bright = 5

        target = int(self.scn_night_target.get() or 1)
        if target == 0:
            prefixes = ["1", "2"]
            name = "обе ленты"
        elif target == 2:
            prefixes = ["2"]
            name = self.strip_names[1] if len(self.strip_names) > 1 else "лента #2"
        else:
            prefixes = ["1"]
            name = self.strip_names[0] if self.strip_names else "лента #1"

        factor = bright / 100.0
        r, g, b = self.scn_night_color
        for p in prefixes:
            self.send_raw(f"{p} on")
            self.send_raw(f"{p} rgb {int(r*factor)} {int(g*factor)} {int(b*factor)}")

        tgt = self.target_var.get()
        ui_matches = (target == 0) or (target == 1 and tgt in (0, 1)) or (target == 2 and tgt in (0, 2))
        if ui_matches:
            self.updating_ui = True
            self.power_var.set(True)
            self.brightness_var.set(bright)
            self.r_var.set(r)
            self.g_var.set(g)
            self.b_var.set(b)
            self.lbl_bright.config(text=f"{bright}%")
            self.lbl_r.config(text=str(r))
            self.lbl_g.config(text=str(g))
            self.lbl_b.config(text=str(b))
            self.updating_ui = False

        self.log(f"🌙 [Автоматика] Ночной режим: «{name}»")

    def cancel_motion_anim(self):
        self.motion_anim_active = False
        if self.motion_anim_id:
            self.root.after_cancel(self.motion_anim_id)
            self.motion_anim_id = None
            self.log("🛑 Анимация движения отменена")

    def restore_manual_states(self):
        if self._restoring: return
        self._restoring = True
        
        def sync_task():
            try:
                self.log("🔄 Синхронизация цветов...")
                self.send_raw("on")
                time.sleep(0.15)
                
                s1 = self.strip_states[0]
                if s1["power"]:
                    f = s1["bright"] / 100.0
                    self.send_raw(f"1 rgb {int(s1['r']*f)} {int(s1['g']*f)} {int(s1['b']*f)}")
                    time.sleep(0.15)
                    
                s2 = self.strip_states[1]
                if s2["power"]:
                    f = s2["bright"] / 100.0
                    self.send_raw(f"2 rgb {int(s2['r']*f)} {int(s2['g']*f)} {int(s2['b']*f)}")
                    time.sleep(0.15)
            except Exception as e:
                self.log(f"Ошибка синхронизации: {e}")
            finally:
                self.root.after(0, self.on_target_changed)
                self._restoring = False
                
        threading.Thread(target=sync_task, daemon=True).start()

    def simulate_motion(self):
        self.cancel_motion_anim()
        self.cancel_fade()
        if not self.scn_motion_enabled.get():
            self.log("⏸ [PIR] Сценарий движения выключен.")
            return
        
        self.motion_anim_active = True
        try:
            total_time = max(5, int(self.scn_motion_time.get()))
            s1_fade_time = max(1, int(self.scn_s1_fade.get()))
            s2_fade_time = max(1, int(self.scn_s2_fade.get()))
        except Exception:
            total_time = 60
            s1_fade_time = 5
            s2_fade_time = 10
            
        target = int(self.scn_motion_target.get() or 0)
        use_s1 = target in (0, 1)
        use_s2 = target in (0, 2)

        target_name = {0: "обе", 1: "лента 1", 2: "лента 2"}.get(target, "обе")
        self.log(f"🚨 [PIR] Движение. Сценарий: {total_time}с, цель={target_name}")
        
        total_steps = total_time * 10
        s1_phase1_steps = max(1, int(s1_fade_time * 10))
        if s1_phase1_steps > total_steps: s1_phase1_steps = total_steps
        s1_phase2_steps = max(1, total_steps - s1_phase1_steps)
        
        s2_phase1_steps = max(1, int(s2_fade_time * 10))
        if s2_phase1_steps > total_steps: s2_phase1_steps = total_steps
        s2_phase2_steps = max(1, total_steps - s2_phase1_steps)

        if target == 0:
            self.send_raw("on")
        elif target == 1:
            self.send_raw("1 on")
        elif target == 2:
            self.send_raw("2 on")
        
        start_rgb1 = (255, 255, 255)
        start_rgb2 = (255, 255, 255)
        
        target_rgb1 = self.scn_s1_color
        target_rgb2 = self.scn_s2_color

        def anim_step(step):
            if not self.running or not self.motion_anim_active:
                return
            
            if use_s1:
                if step <= s1_phase1_steps:
                    t1 = step / s1_phase1_steps
                    r1 = int(start_rgb1[0] + (target_rgb1[0] - start_rgb1[0]) * t1)
                    g1 = int(start_rgb1[1] + (target_rgb1[1] - start_rgb1[1]) * t1)
                    b1 = int(start_rgb1[2] + (target_rgb1[2] - start_rgb1[2]) * t1)
                    bright1 = 100
                else:
                    t1 = (step - s1_phase1_steps) / s1_phase2_steps
                    r1, g1, b1 = target_rgb1
                    bright1 = int(100 * (1.0 - t1))
                factor1 = bright1 / 100.0
                self.send_raw(f"1 rgb {int(r1*factor1)} {int(g1*factor1)} {int(b1*factor1)}")
            else:
                r1, g1, b1, bright1 = 0, 0, 0, 0

            if use_s2:
                if step <= s2_phase1_steps:
                    t2 = step / s2_phase1_steps
                    r2 = int(start_rgb2[0] + (target_rgb2[0] - start_rgb2[0]) * t2)
                    g2 = int(start_rgb2[1] + (target_rgb2[1] - start_rgb2[1]) * t2)
                    b2 = int(start_rgb2[2] + (target_rgb2[2] - start_rgb2[2]) * t2)
                    bright2 = 100
                else:
                    t2 = (step - s2_phase1_steps) / s2_phase2_steps
                    r2, g2, b2 = target_rgb2
                    bright2 = int(100 * (1.0 - t2))
                factor2 = bright2 / 100.0
                self.send_raw(f"2 rgb {int(r2*factor2)} {int(g2*factor2)} {int(b2*factor2)}")
            else:
                r2, g2, b2, bright2 = 0, 0, 0, 0

            tgt = self.target_var.get()
            if use_s1 and (tgt in (0, 1) or not use_s2):
                show_r, show_g, show_b, show_bright = r1, g1, b1, bright1
            elif use_s2:
                show_r, show_g, show_b, show_bright = r2, g2, b2, bright2
            else:
                show_r, show_g, show_b, show_bright = r1, g1, b1, bright1

            if tgt in (0, 1, 2):
                self.updating_ui = True
                self.r_var.set(show_r)
                self.g_var.set(show_g)
                self.b_var.set(show_b)
                self.brightness_var.set(max(1, show_bright))
                self.lbl_r.config(text=str(show_r))
                self.lbl_g.config(text=str(show_g))
                self.lbl_b.config(text=str(show_b))
                self.lbl_bright.config(text=f"{show_bright}%")
                self.updating_ui = False
            
            if step < total_steps:
                self.motion_anim_id = self.root.after(100, anim_step, step + 1)
            else:
                if target == 0:
                    self.send_raw("off")
                elif target == 1:
                    self.send_raw("1 off")
                elif target == 2:
                    self.send_raw("2 off")
                self.log("🏁 [Автоматика] Сценарий завершён.")
                self.motion_anim_id = None
                self.motion_anim_active = False

        self.motion_anim_id = self.root.after(0, anim_step, 0)

    def on_target_changed(self, *args):
        self.cancel_fade()
        
        t = self.target_var.get()
        idx = 0 if t == 0 else t - 1
        state = self.strip_states[idx]
        
        self.updating_ui = True
        self.power_var.set(state["power"])
        self.brightness_var.set(state["bright"])
        self.r_var.set(state["r"])
        self.g_var.set(state["g"])
        self.b_var.set(state["b"])
        self.cct_var.set(state.get("cct", 30))
        
        self.lbl_bright.config(text=f"{state['bright']}%")
        self.lbl_r.config(text=str(state["r"]))
        self.lbl_g.config(text=str(state["g"]))
        self.lbl_b.config(text=str(state["b"]))
        self.updating_ui = False
        self.save_config()

    def update_states(self, **kwargs):
        t = self.target_var.get()
        targets = [0, 1] if t == 0 else [t - 1]
        for i in targets:
            for k, v in kwargs.items():
                self.strip_states[i][k] = v

    def get_target_prefix(self):
        t = self.target_var.get()
        if t == 1: return "1 "
        if t == 2: return "2 "
        if t and int(t) > 2: return f"{int(t)} "
        return ""

    def cancel_fade(self):
        if self.fade_after_id:
            self.root.after_cancel(self.fade_after_id)
            self.fade_after_id = None

    def fade_to(self, target_r, target_g, target_b, update_cct=False):
        self.cancel_fade()
        start_r, start_g, start_b = self.r_var.get(), self.g_var.get(), self.b_var.get()
        self.fade_step_idx = 0
        
        def execute_step():
            if not self.running or self.fade_step_idx >= self.fade_steps:
                self.fade_after_id = None
                if update_cct: self.update_states(cct=self.cct_var.get())
                self.save_config()
                return
            
            self.fade_step_idx += 1
            t = self.fade_step_idx / self.fade_steps
            r = int(start_r + (target_r - start_r) * t)
            g = int(start_g + (target_g - start_g) * t)
            b = int(start_b + (target_b - start_b) * t)
            
            self.update_states(r=r, g=g, b=b)
            self.send_rgb_to_hardware(r, g, b)
            
            self.updating_ui = True
            self.r_var.set(r)
            self.g_var.set(g)
            self.b_var.set(b)
            self.lbl_r.config(text=str(r))
            self.lbl_g.config(text=str(g))
            self.lbl_b.config(text=str(b))
            self.updating_ui = False
            
            self.fade_after_id = self.root.after(30, execute_step)
        execute_step()

    def on_cct_change(self, event=None):
        if self.updating_ui: return
        self.cancel_motion_anim()
        t = self.cct_var.get() / 100.0
        r = int(255 + (190 - 255) * t)
        g = int(160 + (220 - 160) * t)
        b = int(60 + (255 - 60) * t)
        
        self.update_states(power=True)
        self.power_var.set(True)
        self.fade_to(r, g, b, update_cct=True)

    def on_color_change(self, event=None):
        if self.updating_ui: return
        self.cancel_motion_anim()
        self.cancel_fade()
        
        r, g, b = self.r_var.get(), self.g_var.get(), self.b_var.get()
        self.update_states(r=r, g=g, b=b, power=True)
        self.power_var.set(True)
        
        self.lbl_r.config(text=str(r))
        self.lbl_g.config(text=str(g))
        self.lbl_b.config(text=str(b))
        self.send_rgb_to_hardware(r, g, b)
        self.save_config()

    def apply_preset(self, rgb):
        self.cancel_motion_anim()
        self.cancel_voice_anim()
        self.update_states(power=True)
        self.power_var.set(True)
        self.send_power_state() 
        self.fade_to(rgb[0], rgb[1], rgb[2])

    def send_rgb_to_hardware(self, r, g, b):
        if not self.connected or not self.power_var.get(): return
        factor = self.brightness_var.get() / 100.0
        sr, sg, sb = int(r * factor), int(g * factor), int(b * factor)
        self.send_raw(f"{self.get_target_prefix()}rgb {sr} {sg} {sb}")

    def send_power_state(self):
        if not self.connected: return
        prefix = self.get_target_prefix()
        if not self.power_var.get():
            self.send_raw(f"{prefix}off")
        else:
            self.send_raw(f"{prefix}on")
            self.send_rgb_to_hardware(self.r_var.get(), self.g_var.get(), self.b_var.get())
        
        self.update_states(power=self.power_var.get())
        self.save_config()

    def toggle_power(self):
        self.power_var.set(not self.power_var.get())
        self.send_power_state()

    def on_brightness_change(self, event=None):
        if self.updating_ui: return
        self.cancel_motion_anim()
        b = self.brightness_var.get()
        self.lbl_bright.config(text=f"{b}%")
        self.update_states(bright=b)
        self.send_rgb_to_hardware(self.r_var.get(), self.g_var.get(), self.b_var.get())
        self.save_config()

    def ui_log(self, msg):
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, msg + "\n")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def log(self, msg):
        self.root.after(0, self.ui_log, msg)

    def update_port_ui(self, text, color):
        self.lbl_port.config(text=text, foreground=color)

    def update_status_ui(self, s1, s2):
        self.lbl_s1.config(text=f"Лента #1: {s1}", foreground="#00ff00" if s1 == "ONLINE" else "red")
        self.lbl_s2.config(text=f"Лента #2: {s2}", foreground="#00ff00" if s2 == "ONLINE" else "red")

    # --- АВТООПРЕДЕЛЕНИЕ ПЛАТЫ И СКОРОСТИ ---
    @staticmethod
    def _port_score(port_info):
        """Чем выше оценка, тем вероятнее, что это COM-порт нужной платы."""
        text = " ".join(filter(None, (
            port_info.description,
            getattr(port_info, "manufacturer", "") or "",
            getattr(port_info, "product", "") or "",
        ))).lower()

        # Bluetooth-порты, встроенные COM-порты материнской платы и прочие
        # виртуальные модемы не трогаем.
        if "bluetooth" in text or "communications port" in text:
            return -100

        score = 0
        if port_info.vid == 0x303A:
            score += 30  # нативный USB ESP32-S3
        elif port_info.vid in KNOWN_VIDS:
            score += 10
        for token in ("esp32", "espressif", "usb jtag", "usb serial",
                      "cdc", "ch340", "ch341", "ch342", "ch343", "cp210"):
            if token in text:
                score += 5
        return score

    @staticmethod
    def _probe_board(ser, timeout=PROBE_TIMEOUT):
        """Проверяет, что на порту именно наша плата: шлёт status и ждёт [STATUS]."""
        try:
            ser.reset_input_buffer()
        except Exception:
            return False

        deadline = time.monotonic() + timeout
        next_ping = 0.0
        buf = b""
        while time.monotonic() < deadline:
            now = time.monotonic()
            if now >= next_ping:
                try:
                    ser.write(b"status\n")
                    ser.flush()
                except Exception:
                    return False
                next_ping = now + 0.2

            try:
                chunk = ser.read(ser.in_waiting or 1)
            except Exception:
                return False
            if chunk:
                buf += chunk
                if STATUS_MARKER.encode() in buf or READY_MARKER.encode() in buf:
                    return True
        return False

    def _candidate_ports(self):
        """Порядок проверки: принудительный, последний удачный, затем по оценке."""
        ports = list(serial.tools.list_ports.comports())
        plausible = [p for p in ports if self._port_score(p) >= 0]
        plausible.sort(key=self._port_score, reverse=True)

        ordered = []
        if FORCED_PORT:
            ordered.append(FORCED_PORT)
        if self.last_port:
            ordered.append(self.last_port)
        ordered.extend(p.device for p in plausible)

        result = []
        for device in ordered:
            if device and device not in result:
                result.append(device)
        return result

    def detect_board(self):
        """Ищет плату среди COM-портов и подбирает максимальную рабочую скорость.

        Возвращает (порт, скорость, открытый Serial) или (None, None, None).
        Плата считается найденной только после ответа [STATUS] на команду status,
        поэтому случайный COM-порт или Bluetooth-модем не будут выбраны.
        """
        bauds = list(BAUD_CANDIDATES)
        if self.last_baud in bauds:
            bauds.remove(self.last_baud)
            bauds.insert(0, self.last_baud)

        for device in self._candidate_ports():
            for baud in bauds:
                if not self.running:
                    return None, None, None
                s = None
                try:
                    s = serial.Serial(device, baud, timeout=0.1, write_timeout=0.5)
                    if self._probe_board(s):
                        try:
                            s.reset_input_buffer()
                        except Exception:
                            pass
                        self.last_port = device
                        self.last_baud = baud
                        if not self.running:
                            try: s.close()
                            except: pass
                            return None, None, None
                        self.root.after(0, self.update_port_ui,
                                        f"Порт: {device} @ {baud} бод", "#00ff00")
                        return device, baud, s
                except Exception:
                    pass
                if s is not None:
                    try:
                        s.close()
                    except Exception:
                        pass
            if not self.running:
                return None, None, None
            self.root.after(0, self.update_port_ui,
                            f"Проверен {device}: это не плата", "#ffaa00")
        return None, None, None

    def maybe_raise_baudrate(self):
        """Просит прошивку перейти на повышенную скорость и переподключается."""
        if self.baudrate is None or self.baudrate >= NEGOTIATED_BAUD:
            return
        if self._baud_raise_failed:
            return

        self.log(f"⬆️ Запрос скорости {NEGOTIATED_BAUD} бод...")
        self.send_raw(f"baud {NEGOTIATED_BAUD}")

        ack = False
        deadline = time.monotonic() + BAUD_ACK_TIMEOUT
        while time.monotonic() < deadline:
            with self.lock:
                ser = self.ser
            if ser is None:
                return
            try:
                if ser.in_waiting:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if line:
                        self.log(line)
                        if "[BAUD] OK" in line:
                            ack = True
                            break
            except Exception:
                return
            time.sleep(0.02)

        if not ack:
            self._baud_raise_failed = True
            self.log("⚠️ Плата не подтвердила смену скорости, остаюсь на текущей")
            return

        time.sleep(0.25)
        with self.lock:
            old_ser = self.ser
            self.ser = None
            self.connected = False
        if old_ser is not None:
            try:
                old_ser.close()
            except Exception:
                pass

        time.sleep(0.2)
        if not self.running:
            return
        new_ser = None
        try:
            new_ser = serial.Serial(self.port, NEGOTIATED_BAUD,
                                    timeout=0.1, write_timeout=0.5)
            if self._probe_board(new_ser, timeout=2.0):
                try:
                    new_ser.reset_input_buffer()
                except Exception:
                    pass
                with self.lock:
                    self.ser = new_ser
                    self.connected = True
                    self.baudrate = NEGOTIATED_BAUD
                    self.last_baud = NEGOTIATED_BAUD
                if not self.running:
                    try: new_ser.close()
                    except: pass
                    with self.lock:
                        self.ser = None
                        self.connected = False
                    return
                self.root.after(0, self.update_port_ui,
                                f"Порт: {self.port} @ {NEGOTIATED_BAUD} бод", "#00ff00")
                self.log(f"✅ Скорость повышена до {NEGOTIATED_BAUD} бод")
                self.save_config()
                self.send_raw("status")
                return
        except Exception as e:
            self.log(f"⚠️ Не удалось открыть {NEGOTIATED_BAUD} бод: {e}")

        if new_ser is not None:
            try:
                new_ser.close()
            except Exception:
                pass
        self.last_baud = NEGOTIATED_BAUD
        self._baud_raise_failed = True
        self.log(f"⚠️ Переподключаюсь на {NEGOTIATED_BAUD} бод...")

    def _on_found_device(self, mac, rssi=None, name=""):
        def _do():
            mac = (mac or "").strip().lower()
            if not mac:
                return
            for d in self.found_devices:
                if d.get('mac') == mac:
                    d['rssi'] = rssi
                    d['name'] = name
                    break
            else:
                self.found_devices.append({'mac': mac, 'rssi': rssi, 'name': name})
            values = [f"{d['mac']}  ({d.get('rssi','?')} dBm)  {d.get('name','')}".strip() for d in self.found_devices]
            if hasattr(self, 'found_combo'):
                self.found_combo['values'] = values
                if values and not self.found_combo.get():
                    self.found_combo.current(len(values)-1)
        try:
            self.root.after(0, _do)
        except Exception:
            pass

    def bind_found_device(self, slot):
        if not hasattr(self, 'found_combo'):
            return
        sel = self.found_combo.get().strip()
        if not sel:
            self._devices_log("[UI] Сначала выбери устройство из списка")
            return
        mac = sel.split()[0].strip()
        self._devices_log(f"[UI] Привязка {mac} -> слот #{slot}")
        self.send_raw(f"mac {slot} {mac}")

    def request_mac_show(self):
        self._devices_log("[UI] Запрос MAC...")
        self.send_raw("mac show")

    def _devices_log(self, text):
        def _do():
            try:
                if not hasattr(self, 'devices_text'):
                    return
                self.devices_text.config(state=tk.NORMAL)
                self.devices_text.insert(tk.END, text + "\n")
                self.devices_text.see(tk.END)
                self.devices_text.config(state=tk.DISABLED)
            except Exception:
                pass
        try:
            self.root.after(0, _do)
        except Exception:
            pass

    def scan_devices(self):
        self._devices_log("[UI] Запрос BLE-сканирования...")
        self.send_raw("scan")

    def request_status_json(self):
        self._devices_log("[UI] Запрос status json...")
        self.send_raw("status json")

    def clear_devices_log(self):
        try:
            self.devices_text.config(state=tk.NORMAL)
            self.devices_text.delete("1.0", tk.END)
            self.devices_text.config(state=tk.DISABLED)
        except Exception:
            pass

    def send_raw(self, cmd):
        with self.lock:
            if self.connected and self.ser:
                try:
                    self.ser.write((cmd + "\n").encode("utf-8"))
                    if cmd != "status":
                        debug_log("SERIAL", f"> {cmd}")
                except Exception:
                    pass
            elif cmd != "status":
                debug_log("SERIAL", f"(нет связи) {cmd}")

    def reconnect_serial(self):
        """Ручное переподключение: сбрасывает текущее соединение, worker сам поднимет заново."""
        with self.lock:
            old_ser = self.ser
            self.ser = None
            self.connected = False
        if old_ser is not None:
            try:
                old_ser.close()
            except Exception:
                pass
        self.update_port_ui("Порт: переподключение...", "#ffaa00")
        self.update_status_ui("OFFLINE", "OFFLINE")
        self.log("🔌 Переподключение по запросу пользователя")

    def serial_worker(self):
        last_status_req = 0
        while self.running:
            if not self.connected or self.ser is None:
                device, baud, ser_obj = self.detect_board()
                if ser_obj is not None:
                    with self.lock:
                        self.ser = ser_obj
                        self.connected = True
                        self.port = device
                        self.baudrate = baud
                    self.log(f"✅ Плата найдена: {device} @ {baud} бод")
                    debug_log("PORT", f"подключено {device} @ {baud}")
                    self.save_config()
                    last_status_req = 0
                    self.send_raw("status")
                    time.sleep(0.1)
                    self.maybe_raise_baudrate()
                else:
                    self.root.after(0, self.update_port_ui,
                                    "Плата ESP32 не найдена", "red")
                    time.sleep(DETECT_COOLDOWN)
                continue

            try:
                with self.lock:
                    ser = self.ser
                if ser is None:
                    time.sleep(0.05)
                    continue
                if ser.in_waiting:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if line:
                        self.parse_line(line)
                if time.time() - last_status_req > 4.0:
                    last_status_req = time.time()
                    self.send_raw("status")
                time.sleep(0.02)
            except Exception:
                with self.lock:
                    ser = self.ser
                    self.ser = None
                    self.connected = False
                if ser:
                    try: ser.close()
                    except: pass
                debug_log("PORT", "связь потеряна")
                self.root.after(0, self.update_port_ui, "Связь потеряна", "red")
                self.root.after(0, self.update_status_ui, "OFFLINE", "OFFLINE")

    def parse_line(self, line):
        if line and not line.startswith("[STATUS]"):
            debug_log("BOARD", line)

        # строки для вкладки "Устройства"
        if line.startswith("[FOUND]"):
            # формат: [FOUND] <idx> <mac> <rssi> <name...>
            parts = line.split()
            if len(parts) >= 4:
                mac = parts[2]
                try:
                    rssi = int(parts[3])
                except Exception:
                    rssi = None
                name = " ".join(parts[4:]) if len(parts) > 4 else ""
                self._on_found_device(mac, rssi, name)
            self._devices_log(line)
        if line.startswith("[SCAN]") or line.startswith("[MAC]") or line.startswith("[INFO]") or line.startswith("[PONG]") or line.startswith("[BLE]"):
            self._devices_log(line)
        elif line.startswith("{") and '"type"' in line:
            self._devices_log(line)

        if line.startswith("[STATUS]"):
            p1 = "#1: ONLINE" in line
            p2 = "#2: ONLINE" in line
            self.root.after(0, self.update_status_ui, "ONLINE" if p1 else "OFFLINE", "ONLINE" if p2 else "OFFLINE")
            self._devices_log(line)
        
        elif "-> [BUTTON] Нажатие: подсветка ВКЛ" in line:
            self.log("🔘 Физическая кнопка нажата (ВКЛ). Возврат к ручным настройкам.")
            self.cancel_motion_anim()
            self.cancel_voice_anim()
            self.cancel_fade()
            self.strip_states[0]["power"] = True
            self.strip_states[1]["power"] = True
            self.root.after(0, self.restore_manual_states)
            
        elif "-> [BUTTON] Нажатие: подсветка ВЫКЛ" in line:
            self.log("🔘 Физическая кнопка нажата (ВЫКЛ).")
            self.cancel_motion_anim()
            self.cancel_voice_anim()
            self.cancel_fade()
            self.strip_states[0]["power"] = False
            self.strip_states[1]["power"] = False
            self.root.after(0, self.on_target_changed)
            
        else:
            self.log(line)

    def start_serial_thread(self):
        t = threading.Thread(target=self.serial_worker, daemon=True)
        t.start()

    def setup_tray(self):
        image = Image.new('RGB', (64, 64), color=(30, 30, 30))
        draw = ImageDraw.Draw(image)
        draw.rectangle([16, 16, 48, 48], fill=(255, 190, 110))
        menu = pystray.Menu(
            pystray.MenuItem("Показать", self.show_window, default=True),
            pystray.MenuItem("Выход", self.on_close)
        )
        self.tray_icon = pystray.Icon("LED Hub", image, "ESP32 LED Hub", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def show_window(self):
        self.root.deiconify()
        self.root.lift()

    def on_close(self):
        self.running = False
        self.cancel_fade()
        self.cancel_motion_anim()
        self.cancel_voice_anim()
        self.stop_voice_listening()
        if HOTKEY_AVAILABLE:
            keyboard.unhook_all()
        if TRAY_AVAILABLE and hasattr(self, 'tray_icon'):
            self.tray_icon.stop()
        with self.lock:
            ser = self.ser
            self.ser = None
            self.connected = False
        if ser:
            try: ser.close()
            except: pass
        self.save_config()
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = LEDHubGUI(root)
    root.mainloop()