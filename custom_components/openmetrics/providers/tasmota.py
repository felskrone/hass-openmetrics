"""Tasmota metrics provider."""

import logging
import re
from datetime import datetime
from time import time
from typing import Any

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

# Maximum plausible continuous power (kW) used to reject corrupt smart meter jumps
SMART_METER_MAX_POWER_KW = 100.0
SMART_METER_MIN_PLAUSIBLE_DELTA_KWH = 5.0
SMART_METER_BASELINE_CONFIRMATIONS = 5

from ..const import (
    METRIC_CURRENT_AMPERES,
    METRIC_DEVICE_NAME,
    METRIC_ENERGY_DAILY_KWH,
    METRIC_ENERGY_TOTAL_KWH,
    METRIC_POWER_WATTS,
    METRIC_METER_ENERGY_EXPORT_KWH,
    METRIC_METER_ENERGY_IMPORT_KWH,
    METRIC_METER_PHASE_POWER_WATTS,
    METRIC_METER_PHASE_VOLTAGE_VOLTS,
    METRIC_METER_POWER_WATTS,
    METRIC_RELAY_STATE,
    METRIC_UPTIME_SECONDS,
    METRIC_VOLTAGE_VOLTS,
    METRIC_WIFI_SIGNAL_DBM,
    PROPERTY_LAST_START_TIME,
    PROPERTY_WIFI_BSSID,
    PROPERTY_WIFI_SSID,
    PROVIDER_NAME_TASMOTA,
    RESOURCE_TYPE_NODE,
)
from ..lib.metrics_core import Metric
from ..lib.samples import Sample
from ..metrics import MetricFilter
from ..metrics.data import ProviderInfoData, ResourceInfoData
from .base import MetricsProvider

# Metrics
TASMOTA_INFO = "tasmota_info"
TASMOTA_UPTIME_SECONDS = "tasmota_uptime_seconds"
TASMOTA_WIFI_STATION_INFO = "tasmota_wifi_station_info"
TASMOTA_WIFI_STATION_SIGNAL_DBM = "tasmota_wifi_station_signal_dbm"
TASMOTA_ENERGY_VOLTAGE_VOLTS = "tasmota_energy_voltage_volts"
TASMOTA_ENERGY_CURRENT_AMPERES = "tasmota_energy_current_amperes"
TASMOTA_ENERGY_POWER_ACTIVE_WATTS = "tasmota_energy_power_active_watts"
TASMOTA_ENERGY_POWER_KILOWATTS_DAILY = "tasmota_energy_power_kilowatts_daily"
TASMOTA_ENERGY_POWER_KILOWATTS_TOTAL = "tasmota_energy_power_kilowatts"

TASMOTA_SENSOR_ENERGY_IMPORT = "tasmota_sensors_e_in_"
TASMOTA_SENSOR_ENERGY_EXPORT = "tasmota_sensors_e_out_"
TASMOTA_SENSOR_POWER = "tasmota_sensors_power_"
# SML/OBIS smart meter phase values (e.g. Bitshake IR reader): x.7.0
# 36/56/76 = active power L1/L2/L3, 32/52/72 = voltage L1/L2/L3
TASMOTA_SENSOR_PHASE_POWER_REGEX = r"^tasmota_sensors_(36|56|76)_7_0_$"
TASMOTA_SENSOR_PHASE_VOLTAGE_REGEX = r"^tasmota_sensors_(32|52|72)_7_0_$"
TASMOTA_SENSOR_PHASES = {"36": "1", "56": "2", "76": "3", "32": "1", "52": "2", "72": "3"}
TASMOTA_SENSOR_LABEL = "sensor"
TASMOTA_SENSOR_LABEL_FILTER = {TASMOTA_SENSOR_LABEL: ".+"}

# Regex
TASMOTA_AT_LEAST_ONE_CHARACTER_REGEX = ".+"
TASMOTA_RELAY_STATE_REGEX = r"^tasmota_relay(\d+)_state$"
TASMOTA_ENERGY_POWER_KILOWATTS_TOTAL_REGEX = (
    r"^tasmota_energy_power_kilowatts(?:_total)?$"
)

# Labels
TASMOTA_VERSION_LABEL = "version"
TASMOTA_IMAGE_LABEL = "image"
TASMOTA_DEVICE_NAME_LABEL = "devicename"
TASMOTA_BSSID_LABEL = "bssid"
TASMOTA_SSID_LABEL = "ssid"
TASMOTA_MAC_ADDRESS_LABEL = "mac_address"

