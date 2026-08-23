"""
Guardian Edge - link to the drive base (IPST-SE over its own USB port).

Deliberately separate from the sensor path: the TESA board keeps its serial
port to Bitstream Studio, and the motor controller has its own. Motor noise
never reaches the sensor bus.

Failure here can never stop the patrol - every call is guarded.
"""

import threading


class RobotBase:
    def __init__(self, cfg):
        cfg = cfg or {}
        self.port = cfg.get("port", "")
        self.baud = int(cfg.get("baud", 9600))
        self.enabled = bool(cfg.get("enabled")) and self.port and not self.port.startswith("<")
        self.ser = None
        self._lock = threading.Lock()

        if not self.enabled:
            print("[robot] disabled - set robot.port in config.json to enable")
            return
        try:
            import serial
            self.ser = serial.Serial(self.port, self.baud, timeout=1)
            import time
            time.sleep(2)                 # Arduino resets when the port opens
            self._drain()
            print(f"[robot] connected on {self.port}")
        except Exception as e:
            print(f"[robot] could not open {self.port}: {e}")
            self.enabled = False

    def _drain(self):
        try:
            while self.ser.in_waiting:
                self.ser.readline()
        except Exception:
            pass

    def send(self, cmd):
        """Send one command. Returns the reply line, or '' on failure."""
        if not self.enabled or self.ser is None:
            return ""
        try:
            with self._lock:
                self.ser.write((cmd.strip() + "\n").encode())
                self.ser.flush()
                reply = self.ser.readline().decode("utf-8", "ignore").strip()
            if reply:
                print(f"[robot] {cmd} -> {reply}")
            return reply
        except Exception as e:
            print(f"[robot] send failed: {e}")
            return ""

    # ---- high level ----
    def go(self):     return self.send("GO")
    def stop(self):   return self.send("STOP")
    def left(self):   return self.send("L")
    def right(self):  return self.send("R")
    def distance(self):
        r = self.send("D")
        try:
            return float(r.split()[1])
        except Exception:
            return -1.0

    def close(self):
        try:
            if self.ser:
                self.stop()
                self.ser.close()
        except Exception:
            pass
