import random
import math
import secrets
import hashlib
from datetime import datetime, timedelta, timezone

from .scenarios import SCENARIOS


"""Synthetic relationship documentation.

Glucose trajectories are separate, non-clinical synthetic reference labels.
The effective optical response is:

- NIR: 0.000180 normalized intensity per mg/dL.
- Red PPG: 0.000180 * 0.82 indirect NIR effect + 0.000160 direct response
  = 0.000308 normalized intensity per mg/dL.
- Infrared PPG: 0.000180 * 0.90 indirect NIR effect + 0.000200 direct response
  = 0.000362 normalized intensity per mg/dL.

These coefficients include the NIR-to-PPG propagation used by the simulator.
Independent channel noise, motion, contact, temperature, and sensor drift are
also generated. The values are synthetic labels, not clinical measurements.
"""


def utc_iso(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_reading_id(device_id, run_start, sequence, run_token=None):
    run_stamp = run_start.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_token = run_token or secrets.token_hex(4).upper()
    return f"READING-{device_id}-{run_stamp}-{run_token}-{sequence:06d}"


class SensorSimulator:
    def __init__(
        self,
        device_id="SIM-DEVICE-001",
        seed=None,
        run_start=None,
        interval_seconds=5,
        baseline_variation=0.012,
        sensor_noise=1.0,
        drift_per_reading=0.0025,
        run_id=None,
    ):
        if not device_id.startswith("SIM-") or len(device_id) > 64:
            raise ValueError("device_id must match the SIM-* sensor contract")
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        if baseline_variation < 0 or sensor_noise < 0 or drift_per_reading < 0:
            raise ValueError("variation and drift settings must be non-negative")
        self.device_id = device_id
        self.rng = random.Random(seed)
        self.run_start = run_start or datetime.now(timezone.utc)
        if self.run_start.tzinfo is None:
            self.run_start = self.run_start.replace(tzinfo=timezone.utc)
        self.interval_seconds = interval_seconds
        self.baseline_variation = baseline_variation
        self.sensor_noise = sensor_noise
        self.drift_per_reading = drift_per_reading
        self.sequence = 0
        self.run_id = str(run_id) if run_id is not None else secrets.token_hex(8)
        self.run_token = hashlib.sha256(self.run_id.encode("utf-8")).hexdigest()[:8].upper()
        self._sensor_scenario = None
        self._nir_walk = 0.0
        self._red_walk = 0.0
        self._ir_walk = 0.0
        self._temperature_offset = 0.0
        self._pressure_offset = 0.0
        self._quality_offset = 0.0
        self._quality_disturbance = 0.0
        self._motion_x = 0.0
        self._motion_y = 0.0
        self._motion_z = 1.0
        self._glucose_state = None
        self._glucose_walk = 0.0
        self._glucose_scenario = None
        self._reference_glucose_by_reading_id = {}

    def _random_walk(self, value, step, mean=0.0, damping=0.75):
        step_noise = self.rng.uniform(-step, step) * self.sensor_noise
        return value * damping + step_noise + mean * (1.0 - damping)

    def _disturbance_envelope(self, scenario, index):
        profile = SCENARIOS[scenario]
        cycle = profile["disturbance_cycle_seconds"]
        duration = profile["disturbance_duration_seconds"]
        ramp = profile["disturbance_ramp_seconds"]
        if cycle <= 0 or duration <= 0:
            return 0.0

        elapsed = index * self.interval_seconds
        phase = elapsed % cycle
        active_start = 20.0
        active_end = active_start + duration
        if phase <= active_start:
            return 0.0
        if phase >= active_end:
            return 0.0

        ramp = max(1.0, ramp)
        rise = min(1.0, (phase - active_start) / ramp)
        fall = min(1.0, (active_end - phase) / ramp)
        return max(0.0, min(rise, fall))

    def _reset_session_state(self, scenario):
        self.sequence = 0
        self._sensor_scenario = scenario
        self._nir_walk = 0.0
        self._red_walk = 0.0
        self._ir_walk = 0.0
        self._temperature_offset = 0.0
        self._pressure_offset = 0.0
        self._quality_offset = 0.0
        self._quality_disturbance = 0.0
        self._motion_x = 0.0
        self._motion_y = 0.0
        self._motion_z = 1.0
        self._glucose_state = None
        self._glucose_walk = 0.0
        self._glucose_scenario = scenario
        self._reference_glucose_by_reading_id = {}

    def _advance_glucose(self, scenario, index):
        """Advance a bounded, smooth, reproducible synthetic glucose trajectory."""
        if scenario != self._glucose_scenario:
            self._glucose_scenario = scenario
            self._glucose_state = None
            self._glucose_walk = 0.0

        trajectory = SCENARIOS[scenario]["glucose"]
        elapsed = index * self.interval_seconds
        target = (
            trajectory["center"]
            + trajectory["amplitude"]
            * math.sin(
                (2.0 * math.pi * elapsed) / trajectory["cycle_seconds"]
                + trajectory["phase"]
            )
            + trajectory["trend_per_reading"] * index
        )

        self._glucose_walk = self._random_walk(
            self._glucose_walk,
            step=trajectory["walk_step"],
            mean=0.0,
            damping=0.94,
        )
        if self._glucose_state is None:
            glucose = target
        else:
            glucose = (
                self._glucose_state
                + (target - self._glucose_state) * 0.12
                + self._glucose_walk * 0.30
            )
        glucose = min(trajectory["max"], max(trajectory["min"], glucose))
        self._glucose_state = glucose
        return round(glucose, 2)

    def generate_reading(self, scenario="normal", index=None):
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown scenario: {scenario}")

        if index is None:
            index = self.sequence
        if isinstance(index, bool) or not isinstance(index, int):
            raise TypeError("Reading index must be an integer")
        if index < 0:
            raise ValueError("Reading index cannot be negative")
        if index != self.sequence:
            raise ValueError(
                f"Reading indices must be sequential; expected {self.sequence}, got {index}"
            )

        if scenario != self._sensor_scenario:
            self._nir_walk = 0.0
            self._red_walk = 0.0
            self._ir_walk = 0.0
            self._temperature_offset = 0.0
            self._pressure_offset = 0.0
            self._quality_offset = 0.0
            self._quality_disturbance = 0.0
            self._motion_x = 0.0
            self._motion_y = 0.0
            self._motion_z = 1.0
            self._sensor_scenario = scenario

        timestamp = self.run_start + timedelta(
            seconds=self.interval_seconds * index
        )
        self.sequence = max(self.sequence, index + 1)
        profile = SCENARIOS[scenario]
        synthetic_glucose = self._advance_glucose(scenario, index)
        glucose_response = (synthetic_glucose - 118.0) * 0.00018
        disturbance = self._disturbance_envelope(scenario, index)

        slow_phase = (2.0 * 3.141592653589793 * index * self.interval_seconds) / 300.0
        pulse_phase = (2.0 * 3.141592653589793 * index * self.interval_seconds) / 60.0
        drift = (
            min(
                0.15,
                index * profile["sensor_drift_per_reading"],
            )
            if scenario == "drift"
            else 0.0
        )

        self._nir_walk = self._random_walk(
            self._nir_walk,
            step=0.008 if scenario == "poor_contact" else 0.003,
            mean=0.0,
        )
        self._red_walk = self._random_walk(
            self._red_walk,
            step=0.008 if scenario == "poor_contact" else 0.003,
            mean=0.0,
        )
        self._ir_walk = self._random_walk(
            self._ir_walk,
            step=0.008 if scenario == "poor_contact" else 0.003,
            mean=0.0,
        )

        slow_variation = self.baseline_variation * (
            0.65 * math.sin(slow_phase)
            + 0.35 * math.sin(slow_phase * 0.37 + 1.1)
        )
        pulse_variation = 0.006 * math.sin(pulse_phase)
        nir = (
            profile["nir"]
            + drift
            + slow_variation
            + pulse_variation
            + glucose_response
            + self._nir_walk
        )
        if scenario == "poor_contact":
            nir -= 0.12 * disturbance
            nir += 0.018 * math.sin(pulse_phase * 3.0) * disturbance
        if scenario == "motion_artifact":
            nir += 0.035 * math.sin(pulse_phase * 5.0) * disturbance
        nir = round(min(1.0, max(0.0, nir)), 4)

        red = (
            profile["ppg_red"]
            + (nir - profile["nir"]) * 0.82
            + pulse_variation * 1.35
            + glucose_response * 0.89
            + self._red_walk
        )
        infrared = (
            profile["ppg_ir"]
            + (nir - profile["nir"]) * 0.90
            + pulse_variation * 1.15
            + glucose_response * 1.11
            + self._ir_walk
        )
        red = round(min(1.0, max(0.0, red)), 4)
        infrared = round(min(1.0, max(0.0, infrared)), 4)

        temperature_target = profile["temperature"]
        if scenario == "drift":
            temperature_target += min(
                1.5,
                index * profile["sensor_drift_per_reading"] * 0.4,
            )
        temperature_target += 0.12 * math.sin(slow_phase + 0.8)
        self._temperature_offset = self._random_walk(
            self._temperature_offset,
            step=0.035,
            mean=0.0,
        )
        temperature = round(
            min(
                45.0,
                max(20.0, temperature_target + self._temperature_offset),
            ),
            2,
        )

        pressure_target = profile["pressure"]
        pressure_target += 0.018 * math.sin(slow_phase * 1.3)
        if scenario == "poor_contact":
            pressure_target = 0.28 + 0.42 * (1.0 - disturbance)
        self._pressure_offset = self._random_walk(
            self._pressure_offset,
            step=0.018,
            mean=0.0,
            damping=0.82,
        )
        pressure = round(
            min(1.0, max(0.0, pressure_target + self._pressure_offset)),
            4,
        )

        motion_scale = 2.5 if scenario == "motion_artifact" else 0.10
        x_target = 0.0
        y_target = 0.0
        z_target = 1.0
        if scenario == "motion_artifact":
            x_target = 2.00 * math.sin(pulse_phase * 4.0) * disturbance
            y_target = 1.50 * math.sin(pulse_phase * 3.0 + 0.9) * disturbance
            z_target = 1.0 + 1.00 * math.sin(pulse_phase * 2.0) * disturbance
        self._motion_x = self._random_walk(
            self._motion_x,
            step=motion_scale * 0.06,
            mean=x_target,
            damping=0.82,
        )
        self._motion_y = self._random_walk(
            self._motion_y,
            step=motion_scale * 0.06,
            mean=y_target,
            damping=0.82,
        )
        self._motion_z = self._random_walk(
            self._motion_z,
            step=motion_scale * 0.035,
            mean=z_target,
            damping=0.88,
        )
        motion_x = round(max(-16.0, min(16.0, self._motion_x)), 4)
        motion_y = round(max(-16.0, min(16.0, self._motion_y)), 4)
        motion_z = round(max(-16.0, min(16.0, self._motion_z)), 4)

        motion_magnitude = math.sqrt(
            motion_x * motion_x
            + motion_y * motion_y
            + (motion_z - 1.0) * (motion_z - 1.0)
        )
        motion_penalty = min(55.0, max(0.0, motion_magnitude - 0.12) * 18.0)

        contact_penalty = 0.0
        if pressure < 0.65:
            contact_penalty = ((0.65 - pressure) / 0.65) * 70.0
            if scenario == "poor_contact":
                contact_penalty = max(
                    contact_penalty,
                    ((0.65 - pressure) / 0.65) * 95.0,
                )

        optical_deviation = (
            abs(nir - profile["nir"])
            + abs(red - profile["ppg_red"])
            + abs(infrared - profile["ppg_ir"])
        )
        optical_penalty = min(25.0, optical_deviation * 18.0)

        drift_penalty = min(15.0, index * 0.18) if scenario == "drift" else 0.0

        disturbance_probability = 0.08
        disturbance_strength = 18.0
        if scenario == "motion_artifact":
            disturbance_probability = 0.18
            disturbance_strength = 24.0
        elif scenario == "poor_contact":
            disturbance_probability = 0.12
            disturbance_strength = 14.0

        self._quality_disturbance *= 0.72
        if self.rng.random() < disturbance_probability:
            self._quality_disturbance = max(
                self._quality_disturbance,
                disturbance_strength * self.rng.uniform(0.55, 1.0),
            )

        quality_target = (
            profile["quality"]
            - motion_penalty
            - contact_penalty
            - optical_penalty
            - drift_penalty
            - self._quality_disturbance
        )
        self._quality_offset = self._random_walk(
            self._quality_offset,
            step=1.8,
            mean=0.0,
            damping=0.88,
        )
        quality = max(
            0,
            min(
                profile["quality"],
                100,
                int(round(quality_target + self._quality_offset)),
            ),
        )

        reading_id = generate_reading_id(
            self.device_id,
            self.run_start,
            index + 1,
            self.run_token,
        )
        reading = {
            "reading_id": reading_id,
            "device_id": self.device_id,
            "timestamp": utc_iso(timestamp),
            "nir_intensity": nir,
            "ppg_red": red,
            "ppg_ir": infrared,
            "temperature_c": temperature,
            "motion_x": motion_x,
            "motion_y": motion_y,
            "motion_z": motion_z,
            "contact_pressure": pressure,
            "signal_quality": quality,
        }
        self._reference_glucose_by_reading_id[reading_id] = synthetic_glucose
        return reading

    def generate_reference(self, reading, scenario="normal"):
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown scenario: {scenario}")
        glucose = self._reference_glucose_by_reading_id.get(reading["reading_id"])
        if glucose is None:
            raise KeyError(
                "Cannot generate a reference label for an unknown reading: "
                f"{reading['reading_id']}"
            )
        return {
            "reading_id": reading["reading_id"],
            "timestamp": reading["timestamp"],
            "reference_glucose_mg_dl": round(min(400.0, max(40.0, glucose)), 2),
            "glucose_source": "synthetic_reference",
            "simulation_scenario": scenario,
        }

    def generate_session(self, count, scenario="normal"):
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown scenario: {scenario}")
        if isinstance(count, bool) or not isinstance(count, int):
            raise TypeError("count must be an integer")
        if count < 1:
            raise ValueError("count must be at least 1")
        self._reset_session_state(scenario)
        sensor_rows = []
        reference_rows = []
        for index in range(count):
            reading = self.generate_reading(scenario=scenario, index=index)
            sensor_rows.append(reading)
            reference_rows.append(self.generate_reference(reading, scenario=scenario))
        return sensor_rows, reference_rows


class ReplayDeduplicator:
    def __init__(self):
        self._payloads = {}

    def accept(self, payload):
        reading_id = payload["reading_id"]
        existing = self._payloads.get(reading_id)
        if existing is None:
            self._payloads[reading_id] = payload.copy()
            return "accepted"
        if existing == payload:
            return "duplicate"
        return "conflict"

