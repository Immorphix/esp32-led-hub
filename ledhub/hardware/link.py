"""Serial-соединение с платой: поиск, чтение, отправка.

Слой знает про pyserial и протокол, но не про UI: наружу отдаёт события
и снимки состояния через колбэки. Вызываются из рабочего потока.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

import serial
from serial.tools import list_ports as serial_list_ports

from ..hardware import ports as portlib
from ..hardware.protocol import BoardEvent, parse_line

BAUD_CANDIDATES = (2000000, 1500000, 921600, 460800, 230400, 115200, 57600)
NEGOTIATED_BAUD = 921600
PROBE_TIMEOUT = 2.0
PROBE_PING_INTERVAL = 0.2
DETECT_COOLDOWN = 10.0
STATUS_INTERVAL = 4.0
READ_TIMEOUT = 0.1
BAUD_ACK_TIMEOUT = 1.5

STATUS_MARKER = b"[STATUS]"
READY_MARKER = b"[READY]"
BAUD_OK_MARKER = b"[BAUD] OK"


@dataclass(frozen=True)
class LinkState:
    """Снимок состояния соединения для UI."""

    connected: bool
    port: str | None = None
    baud: int | None = None
    message: str = ""


def baud_order(last_baud: int | None) -> list[int]:
    """Порядок скоростей: последняя удачная — первой, затем стандартные."""
    bauds = list(BAUD_CANDIDATES)
    if last_baud in bauds:
        bauds.remove(last_baud)
        bauds.insert(0, last_baud)
    return bauds


def list_ports() -> list[portlib.PortInfo]:
    """pyserial -> наш PortInfo (для чистого выбора порта)."""
    result = []
    for info in serial_list_ports.comports():
        result.append(
            portlib.PortInfo(
                device=info.device,
                description=info.description or "",
                manufacturer=info.manufacturer or "",
                product=info.product or "",
                vid=info.vid,
                pid=info.pid,
            )
        )
    return result


def probe_board(ser, timeout: float = PROBE_TIMEOUT, ping_interval: float = PROBE_PING_INTERVAL) -> bool:
    """Пингуем `status`, ждём [STATUS] или [READY]. Работает с любым объектом-подделкой."""
    try:
        ser.reset_input_buffer()
    except Exception:  # noqa: BLE001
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
            except Exception:  # noqa: BLE001
                return False
            next_ping = now + ping_interval
        try:
            chunk = ser.read(ser.in_waiting or 1)
        except Exception:  # noqa: BLE001
            return False
        if chunk:
            buf += chunk
            if STATUS_MARKER in buf or READY_MARKER in buf:
                return True
    return False


GATEWAY_NODES_MARKER = b"[NODES]"
GATEWAY_PROBE_TIMEOUT = 0.9
GATEWAY_PROBE_INTERVAL = 0.2


def detect_gateway(ser, timeout: float = GATEWAY_PROBE_TIMEOUT, interval: float = GATEWAY_PROBE_INTERVAL) -> bool:
    """True, если плата ответила на команду `nodes` (это шлюз, а не узел)."""
    try:
        ser.reset_input_buffer()
    except Exception:  # noqa: BLE001
        return False

    deadline = time.monotonic() + timeout
    next_ping = 0.0
    buf = b""
    while time.monotonic() < deadline:
        now = time.monotonic()
        if now >= next_ping:
            try:
                ser.write(b"nodes\n")
                ser.flush()
            except Exception:  # noqa: BLE001
                return False
            next_ping = now + interval
        try:
            chunk = ser.read(ser.in_waiting or 1)
        except Exception:  # noqa: BLE001
            return False
        if chunk:
            buf += chunk
            if GATEWAY_NODES_MARKER in buf:
                return True
    return False


def looks_busy(exc: Exception) -> bool:
    """Порт занят другим приложением (Windows отдаёт PermissionError)."""
    chain: list[BaseException] = [exc]
    cause = exc.__cause__ or exc.__context__
    while cause is not None and cause not in chain:
        chain.append(cause)
        cause = cause.__cause__ or cause.__context__
    text = " ".join(str(item).lower() for item in chain)
    return (
        "permission" in text
        or "access is denied" in text
        or "отказано в доступе" in text
        or "winerror 5" in text
    )


def prepare_port(ser) -> None:
    """CH343: DTR->GPIO0, RTS->EN. Отпускаем GPIO0 и перезагружаем в run-режим."""
    try:
        ser.dtr = False
        ser.rts = True
        time.sleep(0.15)
        ser.rts = False
    except Exception:  # noqa: BLE001
        pass


class SerialLink:
    """Фоновый поток: ищет плату, читает строки, шлёт команды."""

    def __init__(
        self,
        on_event: Callable[[BoardEvent], None],
        on_state: Callable[[LinkState], None],
        *,
        forced_port: str | None = None,
        last_port: str | None = None,
        last_baud: int | None = None,
        logger: Callable[[str], None] | None = None,
    ) -> None:
        self._on_event = on_event
        self._on_state = on_state
        self._logger = logger or (lambda _msg: None)
        self.forced_port = forced_port
        self.last_port = last_port
        self.last_baud = last_baud

        self._serial: serial.Serial | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._running = threading.Event()
        self._connected = False
        self._baud_raise_failed = False
        self._negotiating = False
        self._last_status_sent = 0.0
        self._state = LinkState(False)

    # --- публичный API ---

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def state(self) -> LinkState:
        return self._state

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._running.set()
        self._thread = threading.Thread(target=self._worker, name="serial-link", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._running.clear()
        if self._thread:
            self._thread.join(timeout)
        self._close()

    def reconnect(self) -> None:
        self._log("Переподключение по запросу")
        self._drop("Порт: переподключение...")

    def send(self, command: str) -> bool:
        """Отправляет строку. False — нет связи."""
        with self._lock:
            ser = self._serial
            if not ser or not self._connected or self._negotiating:
                if command not in ("status", "status json"):
                    self._log(f"(нет связи) {command}")
                return False
            try:
                ser.write((command + "\n").encode("utf-8"))
            except Exception:  # noqa: BLE001
                return False
        if command not in ("status", "status json"):
            self._log(f"> {command}")
        return True

    # --- внутреннее ---

    def _log(self, message: str) -> None:
        self._logger(message)

    def _emit_state(self, state: LinkState) -> None:
        self._state = state
        try:
            self._on_state(state)
        except Exception:  # noqa: BLE001
            pass

    def _drop(self, message: str) -> None:
        with self._lock:
            ser, self._serial = self._serial, None
            self._connected = False
        if ser is not None:
            try:
                ser.dtr = False
                ser.rts = False
            except Exception:  # noqa: BLE001
                pass
            try:
                ser.close()
            except Exception:  # noqa: BLE001
                pass
        self._emit_state(LinkState(False, message=message))

    def _close(self) -> None:
        with self._lock:
            ser, self._serial = self._serial, None
            self._connected = False
        if ser is not None:
            try:
                ser.dtr = False
                ser.rts = False
            except Exception:  # noqa: BLE001
                pass
            try:
                ser.close()
            except Exception:  # noqa: BLE001
                pass

    def _connect_serial(self, ser, device: str, baud: int) -> None:
        with self._lock:
            self._serial = ser
            self._connected = True
        self.last_port = device
        self.last_baud = baud
        self._baud_raise_failed = False
        self._emit_state(LinkState(True, device, baud, f"Порт: {device} @ {baud} бод"))
        self.send("status")
        self._maybe_raise_baudrate()

    def _detect(self) -> bool:
        order = portlib.candidate_order(list_ports(), self.forced_port, self.last_port)
        fallback: tuple[str, int, object] | None = None
        for device in order:
            if not self._running.is_set():
                if fallback is not None:
                    try:
                        fallback[2].close()
                    except Exception:  # noqa: BLE001
                        pass
                return False
            opened = False
            busy = False
            responded = False
            for baud in baud_order(self.last_baud):
                if not self._running.is_set():
                    if fallback is not None:
                        try:
                            fallback[2].close()
                        except Exception:  # noqa: BLE001
                            pass
                    return False
                try:
                    ser = serial.Serial(device, baud, timeout=READ_TIMEOUT, write_timeout=0.5)
                except Exception as exc:  # noqa: BLE001
                    busy = busy or looks_busy(exc)
                    continue
                opened = True
                prepare_port(ser)
                time.sleep(0.6)
                if probe_board(ser):
                    responded = True
                    if detect_gateway(ser):
                        if fallback is not None:
                            try:
                                fallback[2].close()
                            except Exception:  # noqa: BLE001
                                pass
                            fallback = None
                        self._connect_serial(ser, device, baud)
                        return True
                    if fallback is None:
                        fallback = (device, baud, ser)
                    else:
                        try:
                            ser.close()
                        except Exception:  # noqa: BLE001
                            pass
                    break
                try:
                    ser.close()
                except Exception:  # noqa: BLE001
                    pass
            if not opened:
                reason = "занят другим приложением" if busy else "недоступен"
                self._emit_state(LinkState(False, message=f"{device}: {reason}"))
            elif not responded:
                self._emit_state(LinkState(False, message=f"{device}: плата не ответила"))
        if fallback is not None:
            self._connect_serial(fallback[2], fallback[0], fallback[1])
            return True
        self._emit_state(
            LinkState(
                False,
                message=(
                    "Плата ESP32 не найдена. Проверьте USB-кабель (нужен с передачей данных), "
                    "установите драйвер CH343 и закройте программы, использующие COM-порт."
                ),
            )
        )
        return False

    def _maybe_raise_baudrate(self) -> None:
        ser = self._serial
        if self._baud_raise_failed or self.last_baud == NEGOTIATED_BAUD or ser is None:
            return
        with self._lock:
            self._negotiating = True
        try:
            try:
                ser.write(f"baud {NEGOTIATED_BAUD}\n".encode("utf-8"))
                ser.flush()
            except Exception:  # noqa: BLE001
                self._baud_raise_failed = True
                return

            deadline = time.monotonic() + BAUD_ACK_TIMEOUT
            buf = b""
            while time.monotonic() < deadline:
                try:
                    chunk = ser.read(ser.in_waiting or 1)
                except Exception:  # noqa: BLE001
                    break
                if chunk:
                    buf += chunk
                    if BAUD_OK_MARKER in buf:
                        break
            else:
                self._baud_raise_failed = True
                return

            if BAUD_OK_MARKER not in buf:
                self._baud_raise_failed = True
                return

            device = self.last_port
            try:
                ser.close()
            except Exception:  # noqa: BLE001
                pass
            try:
                new_ser = serial.Serial(device, NEGOTIATED_BAUD, timeout=READ_TIMEOUT, write_timeout=0.5)
            except Exception:  # noqa: BLE001
                self._baud_raise_failed = True
                self._drop("Не удалось открыть порт на высокой скорости")
                return
            prepare_port(new_ser)
            time.sleep(0.6)
            if not probe_board(new_ser):
                try:
                    new_ser.close()
                except Exception:  # noqa: BLE001
                    pass
                self._baud_raise_failed = True
                self._drop("Плата не ответила на высокой скорости")
                return
            with self._lock:
                self._serial = new_ser
                self._connected = True
            self.last_baud = NEGOTIATED_BAUD
            self._emit_state(LinkState(True, device, NEGOTIATED_BAUD, f"Порт: {device} @ {NEGOTIATED_BAUD} бод"))
        finally:
            with self._lock:
                self._negotiating = False
        self.send("status")

    def _worker(self) -> None:
        while self._running.is_set():
            if not self._connected:
                if not self._detect():
                    time.sleep(DETECT_COOLDOWN)
                continue

            ser = self._serial
            if ser is None:
                continue
            try:
                waiting = ser.in_waiting
                if waiting:
                    raw = ser.readline()
                    line = raw.decode("utf-8", "replace").strip("\r\n")
                    for event in parse_line(line):
                        self._on_event(event)
                else:
                    time.sleep(0.005)
                if time.monotonic() - self._last_status_sent > STATUS_INTERVAL:
                    self.send("status")
                    self._last_status_sent = time.monotonic()
            except Exception as exc:  # noqa: BLE001
                self._log(f"Связь потеряна: {exc}")
                self._drop("Ленты: OFFLINE")
