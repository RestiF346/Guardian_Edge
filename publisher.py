"""
Guardian Edge - TESAIoT MQTT publisher.

Server-TLS today, mutual TLS once OPTIGA enrolment is done onsite.
Config values come straight from the TESAIoT technical manual:
    broker  mqtt.tesaiot.com : 8884
    pub     device/{DEVICE_ID}/telemetry
    sub     device/{DEVICE_ID}/commands/#
    QoS 1, keep-alive 180 s
"""

import ssl, json, time, threading


class Publisher:
    def __init__(self, cfg, on_command=None):
        import paho.mqtt.client as mqtt
        self.cfg = cfg
        self.dev = cfg["device_id"]
        self.topic_pub = f"device/{self.dev}/telemetry"
        self.topic_sub = f"device/{self.dev}/commands/#"
        self.on_command = on_command
        self.connected = False
        self._lock = threading.Lock()

        self.c = mqtt.Client(client_id=self.dev, protocol=mqtt.MQTTv311)
        self.c.username_pw_set(self.dev, cfg["password"])

        if cfg.get("mutual_tls"):
            # after OPTIGA enrolment: certificate lives in the secure element,
            # this path is for the exported public cert + a host-side key file
            self.c.tls_set(ca_certs=cfg["ca_file"],
                           certfile=cfg.get("cert_file"),
                           keyfile=cfg.get("key_file"),
                           tls_version=ssl.PROTOCOL_TLS_CLIENT)
        else:
            self.c.tls_set(ca_certs=cfg["ca_file"],
                           tls_version=ssl.PROTOCOL_TLS_CLIENT)

        self.c.on_connect = self._on_connect
        self.c.on_disconnect = self._on_disconnect
        self.c.on_message = self._on_message

    # ---------------- callbacks ----------------
    def _on_connect(self, client, userdata, flags, rc, properties=None):
        self.connected = (rc == 0)
        if self.connected:
            client.subscribe(self.topic_sub, qos=1)
            print(f"[mqtt] connected, subscribed to {self.topic_sub}")
        else:
            print(f"[mqtt] connect failed rc={rc}")

    def _on_disconnect(self, client, userdata, rc, properties=None):
        self.connected = False
        print("[mqtt] disconnected")

    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode())
        except Exception:
            payload = {"raw": msg.payload.decode("utf-8", "ignore")}
        if self.on_command:
            self.on_command(msg.topic, payload)

    # ---------------- api ----------------
    def start(self):
        try:
            self.c.connect(self.cfg.get("broker", "mqtt.tesaiot.com"),
                           int(self.cfg.get("port", 8884)), keepalive=180)
            self.c.loop_start()
            return True
        except Exception as e:
            print(f"[mqtt] start failed: {e}")
            return False

    def stop(self):
        try:
            self.c.loop_stop()
            self.c.disconnect()
        except Exception:
            pass

    def publish(self, payload):
        """Returns True only if the broker actually accepted it."""
        if not self.connected:
            return False
        try:
            with self._lock:
                r = self.c.publish(self.topic_pub, json.dumps(payload), qos=1)
            r.wait_for_publish(timeout=5)
            return r.is_published()
        except Exception as e:
            print(f"[mqtt] publish failed: {e}")
            return False


class NullPublisher:
    """Stand-in for when you have no credentials yet. Always offline,
    so the queue path gets exercised - which is exactly what you want
    to test before the competition."""
    connected = False

    def start(self):
        print("[mqtt] NullPublisher - running offline, events will queue")
        return True

    def stop(self):
        pass

    def publish(self, payload):
        return False