PROVIDER_FILTERS = [
    MetricFilter(
        metric_key=TASMOTA_INFO,
        label_filters={
            TASMOTA_VERSION_LABEL: TASMOTA_AT_LEAST_ONE_CHARACTER_REGEX,
            TASMOTA_DEVICE_NAME_LABEL: TASMOTA_AT_LEAST_ONE_CHARACTER_REGEX,
        },
    ),
]


class TasmotaProvider(MetricsProvider):
    """Tasmota metrics provider."""

    metric_filters = [
        MetricFilter(metric_key=TASMOTA_UPTIME_SECONDS),
        MetricFilter(
            metric_key=TASMOTA_WIFI_STATION_INFO,
            label_filters={
                TASMOTA_BSSID_LABEL: TASMOTA_AT_LEAST_ONE_CHARACTER_REGEX,
                TASMOTA_SSID_LABEL: TASMOTA_AT_LEAST_ONE_CHARACTER_REGEX,
            },
        ),
        MetricFilter(
            metric_key=TASMOTA_WIFI_STATION_SIGNAL_DBM,
            label_filters={
                TASMOTA_MAC_ADDRESS_LABEL: TASMOTA_AT_LEAST_ONE_CHARACTER_REGEX,
            },
        ),
        MetricFilter(metric_key=TASMOTA_RELAY_STATE_REGEX),
        MetricFilter(metric_key=TASMOTA_ENERGY_VOLTAGE_VOLTS),
        MetricFilter(metric_key=TASMOTA_ENERGY_CURRENT_AMPERES),
        MetricFilter(metric_key=TASMOTA_ENERGY_POWER_ACTIVE_WATTS),
        MetricFilter(metric_key=TASMOTA_ENERGY_POWER_KILOWATTS_DAILY),
        MetricFilter(metric_key=TASMOTA_ENERGY_POWER_KILOWATTS_TOTAL_REGEX),
        # Smart meter (SML) sensors
        MetricFilter(
            metric_key=TASMOTA_SENSOR_ENERGY_IMPORT + "$",
            label_filters=TASMOTA_SENSOR_LABEL_FILTER,
        ),
        MetricFilter(
            metric_key=TASMOTA_SENSOR_ENERGY_EXPORT + "$",
            label_filters=TASMOTA_SENSOR_LABEL_FILTER,
        ),
        MetricFilter(
            metric_key=TASMOTA_SENSOR_POWER + "$",
            label_filters=TASMOTA_SENSOR_LABEL_FILTER,
        ),
        MetricFilter(
            metric_key=TASMOTA_SENSOR_PHASE_POWER_REGEX,
            label_filters=TASMOTA_SENSOR_LABEL_FILTER,
        ),
        MetricFilter(
            metric_key=TASMOTA_SENSOR_PHASE_VOLTAGE_REGEX,
            label_filters=TASMOTA_SENSOR_LABEL_FILTER,
        ),
    ]

    def __init__(self):
        """Initialize Tasmota provider."""
        super().__init__(PROVIDER_NAME_TASMOTA, RESOURCE_TYPE_NODE)
        self.provider_filters = PROVIDER_FILTERS
        self._meter_energy_state: dict[str, dict[str, Any]] = {}

    def _sanitize_meter_energy(
        self,
        resource: str,
        metric_key: str,
        value: float,
        *,
        allow_zero: bool = False,
    ) -> float | None:
        """Guard cumulative smart meter counters against transient corrupt UART frames.

        Optical IR smart meter readers (SML/D0) occasionally emit truncated or
        digit-dropped readings (e.g. 18365.599 -> 8365.599 or 1833.0 or 0.0) for a
        single poll, which would otherwise trigger Home Assistant's total_increasing
        reset heuristic and add the entire lifetime meter reading to Energy stats.
        """
        state_key = f"{resource}:{metric_key}"
        state = self._meter_energy_state.get(state_key)

        if value < 0 or (not allow_zero and value <= 0):
            if state is not None:
                _LOGGER.warning(
                    "Ignoring invalid smart meter %s reading %.3f for %s (keeping %.3f)",
                    metric_key,
                    value,
                    resource,
                    state["value"],
                )
                return state["value"]
            return None

        now = time()
        if state is None:
            self._meter_energy_state[state_key] = {
                "value": value,
                "ts": now,
                "candidate": None,
                "candidate_count": 0,
            }
            return value

        prev_val = state["value"]
        elapsed = max(1.0, now - state["ts"])
        max_delta = max(
            SMART_METER_MIN_PLAUSIBLE_DELTA_KWH,
            elapsed * SMART_METER_MAX_POWER_KW / 3600.0,
        )

        if prev_val <= value <= prev_val + max_delta:
            state["value"] = value
            state["ts"] = now
            state["candidate"] = None
            state["candidate_count"] = 0
            return value

        # Outlier detected: confirm consecutive consistent readings before accepting
        # a genuine baseline shift (e.g. physical meter replacement).
        candidate = state["candidate"]
        if candidate is not None and candidate <= value <= candidate + max_delta:
            state["candidate"] = value
            state["candidate_count"] += 1
        else:
            state["candidate"] = value
            state["candidate_count"] = 1

        if state["candidate_count"] >= SMART_METER_BASELINE_CONFIRMATIONS:
            _LOGGER.warning(
                "Accepting new smart meter %s baseline %.3f for %s after %d consistent readings (previous %.3f)",
                metric_key,
                value,
                resource,
                state["candidate_count"],
                prev_val,
            )
            state["value"] = value
            state["ts"] = now
            state["candidate"] = None
            state["candidate_count"] = 0
            return value

        _LOGGER.warning(
            "Ignoring implausible smart meter %s reading %.3f for %s (previous %.3f, strike %d/%d)",
            metric_key,
            value,
            resource,
            prev_val,
            state["candidate_count"],
            SMART_METER_BASELINE_CONFIRMATIONS,
        )
        return prev_val

    def _get_or_create_resource(
        self, resources: dict, resource_name: str
    ) -> ResourceInfoData:
        """Get existing resource or create new one."""
        if resource_name not in resources:
            resources[resource_name] = ResourceInfoData(type=RESOURCE_TYPE_NODE)
        return resources[resource_name]

    def extract_provider_info(self, family: Metric, provider_info: ProviderInfoData):
        """Extract and store provider information."""
        if family.name == TASMOTA_INFO and family.samples:
            provider_info.version = family.samples[0].labels.get(TASMOTA_VERSION_LABEL)

    def extract_resource_info(self, family: Metric, resources: dict):
        """Extract and store Tasmota device resource information."""
        resource_info = self._get_or_create_resource(resources, self.RESOURCE_NAME)

        if family.name == TASMOTA_INFO:
            for sample in family.samples:
                devicename = sample.labels.get(TASMOTA_DEVICE_NAME_LABEL)
                if devicename:
                    resource_info.name = devicename
                    self.resource_name = devicename
                resource_info.software = PROVIDER_NAME_TASMOTA
                if sample.labels.get(TASMOTA_VERSION_LABEL):
                    resource_info.version = sample.labels[TASMOTA_VERSION_LABEL]
                if sample.labels.get(TASMOTA_IMAGE_LABEL):
                    resource_info.model = sample.labels[TASMOTA_IMAGE_LABEL]
        elif family.name == TASMOTA_WIFI_STATION_SIGNAL_DBM:
            for sample in family.samples:
                mac = sample.labels.get(TASMOTA_MAC_ADDRESS_LABEL)
                if mac:
                    resource_info.serial_number = mac
        else:
            match = re.match(TASMOTA_RELAY_STATE_REGEX, family.name)
            if match:
                relay_index = match.group(1)
                if not resource_info.relays:
                    resource_info.relays = set()
                resource_info.relays.add(relay_index)
            match = re.match(
                TASMOTA_SENSOR_PHASE_POWER_REGEX, family.name
            ) or re.match(TASMOTA_SENSOR_PHASE_VOLTAGE_REGEX, family.name)
            if match:
                if not resource_info.phases:
                    resource_info.phases = set()
                resource_info.phases.add(TASMOTA_SENSOR_PHASES[match.group(1)])

    def collect_supported_metric(self, family: Metric, available_metrics: list[str]):
        """Collect supported metrics."""
        if family.name == TASMOTA_UPTIME_SECONDS:
            self._add_str_to_list_uniquely(METRIC_UPTIME_SECONDS, available_metrics)
        elif family.name == TASMOTA_WIFI_STATION_SIGNAL_DBM:
            self._add_str_to_list_uniquely(METRIC_WIFI_SIGNAL_DBM, available_metrics)
        elif re.match(TASMOTA_RELAY_STATE_REGEX, family.name):
            self._add_str_to_list_uniquely(METRIC_RELAY_STATE, available_metrics)
        elif family.name == TASMOTA_ENERGY_VOLTAGE_VOLTS:
            self._add_str_to_list_uniquely(METRIC_VOLTAGE_VOLTS, available_metrics)
        elif family.name == TASMOTA_ENERGY_CURRENT_AMPERES:
            self._add_str_to_list_uniquely(METRIC_CURRENT_AMPERES, available_metrics)
        elif family.name == TASMOTA_ENERGY_POWER_ACTIVE_WATTS:
            self._add_str_to_list_uniquely(METRIC_POWER_WATTS, available_metrics)
        elif family.name == TASMOTA_ENERGY_POWER_KILOWATTS_DAILY:
            self._add_str_to_list_uniquely(METRIC_ENERGY_DAILY_KWH, available_metrics)
        elif re.match(TASMOTA_ENERGY_POWER_KILOWATTS_TOTAL_REGEX, family.name):
            self._add_str_to_list_uniquely(METRIC_ENERGY_TOTAL_KWH, available_metrics)
        elif family.name == TASMOTA_SENSOR_ENERGY_IMPORT:
            self._add_str_to_list_uniquely(
                METRIC_METER_ENERGY_IMPORT_KWH, available_metrics
            )
        elif family.name == TASMOTA_SENSOR_ENERGY_EXPORT:
            self._add_str_to_list_uniquely(
                METRIC_METER_ENERGY_EXPORT_KWH, available_metrics
            )
        elif family.name == TASMOTA_SENSOR_POWER:
            self._add_str_to_list_uniquely(METRIC_METER_POWER_WATTS, available_metrics)
        elif re.match(TASMOTA_SENSOR_PHASE_POWER_REGEX, family.name):
            self._add_str_to_list_uniquely(
                METRIC_METER_PHASE_POWER_WATTS, available_metrics
            )
        elif re.match(TASMOTA_SENSOR_PHASE_VOLTAGE_REGEX, family.name):
            self._add_str_to_list_uniquely(
                METRIC_METER_PHASE_VOLTAGE_VOLTS, available_metrics
            )

        # Add device name metric
        self._add_str_to_list_uniquely(METRIC_DEVICE_NAME, available_metrics)

    def prepare_metric_value(self, metric_key: str, sample: Sample) -> float | dict:
        """Override: Collect metric value."""
        if metric_key == TASMOTA_WIFI_STATION_INFO:
            return {
                TASMOTA_SSID_LABEL: sample.labels.get(TASMOTA_SSID_LABEL),
                TASMOTA_BSSID_LABEL: sample.labels.get(TASMOTA_BSSID_LABEL),
            }
        return sample.value

    def _pre_process_metrics(self, metrics: dict):
        """Pre-process metrics."""

    def _calculate_cpu_usage(
        self, resource: str, metrics: dict, update_interval: int
    ) -> dict[str, Any]:
        """Calculate CPU usage (not applicable for Tasmota)."""
        return {}

    def _calculate_memory_usage(self, resource: str, metrics: dict) -> dict[str, Any]:
        """Calculate memory usage (not applicable for Tasmota)."""
        return {}

    def _calculate_disk_usage(self, resource: str, metrics: dict) -> dict[str, Any]:
        """Calculate disk usage (not applicable for Tasmota)."""
        return {}

    def _calculate_network_io(
        self, resource: str, metrics: dict, update_interval: int
    ) -> dict[str, Any]:
        """Calculate network IO (not applicable for Tasmota)."""
        return {}

    def _calculate_uptime(self, resource: str, metrics: dict) -> dict[str, Any]:
        """Calculate uptime."""
        sensor_metrics = {}
        if not metrics:
            return sensor_metrics
        if TASMOTA_UPTIME_SECONDS in metrics:
            uptime_seconds = int(metrics[TASMOTA_UPTIME_SECONDS])
            sensor_metrics[METRIC_UPTIME_SECONDS] = uptime_seconds
            sensor_metrics[PROPERTY_LAST_START_TIME] = datetime.fromtimestamp(
                time() - float(uptime_seconds), dt_util.UTC
            )
        return sensor_metrics

    def _calculate_resource_metrics(
        self, resource: str, metrics: dict, update_interval: int
    ) -> dict | None:
        """Process resource metrics and return sensor metrics."""
        sensor_metrics = self._calculate_uptime(resource, metrics)
        if not metrics:
            return sensor_metrics

        # WiFi signal and station info
        if TASMOTA_WIFI_STATION_SIGNAL_DBM in metrics:
            sensor_metrics[METRIC_WIFI_SIGNAL_DBM] = metrics[
                TASMOTA_WIFI_STATION_SIGNAL_DBM
            ]
        if TASMOTA_WIFI_STATION_INFO in metrics and isinstance(
            metrics[TASMOTA_WIFI_STATION_INFO], dict
        ):
            sensor_metrics[PROPERTY_WIFI_SSID] = metrics[TASMOTA_WIFI_STATION_INFO].get(
                TASMOTA_SSID_LABEL
            )
            sensor_metrics[PROPERTY_WIFI_BSSID] = metrics[
                TASMOTA_WIFI_STATION_INFO
            ].get(TASMOTA_BSSID_LABEL)

        # Energy and electrical metrics
        if TASMOTA_ENERGY_VOLTAGE_VOLTS in metrics:
            sensor_metrics[METRIC_VOLTAGE_VOLTS] = metrics[TASMOTA_ENERGY_VOLTAGE_VOLTS]
        if TASMOTA_ENERGY_CURRENT_AMPERES in metrics:
            sensor_metrics[METRIC_CURRENT_AMPERES] = metrics[
                TASMOTA_ENERGY_CURRENT_AMPERES
            ]
        if TASMOTA_ENERGY_POWER_ACTIVE_WATTS in metrics:
            sensor_metrics[METRIC_POWER_WATTS] = metrics[
                TASMOTA_ENERGY_POWER_ACTIVE_WATTS
            ]
        if TASMOTA_ENERGY_POWER_KILOWATTS_DAILY in metrics:
            sensor_metrics[METRIC_ENERGY_DAILY_KWH] = metrics[
                TASMOTA_ENERGY_POWER_KILOWATTS_DAILY
            ]
        if TASMOTA_ENERGY_POWER_KILOWATTS_TOTAL in metrics:
            sensor_metrics[METRIC_ENERGY_TOTAL_KWH] = metrics[
                TASMOTA_ENERGY_POWER_KILOWATTS_TOTAL
            ]

        # Smart meter metrics (filter transient 0.0 and corrupt/truncated SML frames)
        if TASMOTA_SENSOR_ENERGY_IMPORT in metrics:
            sanitized_import = self._sanitize_meter_energy(
                resource,
                METRIC_METER_ENERGY_IMPORT_KWH,
                float(metrics[TASMOTA_SENSOR_ENERGY_IMPORT]),
                allow_zero=False,
            )
            if sanitized_import is not None:
                sensor_metrics[METRIC_METER_ENERGY_IMPORT_KWH] = sanitized_import
        if TASMOTA_SENSOR_ENERGY_EXPORT in metrics:
            sanitized_export = self._sanitize_meter_energy(
                resource,
                METRIC_METER_ENERGY_EXPORT_KWH,
                float(metrics[TASMOTA_SENSOR_ENERGY_EXPORT]),
                allow_zero=True,
            )
            if sanitized_export is not None:
                sensor_metrics[METRIC_METER_ENERGY_EXPORT_KWH] = sanitized_export
        if TASMOTA_SENSOR_POWER in metrics:
            sensor_metrics[METRIC_METER_POWER_WATTS] = metrics[TASMOTA_SENSOR_POWER]
        for metric_key, metric_value in metrics.items():
            match = re.match(TASMOTA_SENSOR_PHASE_POWER_REGEX, metric_key)
            if match:
                phase = TASMOTA_SENSOR_PHASES[match.group(1)]
                sensor_metrics[f"{METRIC_METER_PHASE_POWER_WATTS}_{phase}"] = (
                    metric_value
                )
            match = re.match(TASMOTA_SENSOR_PHASE_VOLTAGE_REGEX, metric_key)
            if match:
                phase = TASMOTA_SENSOR_PHASES[match.group(1)]
                sensor_metrics[f"{METRIC_METER_PHASE_VOLTAGE_VOLTS}_{phase}"] = (
                    metric_value
                )

        # Relay state metrics
        for metric_key, metric_value in metrics.items():
            match = re.match(TASMOTA_RELAY_STATE_REGEX, metric_key)
            if match:
                relay_index = match.group(1)
                sensor_metrics[f"{METRIC_RELAY_STATE}_{relay_index}"] = int(
                    metric_value
                )

        return sensor_metrics
