import json
import logging
import copy
import threading
import time
from collections import deque

import paho.mqtt.client as mqtt


LOGGER = logging.getLogger(__name__)


class MQTTPublisher:
    def __init__(
        self,
        broker,
        port,
        device_id,
        run_id,
        qos=1,
        retain=False,
        reconnect_max_seconds=60,
        publish_buffer_limit=100,
        reconnect_min_seconds=1,
    ):
        if qos != 1:
            raise ValueError("The MQTT contract requires QoS 1")
        if retain:
            raise ValueError("The MQTT contract requires retain=false")
        if publish_buffer_limit < 1:
            raise ValueError("publish_buffer_limit must be at least 1")
        if reconnect_min_seconds < 1:
            raise ValueError("reconnect_min_seconds must be at least 1")
        if reconnect_max_seconds < reconnect_min_seconds:
            raise ValueError(
                "reconnect_max_seconds must be at least reconnect_min_seconds"
            )

        self.broker = broker
        self.port = port
        self.device_id = device_id
        self.run_id = run_id
        self.qos = qos
        self.retain = retain
        self.reconnect_max_seconds = reconnect_max_seconds
        self.reconnect_min_seconds = reconnect_min_seconds
        self.publish_buffer = deque(maxlen=publish_buffer_limit)
        self._buffer_limit = publish_buffer_limit
        self._lock = threading.RLock()
        self._publish_lock = threading.Lock()
        self._connection_event = threading.Event()
        self._inflight = {}
        self._delivery_status = {}
        self._dropped_count = 0
        self.connected = False
        self.connection_status = "disconnected"
        self._closing = False
        self._loop_started = False
        client_id = f"glucose-simulator-{device_id}-{run_id}"
        if hasattr(mqtt, "CallbackAPIVersion"):
            self.client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=client_id,
            )
        else:
            self.client = mqtt.Client(client_id=client_id)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_publish = self._on_publish
        self.client.reconnect_delay_set(
            min_delay=reconnect_min_seconds,
            max_delay=min(reconnect_max_seconds, 60),
        )

    def _reason_succeeded(self, reason_code):
        if reason_code is None:
            return True
        if hasattr(reason_code, "is_failure"):
            return not reason_code.is_failure
        if hasattr(reason_code, "value"):
            return reason_code.value == 0
        return int(reason_code) == 0

    def _on_connect(self, client, userdata, flags, reason_code, *args):
        if self._reason_succeeded(reason_code):
            with self._lock:
                self.connected = True
                self.connection_status = "connected"
                self._connection_event.set()
            LOGGER.info("Connected to MQTT broker")
            self.flush_buffer()
        else:
            with self._lock:
                self.connected = False
                self.connection_status = "connection_failed"
                self._connection_event.clear()
            LOGGER.error("MQTT connection failed: %s", reason_code)

    def _on_disconnect(self, client, userdata, *args):
        if len(args) >= 2:
            reason_code = args[-2]
        elif args:
            reason_code = args[-1]
        else:
            reason_code = None
        with self._lock:
            self.connected = False
            self.connection_status = "reconnecting" if not self._closing else "disconnected"
            self._connection_event.clear()
        LOGGER.warning(
            "Disconnected from MQTT broker; reconnecting=%s; reason=%s",
            not self._closing,
            reason_code,
        )

    def _on_publish(self, client, userdata, mid, *args):
        reason_code = args[0] if args else None
        with self._lock:
            pending = self._inflight.pop(mid, None)
            if pending is None:
                return
            payload, reading_id = pending
            if self._reason_succeeded(reason_code):
                self._delivery_status[reading_id] = "broker_acknowledged"
                LOGGER.debug("Broker acknowledged reading %s", reading_id)
            else:
                self._delivery_status[reading_id] = "broker_rejected"
                LOGGER.error(
                    "Broker rejected QoS 1 publish for reading %s: %s",
                    reading_id,
                    reason_code,
                )
                if not self._closing:
                    self._enqueue_payload(payload)

    def connect(self):
        with self._lock:
            self.connection_status = "connecting"
            self._closing = False
            self._connection_event.clear()
        try:
            self.client.connect_async(self.broker, self.port, keepalive=60)
            self.client.loop_start()
            self._loop_started = True
        except Exception:
            with self._lock:
                self.connection_status = "connection_failed"
            LOGGER.exception("Failed to start MQTT connection")
            raise

    def wait_for_connection(self, timeout=10.0):
        if timeout is not None and timeout < 0:
            raise ValueError("timeout must be non-negative")
        return self._connection_event.wait(timeout)

    def get_delivery_status(self, reading_id):
        with self._lock:
            return self._delivery_status.get(reading_id, "pending")

    @property
    def dropped_message_count(self):
        with self._lock:
            return self._dropped_count

    def _enqueue_payload(self, payload):
        with self._lock:
            if len(self.publish_buffer) >= self._buffer_limit:
                dropped = self.publish_buffer.popleft()
                dropped_id = dropped.get("reading_id", "<unknown>")
                self._dropped_count += 1
                LOGGER.error(
                    "Publish buffer overflow; dropped reading %s",
                    dropped_id,
                )
            self.publish_buffer.append(copy.deepcopy(payload))

    def flush_buffer(self, allow_during_shutdown=False):
        while True:
            with self._publish_lock:
                with self._lock:
                    if not self.connected or (self._closing and not allow_during_shutdown):
                        return False
                    if not self.publish_buffer:
                        return True
                    payload = self.publish_buffer.popleft()
                reading_id = payload.get("reading_id", "<unknown>")
                try:
                    result = self.client.publish(
                        f"glucose/simulator/{self.device_id}/readings",
                        json.dumps(payload, separators=(",", ":")),
                        qos=self.qos,
                        retain=self.retain,
                    )
                except Exception:
                    LOGGER.exception(
                        "Transient local publish exception for reading %s",
                        reading_id,
                    )
                    with self._lock:
                        self.publish_buffer.appendleft(copy.deepcopy(payload))
                    return False

                if result.rc != mqtt.MQTT_ERR_SUCCESS:
                    LOGGER.error(
                        "Transient publish failure for reading %s: rc=%s",
                        reading_id,
                        result.rc,
                    )
                    with self._lock:
                        self.publish_buffer.appendleft(copy.deepcopy(payload))
                    return False

                with self._lock:
                    self._inflight[result.mid] = (
                        copy.deepcopy(payload),
                        reading_id,
                    )
                    self._delivery_status[reading_id] = "broker_pending"

    def publish_reading(self, payload, flush=False):
        reading_id = payload.get("reading_id", "<unknown>")
        with self._lock:
            if self._closing:
                LOGGER.error(
                    "Cannot publish reading %s while publisher is shutting down",
                    reading_id,
                )
                return False
            if not self.connected:
                self._enqueue_payload(payload)
                LOGGER.warning(
                    "MQTT disconnected; buffered reading %s",
                    reading_id,
                )
                self._delivery_status[reading_id] = "buffered"
                return False

        if flush:
            return self.flush_buffer()

        encoded = json.dumps(payload, separators=(",", ":"))
        with self._publish_lock:
            try:
                result = self.client.publish(
                    f"glucose/simulator/{self.device_id}/readings",
                    encoded,
                    qos=self.qos,
                    retain=self.retain,
                )
            except Exception:
                LOGGER.exception(
                    "Transient local publish exception for reading %s",
                    reading_id,
                )
                with self._lock:
                    self._enqueue_payload(payload)
                    self._delivery_status[reading_id] = "buffered"
                return False

            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                LOGGER.error(
                    "Transient publish failure for reading %s: rc=%s",
                    reading_id,
                    result.rc,
                )
                with self._lock:
                    self._enqueue_payload(payload)
                    self._delivery_status[reading_id] = "buffered"
                return False

            with self._lock:
                self._inflight[result.mid] = (
                    copy.deepcopy(payload),
                    reading_id,
                )
                self._delivery_status[reading_id] = "broker_pending"
        return True

    def publish_session(self, readings, delay_seconds):
        if delay_seconds < 0:
            raise ValueError("delay_seconds must be non-negative")
        for reading in readings:
            if not self.publish_reading(reading):
                LOGGER.warning("Reading %s is buffered", reading["reading_id"])
            time.sleep(delay_seconds)

    def close(self, timeout=5.0):
        if timeout is not None and timeout < 0:
            raise ValueError("timeout must be non-negative")

        with self._lock:
            self._closing = True

        self.flush_buffer(allow_during_shutdown=True)
        deadline = (
            time.monotonic() + timeout
            if timeout is not None
            else None
        )
        while deadline is None or time.monotonic() < deadline:
            with self._lock:
                if not self._inflight:
                    break
            time.sleep(0.05)

        with self._lock:
            pending_payloads = [
                copy.deepcopy(payload)
                for payload, _ in self._inflight.values()
            ]
            for payload in reversed(pending_payloads):
                if len(self.publish_buffer) >= self._buffer_limit:
                    dropped = self.publish_buffer.popleft()
                    dropped_id = dropped.get("reading_id", "<unknown>")
                    self._dropped_count += 1
                    LOGGER.error(
                        "Publish buffer overflow during shutdown; dropped reading %s",
                        dropped_id,
                    )
                self.publish_buffer.appendleft(copy.deepcopy(payload))
                reading_id = payload.get("reading_id", "<unknown>")
                self._delivery_status[reading_id] = "buffered"
            self._inflight.clear()
            if pending_payloads:
                LOGGER.warning(
                    "Shutdown left %d unacknowledged QoS 1 messages buffered",
                    len(pending_payloads),
                )
            self.connected = False
            self.connection_status = "disconnected"
            self._connection_event.clear()

        if self._loop_started:
            self.client.loop_stop()
            self._loop_started = False
        try:
            self.client.disconnect()
        except Exception:
            LOGGER.exception("Error while disconnecting MQTT client")
