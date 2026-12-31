"""KunetskaEvents pool settings, vehicle catalog, race actions and telemetry routes."""
import copy
import os
import re
import sys
import json
import math
import time
import hashlib
import secrets
import threading
import subprocess
import shutil
import zipfile
import tempfile
from datetime import datetime, timedelta
from email.utils import formatdate
from urllib.parse import urlparse, urlencode
from flask import (Flask, render_template, request, jsonify, send_from_directory,
                   Response, session, redirect, url_for)


class _RouteRegistry:
    """Collect @app.route rules at import time; register() binds them to Flask."""

    def __init__(self):
        self.rules = []

    def route(self, rule, **options):
        def decorator(view):
            self.rules.append((rule, options, view))
            return view
        return decorator

    def get(self, rule, **options):
        return self.route(rule, methods=['GET'], **options)


app = _RouteRegistry()
_dep = None

# Vehicle classes used by the pool filter.  The keys are persisted in
# pool_config.json; the labels are what the dashboard renders.
EVENTS_VEHICLE_CLASSES = [
    ("passenger", "Легковые"),
    ("pickup_van", "Пикапы/фургоны"),
    ("truck", "Грузовики"),
    ("bus", "Автобусы"),
    ("offroad", "Внедорожники"),
    ("other", "Прочее"),
]
EVENTS_CLASS_LABELS = dict(EVENTS_VEHICLE_CLASSES)
EVENTS_CLASS_KEYS = tuple(key for key, _label in EVENTS_VEHICLE_CLASSES)

# Transmission types persisted in pool_config.json.  `Transmission` in
# BeamNG's info_<config>.json is normalized case-insensitively to these keys.
EVENTS_TRANSMISSIONS = [
    ("automatic", "Автомат"),
    ("manual", "Механика"),
    ("cvt", "Вариатор (CVT)"),
    ("dct", "DCT"),
    ("sequential", "Секвентальная"),
    ("other", "Другая"),
]
EVENTS_TRANSMISSION_LABELS = dict(EVENTS_TRANSMISSIONS)
EVENTS_TRANSMISSION_KEYS = tuple(key for key, _label in EVENTS_TRANSMISSIONS)

# Maximum-power options, in horsepower.  0 means "no limit".
EVENTS_POWER_LIMITS = (0, 100, 200, 300, 500, 700, 900)

# Enumerations persisted in pool_config.json / settings.txt.
EVENTS_REPAIR_MODES = ('allow', 'penalty', 'freeze5', 'checkpoint', 'disq')
EVENTS_AUTO_DNF_DELAYS = ('0', '5', '10', '15', 'off')
EVENTS_AUTO_DNF_DELAY_DEFAULT = '10'
EVENTS_COLLISION_MODES = ('off', 'penalty', 'freeze', 'disq')
EVENTS_FAIRNESS_MODES = ('off', 'penalty', 'disq')
EVENTS_CUT_PENALTY_DEFAULT = 10
EVENTS_CUT_PENALTY_RANGE = (5, 60)
EVENTS_CUT_LIMIT_DEFAULT = 3
EVENTS_CUT_LIMIT_RANGE = (0, 10)
EVENTS_DRAG_PENALTY_DEFAULT = 20
EVENTS_DRAG_PENALTY_RANGE = (5, 120)
EVENTS_DRAG_LIMIT_DEFAULT = 3
EVENTS_DRAG_LIMIT_RANGE = (0, 10)
EVENTS_RING_LAPS_DEFAULT = 3
EVENTS_RING_LAPS_RANGE = (2, 5)
EVENTS_POWERUP_MODES = ('off', 'arcade', 'hardcore', 'mixed', 'mystery', 'abilities')
EVENTS_RACE_FORMATS = ('sprint', 'drag', 'rally', 'ring', 'derby', 'heat_final')
EVENTS_MISSION_TARIFF_MODES = ('yandex', 'fixed', 'free')
EVENTS_LANGUAGES = ('ru', 'en')
EVENTS_LANGUAGE_DEFAULT = 'en'
EVENTS_TRACKS_MODES = ('library', 'generate')
EVENTS_TRACKS_MODE_DEFAULT = 'library'
EVENTS_TRACKS_MAX_DEFAULT = 25
EVENTS_TRACKS_MAX_RANGE = (10, 100)
EVENTS_TRACKS_DEDUPE_DEFAULT = True
EVENTS_CAR_PICK_MODES = ('random', 'player', 'vote')
EVENTS_CAR_PICK_MODE_DEFAULT = 'random'

# Work / solo mission settings, stored in mission_config.txt next to
# settings.txt.  Vehicle classes are restricted per job type and mod models
# can be overridden manually when the info.json heuristic misses a van/pickup.
MISSION_CONFIG_FILE = 'mission_config.txt'
BUS_ROUTES_FILE = 'bus_routes.txt'
BUS_ROUTES_ACK_FILE = 'bus_routes_ack.txt'
PLAYER_RESET_ACK_FILE = 'player_reset_ack.txt'
MISSION_TAXI_CLASSES_DEFAULT = ('passenger',)
MISSION_DELIVERY_CLASSES_DEFAULT = ('pickup_van',)
MISSION_OFFER_TIMEOUT_DEFAULT = 90
MISSION_OFFER_TIMEOUT_RANGE = (10, 600)
MISSION_ACTIVE_TIMEOUT_DEFAULT = 1200
MISSION_ACTIVE_TIMEOUT_RANGE = (60, 7200)
MISSION_TARIFF_SCALE_DEFAULT = 1.0
MISSION_TARIFF_SCALE_RANGE = (0.5, 2.0)
MISSION_TARIFF_SCALE_STEP = 0.01
MISSION_TAXI_DAMAGE_LIMIT_DEFAULT = 50
MISSION_TAXI_DAMAGE_LIMIT_RANGE = (20, 90)
MISSION_HARSH_COOLDOWN_DEFAULT = 2
MISSION_HARSH_COOLDOWN_RANGE = (1, 10)
MISSION_LOADING_TIMEOUT_DEFAULT = 45
MISSION_LOADING_TIMEOUT_RANGE = (10, 120)
MISSION_TRIP_EXTRA_TIME_DEFAULT = 0
MISSION_TRIP_EXTRA_TIME_RANGE = (0, 300)
MISSION_RATING_WINDOW_DEFAULT = 100
MISSION_RATING_WINDOW_RANGE = (20, 500)
MISSION_PICKUP_GRACE_DEFAULT = 30
MISSION_PICKUP_GRACE_RANGE = (0, 120)
MISSION_PICKUP_LATE_FEE_DEFAULT = 15
MISSION_PICKUP_LATE_FEE_RANGE = (0, 50)
MISSION_WAITING_FREE_SECONDS_DEFAULT = 10
MISSION_WAITING_FREE_SECONDS_RANGE = (0, 60)
MISSION_WAITING_PAY_PER_SEC_DEFAULT = 2
MISSION_WAITING_PAY_PER_SEC_RANGE = (0, 10)
MISSION_RATING_BONUS_MAX_DEFAULT = 10
MISSION_RATING_BONUS_MAX_RANGE = (0, 25)
MISSION_CARGO_WEIGHT_BONUS_MAX_DEFAULT = 10
MISSION_CARGO_WEIGHT_BONUS_MAX_RANGE = (0, 25)
MISSION_EVENTS_ENABLED_DEFAULT = 0
MISSION_NO_SHOW_CHANCE_DEFAULT = 10
MISSION_NO_SHOW_CHANCE_RANGE = (0, 50)
MISSION_ADDRESS_CHANGE_CHANCE_DEFAULT = 15
MISSION_ADDRESS_CHANGE_CHANCE_RANGE = (0, 50)
MISSION_MULTI_STOP_ENABLED_DEFAULT = 0
MISSION_MULTI_STOP_CHANCE_DEFAULT = 25
MISSION_MULTI_STOP_CHANCE_RANGE = (0, 50)
MISSION_CHAINING_ENABLED_DEFAULT = 0
MISSION_INT_SETTINGS = (
    ('pickup_grace', MISSION_PICKUP_GRACE_DEFAULT, MISSION_PICKUP_GRACE_RANGE),
    ('pickup_late_fee', MISSION_PICKUP_LATE_FEE_DEFAULT, MISSION_PICKUP_LATE_FEE_RANGE),
    ('waiting_free_seconds', MISSION_WAITING_FREE_SECONDS_DEFAULT,
     MISSION_WAITING_FREE_SECONDS_RANGE),
    ('waiting_pay_per_sec', MISSION_WAITING_PAY_PER_SEC_DEFAULT,
     MISSION_WAITING_PAY_PER_SEC_RANGE),
    ('rating_bonus_max', MISSION_RATING_BONUS_MAX_DEFAULT, MISSION_RATING_BONUS_MAX_RANGE),
    ('cargo_weight_bonus_max', MISSION_CARGO_WEIGHT_BONUS_MAX_DEFAULT,
     MISSION_CARGO_WEIGHT_BONUS_MAX_RANGE),
    ('no_show_chance', MISSION_NO_SHOW_CHANCE_DEFAULT, MISSION_NO_SHOW_CHANCE_RANGE),
    ('address_change_chance', MISSION_ADDRESS_CHANGE_CHANCE_DEFAULT,
     MISSION_ADDRESS_CHANGE_CHANCE_RANGE),
    ('multi_stop_chance', MISSION_MULTI_STOP_CHANCE_DEFAULT, MISSION_MULTI_STOP_CHANCE_RANGE),
)
MISSION_FLAG_SETTINGS = (
    ('events_enabled', MISSION_EVENTS_ENABLED_DEFAULT),
    ('multi_stop_enabled', MISSION_MULTI_STOP_ENABLED_DEFAULT),
    ('chaining_enabled', MISSION_CHAINING_ENABLED_DEFAULT),
)
MISSION_INT_SETTINGS_MAP = {key: (default, limits)
                            for key, default, limits in MISSION_INT_SETTINGS}
MISSION_FLAG_SETTINGS_MAP = dict(MISSION_FLAG_SETTINGS)

# Curated stock list.  `vehicle_class` is the pool-filter category, while
# `category` stays the human-readable body style.  Heavy/special vehicles are
# marked default_enabled=False so existing pools keep their old composition
# unless the operator explicitly opts in.
ROULETTE_VANILLA_CARS = [
    {"model": "autobello", "name": "Autobello Piccolina", "category": "Классика / Микро", "vehicle_class": "passenger"},
    {"model": "barstow", "name": "Gavril Barstow", "category": "Маслкар", "vehicle_class": "passenger"},
    {"model": "bastion", "name": "Bruckell Bastion", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "bluebuck", "name": "Gavril Bluebuck", "category": "Классика", "vehicle_class": "passenger"},
    {"model": "bolide", "name": "Civetta Bolide", "category": "Спорткар", "vehicle_class": "passenger"},
    {"model": "burnside", "name": "Burnside Special", "category": "Классика", "vehicle_class": "passenger"},
    {"model": "bx", "name": "Ibishu BX-Series", "category": "Спорткупе", "vehicle_class": "passenger"},
    {"model": "covet", "name": "Ibishu Covet", "category": "Хэтчбек", "vehicle_class": "passenger"},
    {"model": "etk800", "name": "ETK 800-Series", "category": "Седан / Универсал", "vehicle_class": "passenger"},
    {"model": "etkc", "name": "ETK K-Series", "category": "Спорткупе", "vehicle_class": "passenger"},
    {"model": "etki", "name": "ETK I-Series", "category": "Классика", "vehicle_class": "passenger"},
    {"model": "fullsize", "name": "Gavril Grand Marshal", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "hopper", "name": "Ibishu Hopper", "category": "Внедорожник", "vehicle_class": "offroad"},
    {"model": "lansdale", "name": "Soliad Lansdale", "category": "Минивэн", "vehicle_class": "pickup_van"},
    {"model": "legran", "name": "Bruckell LeGran", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "midsize", "name": "Ibishu Pessima (1996-2000)", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "miramar", "name": "Ibishu Miramar", "category": "Классика", "vehicle_class": "passenger"},
    {"model": "moonhawk", "name": "Bruckell Moonhawk", "category": "Маслкар", "vehicle_class": "passenger"},
    {"model": "nine", "name": "Bruckell Nine", "category": "Ретро", "vehicle_class": "passenger"},
    {"model": "pessima", "name": "Ibishu Pessima (1988-1991)", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "pickup", "name": "Gavril D-Series", "category": "Пикап", "vehicle_class": "pickup_van"},
    {"model": "pigeon", "name": "Ibishu Pigeon", "category": "3-колёсный угар", "vehicle_class": "other"},
    {"model": "roamer", "name": "Gavril Roamer", "category": "Внедорожник", "vehicle_class": "offroad"},
    {"model": "sbr", "name": "Hirochi SBR4", "category": "Спорткар", "vehicle_class": "passenger"},
    {"model": "scintilla", "name": "Civetta Scintilla", "category": "Суперкар", "vehicle_class": "passenger"},
    {"model": "sunburst2", "name": "Hirochi Sunburst", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "starlander", "name": "Hirochi Starlander", "category": "Внедорожник / Пикап", "vehicle_class": "pickup_van"},
    {"model": "van", "name": "Gavril H-Series", "category": "Фургон", "vehicle_class": "pickup_van"},
    {"model": "vivace", "name": "Cherrier FCV", "category": "Хэтчбек", "vehicle_class": "passenger"},
    {"model": "wendover", "name": "Soliad Wendover", "category": "Купе", "vehicle_class": "passenger"},
    {"model": "wigeon", "name": "Ibishu Wigeon", "category": "Микрокар", "vehicle_class": "passenger"},
    # Heavy / commercial / specialist stock vehicles.  Added for the class
    # filter; disabled by default for fresh configs.
    {"model": "us_semi", "name": "Gavril T-Series", "category": "Тягач / Semi", "vehicle_class": "truck", "default_enabled": False},
    {"model": "md_series", "name": "Gavril MD-Series", "category": "Средний грузовик", "vehicle_class": "truck", "default_enabled": False},
    {"model": "midtruck", "name": "Autobello Stambecco", "category": "Средний грузовик", "vehicle_class": "truck", "default_enabled": False},
    {"model": "percheron", "name": "Cherrier Percheron", "category": "Тяжёлый грузовик", "vehicle_class": "truck", "default_enabled": False},
    {"model": "dumptruck", "name": "Hirochi HT-55", "category": "Самосвал", "vehicle_class": "truck", "default_enabled": False},
    {"model": "racetruck", "name": "SP Dunekicker", "category": "Гоночный грузовик", "vehicle_class": "truck", "default_enabled": False},
    {"model": "citybus", "name": "Wentward DT40L", "category": "Городской автобус", "vehicle_class": "bus", "default_enabled": False},
    {"model": "large_roller", "name": "Large Roller", "category": "Дорожный каток", "vehicle_class": "other", "default_enabled": False},
    {"model": "wl40", "name": "Hirochi WL-40", "category": "Колёсный погрузчик", "vehicle_class": "other", "default_enabled": False},
    {"model": "rockbouncer", "name": "SP Rockbasher", "category": "Скалолаз", "vehicle_class": "offroad", "default_enabled": False},
    {"model": "atv", "name": "FPU Wydra", "category": "Квадроцикл", "vehicle_class": "offroad", "default_enabled": False},
    {"model": "utv", "name": "Hirochi Aurata", "category": "Мотовездеход", "vehicle_class": "offroad", "default_enabled": False},
]

ROULETTE_VANILLA_MODELS = {c["model"] for c in ROULETTE_VANILLA_CARS}
ROULETTE_VANILLA_MODELS_LOWER = {model.lower() for model in ROULETTE_VANILLA_MODELS}
# New stock vehicles added to the catalog after a saved pool_config already
# existed. Bump the version when adding a default-enabled base car so existing
# configs pick it up once; later saves preserve the user's choice.
EVENTS_VANILLA_CATALOG_VERSION = 2
EVENTS_VANILLA_ADDED_BY_VERSION = {2: ("starlander",)}

HEAVY_KEYWORDS = ('truck', 'semi', 'bus', 'trailer', 'prop', 'heavy', 'utility', 'tractor', 'tanker', 'loader', 'roller', 'container')


def _vehicle_class_label(class_key):
    return EVENTS_CLASS_LABELS.get(class_key, EVENTS_CLASS_LABELS["other"])


def classify_mod_vehicle(model, vehicle_type='', name=''):
    """Best-effort class for a mod vehicle from its metadata/model name.

    info.json has no standardized class field, so this is a heuristic and is
    only used for filtering the dashboard-side pool.
    """
    text = ' '.join(str(part or '') for part in (model, vehicle_type, name)).lower()
    if any(word in text for word in ('bus', 'coach', 'minibus')):
        return 'bus'
    if any(word in text for word in ('trailer', 'prop', 'container')):
        return 'other'
    # Check vans/pickups before trucks: a "Cargo Van" must not become a truck
    # just because its type or name contains "cargo".
    if any(word in text for word in ('pickup', 'van', 'minivan', 'gazelle',
                                     'газель', 'фургон', 'пикап', 'transporter',
                                     'transit', 'sprinter')):
        return 'pickup_van'
    if any(word in text for word in (
            'semi', 'truck', 'lorry', 'tanker', 'dump', 'tipper', 'cargo',
            'flatbed', 'percheron')):
        return 'truck'
    if any(word in text for word in (
            'offroad', 'off-road', 'suv', '4x4', 'crawler', 'rock', 'atv',
            'utv', 'buggy', 'baja')):
        return 'offroad'
    if any(word in text for word in (
            'loader', 'roller', 'forklift', 'excavator', 'crane', 'tractor')):
        return 'other'
    if any(word in text for word in (
            'sedan', 'coupe', 'hatch', 'sport', 'super', 'car', 'wagon',
            'race')):
        return 'passenger'
    return 'other'


# --- Best-effort power metadata -------------------------------------------
# BeamNG's info.json does not standardize engine power.  We only accept a
# value when it is explicitly labelled as horsepower (info.json key or a
# config name like "base_350hp").  Anything else stays unknown and is kept in
# the pool instead of being silently guessed.
_POWER_INFO_KEYS = (
    'horsepower', 'power_hp', 'max_power_hp', 'engine_power_hp', 'engine_hp',
    'max_hp', 'hp', 'bhp', 'whp',
)
_POWER_INFO_SOFT_KEYS = ('power', 'maxpower', 'max_power', 'enginepower', 'engine_power')
_POWER_UNIT_RE = re.compile(r'(\d{2,4})\s*(?:hp|bhp|whp|ps|л\.?\s*с\.?)', re.IGNORECASE)
_POWER_CONFIG_RE = re.compile(
    r'(?:^|[^a-z0-9])(\d{2,4})\s*(?:hp|bhp|whp|ps|л\.?\s*с\.?)(?:$|[^a-z0-9])',
    re.IGNORECASE,
)


def _coerce_power_hp(value, allow_plain=False):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        hp = int(value)
        return hp if 20 <= hp <= 3000 else None
    if isinstance(value, str):
        match = _POWER_UNIT_RE.search(value)
        if match:
            hp = int(match.group(1))
            return hp if 20 <= hp <= 3000 else None
        if allow_plain:
            match = re.fullmatch(r'\s*(\d{2,4})\s*', value)
            if match:
                hp = int(match.group(1))
                return hp if 20 <= hp <= 3000 else None
    return None


def _info_power_hp(info):
    """Return (hp, source) only for explicitly horsepower-labelled metadata."""
    if not isinstance(info, dict):
        return None, None
    lowered = {str(key).strip().lower(): value for key, value in info.items()}
    for key in _POWER_INFO_KEYS:
        if key in lowered:
            hp = _coerce_power_hp(lowered[key], allow_plain=True)
            if hp:
                return hp, 'info'
    for key in _POWER_INFO_SOFT_KEYS:
        value = lowered.get(key)
        # A bare number in a generic "power" field is ambiguous (hp vs kW),
        # so only a string with an explicit unit is trusted here.
        if isinstance(value, str):
            hp = _coerce_power_hp(value, allow_plain=False)
            if hp:
                return hp, 'info'
    return None, None


def _config_power_hp(config_name):
    """Power encoded in a config name, e.g. "base_350hp" -> 350."""
    match = _POWER_CONFIG_RE.search(str(config_name or ''))
    if not match:
        return None
    hp = int(match.group(1))
    return hp if 20 <= hp <= 3000 else None


# BeamNG ships precomputed power in `info_<config>.json` as metric horsepower
# (PS). The in-game garage shows hp as PS * 0.98632. Vanilla vehicles live in
# the game install, not on the BeamMP server, so their per-config values are
# shipped in a generated JSON next to this file.
PS_TO_HP = 0.98632
_VANILLA_POWER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vanilla_power_ps.json')
_VANILLA_POWER_CACHE = {'mtime': None, 'data': {}}


def _ps_to_hp(value):
    try:
        ps = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if ps <= 0:
        return None
    hp = ps * PS_TO_HP
    return round(hp, 1) if 20 <= hp <= 4000 else None


def _load_vanilla_power_ps():
    """model -> {config_name: Power_in_PS} from the shipped JSON."""
    try:
        st = os.stat(_VANILLA_POWER_PATH)
    except OSError:
        return {}
    if _VANILLA_POWER_CACHE['mtime'] == st.st_mtime_ns:
        return _VANILLA_POWER_CACHE['data']
    try:
        with open(_VANILLA_POWER_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    _VANILLA_POWER_CACHE['mtime'] = st.st_mtime_ns
    _VANILLA_POWER_CACHE['data'] = data
    return data


# Vanilla transmission types ship in the same info_<config>.json files but are
# extracted next to the power data because the BeamMP host has no game content.
_VANILLA_TRANSMISSION_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'vanilla_transmission.json')
_VANILLA_TRANSMISSION_CACHE = {'mtime': None, 'data': {}}


def _normalize_transmission(value):
    """Map a raw Transmission value to a known key, or None if unknown."""
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    return key if key in EVENTS_TRANSMISSION_LABELS else None


def _load_vanilla_transmission():
    """model -> {config_name: normalized transmission} from the shipped JSON."""
    try:
        st = os.stat(_VANILLA_TRANSMISSION_PATH)
    except OSError:
        return {}
    if _VANILLA_TRANSMISSION_CACHE['mtime'] == st.st_mtime_ns:
        return _VANILLA_TRANSMISSION_CACHE['data']
    try:
        with open(_VANILLA_TRANSMISSION_PATH, 'r', encoding='utf-8') as f:
            raw = json.load(f)
    except Exception:
        raw = {}
    data = {}
    if isinstance(raw, dict):
        for model, configs in raw.items():
            if not isinstance(configs, dict):
                continue
            clean = {}
            for config_name, transmission in configs.items():
                normalized = _normalize_transmission(transmission)
                if normalized:
                    clean[str(config_name)] = normalized
            if clean:
                data[str(model)] = clean
    _VANILLA_TRANSMISSION_CACHE['mtime'] = st.st_mtime_ns
    _VANILLA_TRANSMISSION_CACHE['data'] = data
    return data


# Per-config vehicle metadata (weight, drivetrain, top speed, acceleration,
# torque, induction, preview image) extracted from the same info_<config>.json
# files and shipped preview file names.  Generated by
# scripts/generate_vanilla_stats.py.
_PREVIEW_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')
_POOL_META_FIELDS = ('hp', 'weight', 'drive', 'trans', 'top', 'accel',
                     'torque', 'induction', 'preview')
_VANILLA_STATS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'vanilla_stats.json')
_VANILLA_STATS_CACHE = {'mtime': None, 'data': {}}


def _pool_meta_text(value, limit=120):
    """Sanitize a text metadata value for the pipe-delimited pool format."""
    if value is None:
        return ''
    text = re.sub(r'[\x00-\x1f\x7f|,;~]+', ' ', str(value))
    text = re.sub(r'\s{2,}', ' ', text).strip()
    return text[:limit]


def _coerce_positive_number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(num) or num <= 0:
        return None
    return num


def _normalize_stats_entry(entry):
    """Validate/clean one per-config stats dict."""
    if not isinstance(entry, dict):
        return {}
    out = {}
    hp = _coerce_positive_number(entry.get('hp'))
    if hp is not None and 1 <= hp <= 4000:
        out['hp'] = round(hp, 1)
    weight = _coerce_positive_number(entry.get('weight'))
    if weight is not None:
        weight_int = int(round(weight))
        if 1 <= weight_int <= 100000:
            out['weight'] = weight_int
    drive = _pool_meta_text(entry.get('drive'), 24).upper()
    if drive:
        out['drive'] = drive
    trans = _normalize_transmission(entry.get('trans'))
    if trans:
        out['trans'] = trans
    top = _coerce_positive_number(entry.get('top'))
    if top is not None:
        top_int = int(round(top))
        if 1 <= top_int <= 1000:
            out['top'] = top_int
    accel = _coerce_positive_number(entry.get('accel'))
    if accel is not None:
        accel_r = round(accel, 1)
        if 0.1 <= accel_r <= 200:
            out['accel'] = accel_r
    torque = _coerce_positive_number(entry.get('torque'))
    if torque is not None:
        torque_int = int(round(torque))
        if 1 <= torque_int <= 100000:
            out['torque'] = torque_int
    induction = _pool_meta_text(entry.get('induction'), 48)
    if induction:
        out['induction'] = induction
    preview = _pool_meta_text(entry.get('preview'), 160)
    if preview:
        out['preview'] = preview
    return out


def _config_stats_from_info(info):
    """Per-config metadata from one BeamNG info_<config>.json dict."""
    if not isinstance(info, dict):
        return {}
    lowered = {str(key).strip().lower(): value
               for key, value in info.items()}
    raw = {}
    hp = _ps_to_hp(lowered.get('power'))
    if hp:
        raw['hp'] = hp
    if lowered.get('weight') is not None:
        raw['weight'] = lowered.get('weight')
    if lowered.get('drivetrain'):
        raw['drive'] = lowered.get('drivetrain')
    transmission = _normalize_transmission(lowered.get('transmission'))
    if transmission:
        raw['trans'] = transmission
    top_ms = _coerce_positive_number(lowered.get('top speed'))
    if top_ms is not None:
        raw['top'] = top_ms * 3.6
    if lowered.get('0-100 km/h') is not None:
        raw['accel'] = lowered.get('0-100 km/h')
    if lowered.get('torque') is not None:
        raw['torque'] = lowered.get('torque')
    if lowered.get('induction type'):
        raw['induction'] = lowered.get('induction type')
    return _normalize_stats_entry(raw)


# --- Mod stats derived from .pc configs + jbeam engine curves -------------
# Many mods ship .pc configs and jbeam engine parts without Power in
# info_<config>.json, or without info files at all.  Peak power can still be
# estimated from the engine torque curve: P(kW) = M(Nm) * n(rpm) * 2*pi / 60000.
# Such values are marked with power_source='jbeam_config' and shown as an
# estimate in the UI, never as exact info-file data.  An explicit power rating
# in an ECU name/key (e.g. "TCe 90 ECU", "dCi 95 ECU") wins when it is higher.
_JB_POWER_SOURCE = 'jbeam_config'
_JB_ECU_NAME_RE = re.compile(
    r'\b(?:tce|dci|tsi|tdi|cdi|gdi|blue(?:tec)?)\s+(?:blue\s+)?(\d{2,4})\b',
    re.IGNORECASE)
_JB_ECU_KEY_SUFFIX_RE = re.compile(r'_(\d{2,4})$')
_JB_ECU_SKIP_WORDS = ('stock', 'stage', 'rally', 'speed', 'limiter',
                      'electric', 'adjustable')
_JB_NUM_PAIR_RE = re.compile(
    r'\[\s*([0-9]+(?:\.[0-9]+)?)\s*,\s*([0-9]+(?:\.[0-9]+)?)\s*\]')
_JB_DERIVED_CACHE = {}
_JB_DERIVED_CACHE_LOCK = threading.Lock()
_JB_DERIVED_CACHE_MAX = 8


def _jbeam_strip_comments(text):
    """Drop // and /* */ comments from jbeam text, keeping strings intact."""
    out = []
    i = 0
    n = len(text)
    in_str = False
    esc = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '/':
            while i < n and text[i] != '\n':
                i += 1
            out.append('\n')
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '*':
            i += 2
            while i + 1 < n and not (text[i] == '*' and text[i + 1] == '/'):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    return ''.join(out)


def _jbeam_matching_brace(text, start, opener='{', closer='}'):
    """Index right after the bracket matching text[start], or -1."""
    depth = 0
    in_str = False
    esc = False
    i = start
    n = len(text)
    while i < n:
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
        elif c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _jbeam_part_blocks(text):
    """Yield (part_name, block_text) for top-level jbeam object members.

    Handles comments, trailing/missing commas and concatenated root objects.
    Malformed input yields whatever complete blocks could be read.
    """
    n = len(text)
    pos = 0
    while pos < n:
        root = text.find('{', pos)
        if root < 0:
            return
        root_end = _jbeam_matching_brace(text, root)
        if root_end < 0:
            return
        i = root + 1
        while i < root_end - 1:
            c = text[i]
            if c != '"':
                i += 1
                continue
            j = i + 1
            chars = []
            while j < root_end:
                ch = text[j]
                if ch == '\\' and j + 1 < root_end:
                    chars.append(text[j:j + 2])
                    j += 2
                    continue
                if ch == '"':
                    break
                chars.append(ch)
                j += 1
            key = ''.join(chars)
            k = j + 1
            while k < root_end and text[k] in ' \t\r\n':
                k += 1
            if k >= root_end or text[k] != ':':
                i = j + 1
                continue
            k += 1
            while k < root_end and text[k] in ' \t\r\n':
                k += 1
            if k < root_end and text[k] == '{':
                block_end = _jbeam_matching_brace(text, k)
                if block_end < 0 or block_end > root_end:
                    i = j + 1
                    continue
                yield key, text[k:block_end]
                i = block_end
                continue
            i = j + 1
        pos = root_end


def _jbeam_torque_curve(block):
    """Return [(rpm, Nm), ...] from the first "torque": [...] in a block."""
    match = re.search(r'"torque"\s*:\s*\[', block)
    if not match:
        return None
    start = match.end() - 1
    end = _jbeam_matching_brace(block, start, '[', ']')
    if end < 0:
        return None
    pairs = []
    for pair in _JB_NUM_PAIR_RE.finditer(block[start:end]):
        rpm = float(pair.group(1))
        torque = float(pair.group(2))
        if 0 <= rpm <= 30000 and 0 <= torque <= 5000:
            pairs.append((rpm, torque))
    return pairs or None


def _jbeam_ecu_power_ps(part_key, block):
    """Explicit power rating (PS) encoded in an ECU part name/key, or None."""
    match = re.search(r'"name"\s*:\s*"([^"]+)"', block[:400])
    name = match.group(1) if match else ''
    rating = _JB_ECU_NAME_RE.search(name)
    if rating:
        value = int(rating.group(1))
        if 40 <= value <= 1500:
            return value
    low = name.lower()
    if 'ecu' in low and not any(w in low for w in _JB_ECU_SKIP_WORDS):
        suffix = _JB_ECU_KEY_SUFFIX_RE.search(str(part_key or ''))
        if suffix:
            value = int(suffix.group(1))
            if 40 <= value <= 1500:
                return value
    return None


def _jbeam_engine_index(zf, jbeam_names):
    """Parse engine torque curves, turbo parts and ECU ratings from jbeam."""
    engines = {}
    turbo_parts = set()
    ecu_hp = {}
    for name in jbeam_names:
        try:
            raw = zf.read(name).decode('utf-8', errors='ignore')
        except Exception:
            continue
        if '"torque"' not in raw and '"turbocharger"' not in raw:
            continue
        text = _jbeam_strip_comments(raw)
        for key, block in _jbeam_part_blocks(text):
            if '"torque"' in block:
                curve = _jbeam_torque_curve(block)
                if curve:
                    best_kw = 0.0
                    max_torque = 0.0
                    for rpm, torque in curve:
                        kw = torque * rpm * 2.0 * math.pi / 60000.0
                        if kw > best_kw:
                            best_kw = kw
                        if torque > max_torque:
                            max_torque = torque
                    hp = _ps_to_hp(best_kw * 1.35962)
                    if hp and max_torque > 0:
                        engines[key] = {
                            'hp': hp,
                            'torque': int(round(max_torque)),
                            'electric': '"electricMotor"' in block,
                        }
            if '"turbocharger"' in block:
                turbo_parts.add(key)
            if 'ecu' in key.lower():
                rating_ps = _jbeam_ecu_power_ps(key, block)
                if rating_ps:
                    hp = _ps_to_hp(rating_ps)
                    if hp:
                        ecu_hp[key] = hp
    return engines, turbo_parts, ecu_hp


def _pc_transmission(parts):
    """Normalized transmission type from .pc transmission/transaxle parts."""
    for key, value in parts.items():
        if not isinstance(value, str):
            continue
        low_key = str(key).lower()
        low_val = value.lower()
        if (not any(w in low_key for w in ('transmission', 'transaxle', 'gearbox'))
                and 'transmission' not in low_val
                and 'transaxle' not in low_val):
            continue
        if 'cvt' in low_val:
            return 'cvt'
        if 'dct' in low_val or 'dsg' in low_val:
            return 'dct'
        if 'sequential' in low_val:
            return 'sequential'
        if (re.search(r'(?:^|[_\-\s])(?:\d)?m(?:[_\-\s]|$)', low_val)
                or 'manual' in low_val):
            return 'manual'
        if (re.search(r'(?:^|[_\-\s])(?:\d)?a(?:[_\-\s]|$)', low_val)
                or 'automatic' in low_val or 'auto' in low_val):
            return 'automatic'
    return None


def _pc_drive(parts):
    """Drivetrain layout from .pc transfer case part, or None."""
    for key, value in parts.items():
        if not isinstance(value, str):
            continue
        low_key = str(key).lower()
        low_val = value.lower()
        if ('transfer_case' not in low_key and 'transfer_case' not in low_val
                and 'transfercase' not in low_val):
            continue
        if 'awd' in low_val or '4wd' in low_val or '4x4' in low_val:
            return 'AWD'
        if 'rwd' in low_val:
            return 'RWD'
        if 'fwd' in low_val:
            return 'FWD'
    return None


def _pc_config_stats(pc, engines, turbo_parts, ecu_hp):
    """Derive one config's stats from its .pc parts and jbeam engine index."""
    if not isinstance(pc, dict):
        return {}
    parts = pc.get('parts')
    if not isinstance(parts, dict):
        return {}
    values = [value for value in parts.values() if isinstance(value, str)]
    engine_key = None
    for key, value in parts.items():
        if not isinstance(value, str) or value not in engines:
            continue
        if any(word in str(key).lower() for word in ('engine', 'motor')):
            engine_key = value
            break
        if engine_key is None:
            engine_key = value
    if engine_key is None:
        return {}
    engine = engines[engine_key]
    hp = engine['hp']
    for value in values:
        rating = ecu_hp.get(value)
        if rating and rating > hp:
            hp = rating
    stats = {'hp': hp, 'torque': engine['torque']}
    if engine.get('electric'):
        stats['induction'] = 'Electric'
    elif any(value in turbo_parts for value in values):
        stats['induction'] = 'Turbo'
    else:
        stats['induction'] = 'NA'
    transmission = _pc_transmission(parts)
    if transmission:
        stats['trans'] = transmission
    drive = _pc_drive(parts)
    if drive:
        stats['drive'] = drive
    return stats


def _derive_mod_zip_stats(zf, fpath, names, vehicles):
    """Per-config estimate for mods lacking Power in info_<config>.json.

    Returns {model: {config: stats}} for configs missing an exact power
    value.  Results are cached per zip (path, mtime, size) so the 10s scan
    cache refresh does not re-read .pc/jbeam files from large archives.
    """
    needed = {}
    for model, v_data in vehicles.items():
        pcs = v_data.get('pcs') or []
        if not pcs:
            continue
        info_power = v_data.get('config_power_info') or {}
        missing = {cfg for cfg in pcs if cfg not in info_power}
        if missing:
            needed[model] = missing
    if not needed:
        return {}
    try:
        stat = os.stat(fpath)
        signature = (os.path.abspath(fpath), stat.st_mtime_ns, stat.st_size)
    except OSError:
        signature = None
    if signature is not None:
        with _JB_DERIVED_CACHE_LOCK:
            cached = _JB_DERIVED_CACHE.get(signature)
        if cached is not None:
            return {
                model: {cfg: stats for cfg, stats in cfg_map.items()
                        if cfg in needed.get(model, ())}
                for model, cfg_map in cached.items()
                if model in needed
            }
    result = {}
    low_names = [(name, name.lower()) for name in names]
    for model, wanted in needed.items():
        low_prefix = f'vehicles/{model.lower()}/'
        pc_names = [
            name for name, low in low_names
            if low.startswith(low_prefix) and low.count('/') == 2
            and low.endswith('.pc')
            and not low.rsplit('/', 1)[-1].startswith('.')
        ]
        if not pc_names:
            continue
        jbeam_names = [
            name for name, low in low_names
            if low.startswith(low_prefix) and low.endswith('.jbeam')
        ]
        engines, turbo_parts, ecu_hp = _jbeam_engine_index(zf, jbeam_names)
        if not engines:
            continue
        cfg_stats = {}
        for pc_name in pc_names:
            cfg_name = pc_name.rsplit('/', 1)[-1][:-3]
            if cfg_name not in wanted:
                continue
            try:
                raw = zf.read(pc_name).decode('utf-8', errors='ignore')
            except Exception:
                continue
            pc = _json_loads_tolerant(raw)
            if not isinstance(pc, dict):
                continue
            stats = _pc_config_stats(pc, engines, turbo_parts, ecu_hp)
            if stats:
                cfg_stats[cfg_name] = stats
        if cfg_stats:
            result[model] = cfg_stats
    if signature is not None:
        with _JB_DERIVED_CACHE_LOCK:
            _JB_DERIVED_CACHE[signature] = result
            while len(_JB_DERIVED_CACHE) > _JB_DERIVED_CACHE_MAX:
                _JB_DERIVED_CACHE.pop(next(iter(_JB_DERIVED_CACHE)))
    return result


def _load_vanilla_stats():
    """model -> {config_name: normalized metadata} from the shipped JSON."""
    try:
        st = os.stat(_VANILLA_STATS_PATH)
    except OSError:
        return {}
    if _VANILLA_STATS_CACHE['mtime'] == st.st_mtime_ns:
        return _VANILLA_STATS_CACHE['data']
    try:
        with open(_VANILLA_STATS_PATH, 'r', encoding='utf-8') as f:
            raw = json.load(f)
    except Exception:
        raw = {}
    data = {}
    if isinstance(raw, dict):
        for model, configs in raw.items():
            if not isinstance(configs, dict):
                continue
            clean = {}
            for config_name, entry in configs.items():
                normalized = _normalize_stats_entry(entry)
                if normalized:
                    clean[str(config_name)] = normalized
            if clean:
                data[str(model)] = clean
    _VANILLA_STATS_CACHE['mtime'] = st.st_mtime_ns
    _VANILLA_STATS_CACHE['data'] = data
    return data


def _preview_rank(filename):
    ext = os.path.splitext(str(filename or ''))[1].lower()
    try:
        return _PREVIEW_EXTENSIONS.index(ext)
    except ValueError:
        return len(_PREVIEW_EXTENSIONS)


def _merge_preview_file(previews, filename):
    """Remember one zip preview filename under its lowercase config stem."""
    if not isinstance(previews, dict) or not isinstance(filename, str):
        return
    if not filename or filename.startswith('.'):
        return
    ext = os.path.splitext(filename)[1].lower()
    if ext not in _PREVIEW_EXTENSIONS:
        return
    stem = os.path.splitext(filename)[0].lower()
    if not stem:
        return
    current = previews.get(stem)
    if current is None or _preview_rank(filename) < _preview_rank(current):
        previews[stem] = filename


def _merge_preview_map(previews, source):
    if not isinstance(previews, dict) or not isinstance(source, dict):
        return
    for filename in source.values():
        _merge_preview_file(previews, filename)


def _merge_stats_into(target, source, overwrite=False):
    """Copy known per-config stats fields into target, skipping empty values."""
    if not isinstance(target, dict) or not isinstance(source, dict):
        return target
    for key, value in source.items():
        if value is None or value == '':
            continue
        if overwrite or not target.get(key):
            target[key] = value
    return target


def _resolve_preview(previews, model, cfg_name, allow_default=True):
    """Return the VFS preview path for a config, or '' when none exists."""
    if not isinstance(previews, dict):
        return ''
    filename = previews.get(str(cfg_name or '').lower())
    if not filename and allow_default:
        filename = previews.get('default')
    if not filename:
        return ''
    model_part = _pool_meta_text(
        str(model or '').replace('/', '').replace('\\', ''), 64)
    file_part = _pool_meta_text(str(filename).replace('\\', '/'), 160)
    if not model_part or not file_part:
        return ''
    return f'/vehicles/{model_part}/{file_part}'


def _format_pool_number(value, digits=1, integer=False):
    num = _coerce_positive_number(value)
    if num is None:
        return ''
    if integer:
        return str(int(round(num)))
    rounded = round(num, digits)
    return f'{rounded:.{digits}f}'


def _format_pool_meta(field, value):
    if value is None or value == '':
        return ''
    if field in ('hp', 'accel'):
        return _format_pool_number(value, digits=1)
    if field in ('weight', 'top', 'torque'):
        return _format_pool_number(value, digits=0, integer=True)
    if field == 'trans':
        return _normalize_transmission(value) or ''
    if field == 'drive':
        return _pool_meta_text(value, 24).upper()
    if field == 'induction':
        return _pool_meta_text(value, 48)
    if field == 'preview':
        return _pool_meta_text(value, 160)
    return ''


def _pool_metadata_columns(configs, meta_by_cfg):
    """Build the 9 comma-separated metadata columns aligned 1:1 with configs.

    Returns ``(safe_configs_csv, columns)``.  Every column has exactly one
    entry per emitted config (empty cells included), so the server can align
    metadata after configs were filtered by power/transmission.
    """
    names = []
    safe_names = []
    for cfg_name in configs:
        safe = _pool_text(cfg_name, 200)
        if safe:
            names.append(cfg_name)
            safe_names.append(safe)
    columns = []
    for field in _POOL_META_FIELDS:
        cells = []
        for cfg_name in names:
            entry = meta_by_cfg.get(cfg_name)
            if not isinstance(entry, dict):
                entry = {}
            cells.append(_format_pool_meta(field, entry.get(field)))
        columns.append(','.join(cells))
    return ','.join(safe_names), columns


def _json_loads_tolerant(raw):
    """json.loads that tolerates comments and trailing commas.

    Third-party info_<config>.json files are not always strict JSON.
    """
    if not isinstance(raw, str):
        return None
    text = raw.lstrip('\ufeff')
    try:
        return json.loads(text)
    except Exception:
        pass
    out = []
    i = 0
    n = len(text)
    in_str = False
    esc = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '/':
            while i < n and text[i] != '\n':
                i += 1
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '*':
            i += 2
            while i + 1 < n and not (text[i] == '*' and text[i + 1] == '/'):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    cleaned = re.sub(r',\s*([}\]])', r'\1', ''.join(out))
    try:
        return json.loads(cleaned)
    except Exception:
        return None

_MOD_VEHICLES_CACHE = {'signature': None, 'ts': 0.0, 'data': None, 'vanilla_configs': {}}
_EVENTS_CONFIG_CACHE = {'signature': None, 'ts': 0.0, 'config': None, 'vehicles': None}
_ACTIVE_POOL_CACHE = {'signature': None, 'ts': 0.0, 'lines': None, 'stats': None}
_MOD_CACHE_LOCK = threading.RLock()
_EVENTS_POOL_LOCK = threading.RLock()
_POOL_WARNINGS_LOGGED = {'key': None}
MOD_SCAN_CACHE_TTL = 10.0


def invalidate_events_pool_cache():
    global _MOD_VEHICLES_CACHE, _EVENTS_CONFIG_CACHE
    _MOD_VEHICLES_CACHE = {'signature': None, 'ts': 0.0, 'data': None, 'vanilla_configs': {}}
    _EVENTS_CONFIG_CACHE = {'signature': None, 'ts': 0.0, 'config': None, 'vehicles': None}
    _ACTIVE_POOL_CACHE.clear()
    _ACTIVE_POOL_CACHE.update({'signature': None, 'ts': 0.0,
                               'lines': None, 'stats': None})


def _mod_files_signature():
    """Cheap fingerprint of the client mod archives (no archive is opened).

    Used by caches that depend on the zips alone, so a pool_config.json save
    does not force a rescan of every archive.
    """
    entries = []
    for directory in (_dep.MODS_DIR, _dep.DISABLED_MODS_DIR):
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            entries.append((directory, '<unreadable>'))
            continue
        for name in names:
            if not name.lower().endswith('.zip'):
                continue
            try:
                st = os.stat(os.path.join(directory, name))
                entries.append((directory, name, st.st_mtime_ns, st.st_size))
            except OSError:
                entries.append((directory, name, None, None))
    return tuple(entries)


def _pool_config_signature():
    entries = []
    for path in (_dep.EVENTS_POOL_CFG_PATH, _dep.EVENTS_SETTINGS_PATH):
        try:
            st = os.stat(path)
            entries.append((st.st_mtime_ns, st.st_size))
        except OSError:
            entries.append(None)
    return tuple(entries)


def _mod_scan_signature():
    """Fingerprint of everything that can change the vehicle pool config.

    Combines the zip listing with pool_config.json so callers that cache the
    resolved config invalidate immediately.  Any filesystem error degrades to a
    changing signature instead of raising.
    """
    return (_mod_files_signature(), _pool_config_signature())


def scan_modded_vehicles():
    global _MOD_VEHICLES_CACHE
    signature = _mod_files_signature()
    now = time.monotonic()
    cached = _MOD_VEHICLES_CACHE
    if cached['data'] is not None and cached['signature'] == signature and (now - cached['ts']) < MOD_SCAN_CACHE_TTL:
        return cached['data']
    with _MOD_CACHE_LOCK:
        now = time.monotonic()
        cached = _MOD_VEHICLES_CACHE
        if cached['data'] is not None and cached['signature'] == signature and (now - cached['ts']) < MOD_SCAN_CACHE_TTL:
            return cached['data']
        data, vanilla_configs = _scan_modded_vehicles_uncached()
        # Keep the signature sampled before the scan.  If a mod changed while
        # we were reading zips, the next call sees a mismatch and rescans.
        _MOD_VEHICLES_CACHE = {
            'signature': signature,
            'ts': now,
            'data': data,
            'vanilla_configs': vanilla_configs,
        }
        return data


def _vehicle_classes_safe_model(value):
    """Strip control chars and the '|' delimiter from a model key."""
    text = re.sub(r'[\x00-\x1f\x7f|]+', '', str(value or ''))
    return text.strip()


def write_vehicle_classes():
    """Publish ``model|class`` lines for the server plugin (atomic).

    The stock catalog goes first in its curated order; mod vehicles follow
    sorted by model.  Duplicate models keep the first entry, and a stock model
    always wins over a same-named mod model.
    """
    try:
        stock = []
        seen = set()
        for car in _dep.ROULETTE_VANILLA_CARS:
            model = _vehicle_classes_safe_model(car.get('model'))
            if not model:
                continue
            key = model.lower()
            if key in seen:
                continue
            cls = car.get('vehicle_class')
            if not isinstance(cls, str) or cls not in EVENTS_CLASS_KEYS:
                cls = 'other'
            seen.add(key)
            stock.append((model, cls))
        try:
            mod_vehicles = _dep.scan_modded_vehicles() or []
        except Exception:
            _dep.app.logger.warning('vehicle classes: mod vehicle scan failed', exc_info=True)
            mod_vehicles = []
        mods = {}
        for mv in mod_vehicles:
            if not isinstance(mv, dict):
                continue
            model = _vehicle_classes_safe_model(mv.get('model'))
            if not model:
                continue
            key = model.lower()
            if key in seen or key in mods:
                continue
            cls = mv.get('vehicle_class')
            if not isinstance(cls, str) or cls not in EVENTS_CLASS_KEYS:
                cls = 'other'
            mods[key] = (model, cls)
        entries = stock + sorted(mods.values(),
                                key=lambda item: (item[0].lower(), item[0]))
        lines = [f'{model}|{cls}' for model, cls in entries]
        text = '\n'.join(lines) + ('\n' if lines else '')
        path = _dep._events_runtime_path('vehicle_classes.txt', 'vehicle_classes.txt')
        try:
            with open(path, 'r', encoding='utf-8') as handle:
                if handle.read() == text:
                    return True
        except OSError:
            pass
        _dep._atomic_write_text(path, text)
        return True
    except Exception:
        try:
            _dep.app.logger.warning('vehicle classes write failed', exc_info=True)
        except Exception:
            pass
        return False


def _clean_mission_class_list(values):
    """Return valid unique vehicle class keys from an iterable."""
    seen = []
    if not isinstance(values, (list, tuple, set)):
        return seen
    for raw in values:
        key = str(raw).strip()
        if key in EVENTS_CLASS_LABELS and key not in seen:
            seen.append(key)
    return seen


def _clean_mission_timeout(value, default, limits):
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if number != number or number in (float('inf'), float('-inf')):
        return default
    number = int(number)
    return max(limits[0], min(limits[1], number))


def _parse_mission_timeout(value, limits):
    """Strict POST parser: invalid/empty values are rejected, valid ones clamp."""
    if isinstance(value, bool) or value is None:
        raise ValueError('Timeout must be a number')
    if isinstance(value, str) and not value.strip():
        raise ValueError('Timeout must be a number')
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('Timeout must be a number')
    if number != number or number in (float('inf'), float('-inf')):
        raise ValueError('Timeout must be a finite number')
    if number != int(number):
        raise ValueError('Timeout must be a whole number')
    number = int(number)
    return max(limits[0], min(limits[1], number))


def _clean_mission_scale(value, default, limits):
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if number != number or number in (float('inf'), float('-inf')):
        return default
    return round(max(limits[0], min(limits[1], number)), 2)


def _parse_mission_scale(value, limits):
    """Strict POST parser for fractional settings; invalid values raise, valid clamp."""
    if isinstance(value, bool) or value is None:
        raise ValueError('Scale must be a number')
    if isinstance(value, str) and not value.strip():
        raise ValueError('Scale must be a number')
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('Scale must be a number')
    if number != number or number in (float('inf'), float('-inf')):
        raise ValueError('Scale must be a finite number')
    return round(max(limits[0], min(limits[1], number)), 2)


def _clean_mission_flag(value, default):
    """Read a 0/1 flag from file/legacy values; anything else falls back."""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int) and value in (0, 1):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text in ('0', '1'):
            return int(text)
    return default


def _parse_mission_flag(value):
    """Strict POST parser for bool-int settings: only bool or int 0/1."""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int) and not isinstance(value, bool) and value in (0, 1):
        return value
    raise ValueError('Flag must be boolean or 0/1')


def default_mission_config():
    cfg = {
        'taxi_classes': list(MISSION_TAXI_CLASSES_DEFAULT),
        'delivery_classes': list(MISSION_DELIVERY_CLASSES_DEFAULT),
        'offer_timeout': MISSION_OFFER_TIMEOUT_DEFAULT,
        'active_timeout': MISSION_ACTIVE_TIMEOUT_DEFAULT,
        'tariff_scale': MISSION_TARIFF_SCALE_DEFAULT,
        'taxi_damage_limit': MISSION_TAXI_DAMAGE_LIMIT_DEFAULT,
        'harsh_cooldown': MISSION_HARSH_COOLDOWN_DEFAULT,
        'loading_timeout': MISSION_LOADING_TIMEOUT_DEFAULT,
        'trip_extra_time': MISSION_TRIP_EXTRA_TIME_DEFAULT,
        'rating_window': MISSION_RATING_WINDOW_DEFAULT,
    }
    for key, default, _limits in MISSION_INT_SETTINGS:
        cfg[key] = default
    for key, default in MISSION_FLAG_SETTINGS:
        cfg[key] = default
    cfg['class_overrides'] = {}
    return cfg


def _mission_config_path():
    return os.path.join(_dep.EVENTS_DIR, MISSION_CONFIG_FILE)


# --------------------------------------------------------------- bus routes
# Runtime library shared with KunetskaEvents:
#   m|<map_key>|<next_line_no>
#   r|<id>|<map_key>|<line_no>|<kind>|<signature>|<approx>|<created_at>|<uses>|
#     <dirA>|<distA>|<etaA>|<stopsA>|<dirB>|<distB>|<etaB>|<stopsB>
# Stops are ``x,y,z,flags,leg_m,label`` records joined with ``;``.
# ``m|`` (next line numbers) and ``s|`` (high-water id) lines are metadata
# owned by the server and ignored by the route parser.


def _bus_routes_path():
    return os.path.join(_dep.EVENTS_DIR, 'runtime', BUS_ROUTES_FILE)


def _bus_routes_int(raw, low, high):
    if isinstance(raw, bool):
        return None
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value != int(value):
        return None
    value = int(value)
    if value < low or value > high:
        return None
    return value


def _bus_routes_number(raw, low, high):
    if isinstance(raw, bool):
        return None
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value < low or value > high:
        return None
    return value


def _bus_parse_stops(raw):
    if not isinstance(raw, str) or not raw.strip():
        return None
    stops = []
    for record in raw.split(';'):
        record = record.strip()
        if not record:
            continue
        parts = record.split(',')
        if len(parts) < 6:
            return None
        for index in (0, 1, 2):
            if _bus_routes_number(parts[index], -1000000, 1000000) is None:
                return None
        if _bus_routes_number(parts[4], 0, 100000) is None:
            return None
        flags = parts[3].strip().lower()
        if not re.fullmatch(r'[smf]+', flags or ''):
            return None
        label = ','.join(parts[5:]).strip()
        if len(label) > 120:
            label = label[:120]
        stops.append({'label': label, 'flags': flags})
    return stops or None


def _bus_route_from_line(line):
    if not isinstance(line, str):
        return None
    line = line.rstrip('\r\n')
    if not line.startswith('r|'):
        return None
    parts = line.split('|')
    if len(parts) != 17:
        return None
    rid = _bus_routes_int(parts[1], 1, 1000000000)
    map_key = parts[2].strip()
    line_no = _bus_routes_int(parts[3], 1, 999)
    kind = parts[4].strip()
    signature = parts[5].strip()
    approx = _bus_routes_int(parts[6], 0, 1)
    created_at = _bus_routes_int(parts[7], 0, 1000000000000)
    uses = _bus_routes_int(parts[8], 0, 1000000000)
    direction_a = parts[9].strip()
    distance_a = _bus_routes_number(parts[10], 0, 1000000)
    eta_a = _bus_routes_number(parts[11], 0, 1000000)
    direction_b = parts[13].strip()
    distance_b = _bus_routes_number(parts[14], 0, 1000000)
    eta_b = _bus_routes_number(parts[15], 0, 1000000)
    if (rid is None or not map_key or len(map_key) > 200 or line_no is None
            or kind not in ('linear', 'ring') or not signature or len(signature) > 512
            or approx is None or created_at is None or uses is None
            or distance_a is None or eta_a is None
            or distance_b is None or eta_b is None):
        return None
    stops_a = _bus_parse_stops(parts[12])
    stops_b = _bus_parse_stops(parts[16])
    if stops_a is None or stops_b is None:
        return None
    labels_a = [stop['label'] for stop in stops_a]
    labels_b = [stop['label'] for stop in stops_b]
    route_no = str(line_no) + ('К' if kind == 'ring' else '')
    return {
        'id': rid,
        'map_key': map_key,
        'line_no': line_no,
        'route_no': route_no,
        'kind': kind,
        'approx': approx == 1,
        'created_at': created_at,
        'uses': uses,
        'direction_a': direction_a,
        'direction_b': direction_b,
        'distance_a': distance_a,
        'eta_a': eta_a,
        'distance_b': distance_b,
        'eta_b': eta_b,
        'stops_a_count': len(stops_a),
        'stops_b_count': len(stops_b),
        'stops_a': stops_a,
        'stops_b': stops_b,
        'labels_a': labels_a,
        'labels_b': labels_b,
        'first_a': labels_a[0],
        'last_a': labels_a[-1],
        'via_a': labels_a[1:-1],
        'first_b': labels_b[0],
        'last_b': labels_b[-1],
        'via_b': labels_b[1:-1],
    }


def _parse_bus_routes_lines(lines):
    routes = []
    seen = set()
    for line in lines:
        route = _bus_route_from_line(line)
        if not route or route['id'] in seen:
            continue
        seen.add(route['id'])
        routes.append(route)
    routes.sort(key=lambda item: (item['map_key'], item['line_no'], item['id']))
    return routes


def _read_bus_route_lines():
    with open(_bus_routes_path(), 'r', encoding='utf-8', errors='replace') as handle:
        return handle.read().splitlines()


def load_bus_routes():
    """Read and sanitize the generated bus route library.

    Missing files mean an empty library; any other read error propagates so
    callers can report it instead of silently showing zero routes.
    """
    try:
        lines = _read_bus_route_lines()
    except FileNotFoundError:
        return []
    return _parse_bus_routes_lines(lines)


def bus_route_line_count():
    """Count raw ``r|`` lines; missing file means zero, other read errors propagate."""
    try:
        lines = _read_bus_route_lines()
    except FileNotFoundError:
        return 0
    return sum(1 for line in lines if line.startswith('r|'))


def _bus_routes_ack_path():
    return os.path.join(_dep.EVENTS_DIR, 'runtime', BUS_ROUTES_ACK_FILE)


def load_bus_route_ack(req):
    """Return the newest ack ``{'status', 'removed'}`` for ``req`` or None.

    Missing ack files mean no confirmation yet. Other read errors propagate so
    callers can keep polling until the configured timeout.
    """
    if not isinstance(req, str) or not req:
        return None
    try:
        with open(_bus_routes_ack_path(), 'r', encoding='utf-8', errors='replace') as handle:
            lines = handle.read().splitlines()
    except FileNotFoundError:
        return None
    found = None
    for line in lines:
        parts = line.strip().split('|')
        if len(parts) < 3 or parts[0] != req:
            continue
        status = parts[1].strip()
        if status not in ('ok', 'missing', 'error'):
            continue
        removed = _bus_routes_int(parts[2], 0, 1000000000)
        if removed is None:
            if status == 'ok':
                continue
            removed = 0
        found = {'status': status, 'removed': removed}
    return found


def _player_reset_ack_path():
    return os.path.join(_dep.EVENTS_DIR, 'runtime', PLAYER_RESET_ACK_FILE)


def load_player_reset_ack(req):
    """Return the newest player reset ack ``{'status', 'removed'}`` or None."""
    if not isinstance(req, str) or not req:
        return None
    try:
        with open(_player_reset_ack_path(), 'r', encoding='utf-8', errors='replace') as handle:
            lines = handle.read().splitlines()
    except FileNotFoundError:
        return None
    found = None
    for line in lines:
        parts = line.strip().split('|')
        if len(parts) < 3 or parts[0] != req:
            continue
        status = parts[1].strip()
        if status not in ('ok', 'partial', 'error'):
            continue
        removed = _bus_routes_int(parts[2], 0, 1000000000)
        if removed is None:
            continue
        found = {'status': status, 'removed': removed}
    return found


def load_mission_config():
    """Read mission_config.txt with safe defaults for missing/broken values."""
    cfg = default_mission_config()
    try:
        with open(_mission_config_path(), 'r', encoding='utf-8') as handle:
            lines = handle.read().splitlines()
    except OSError:
        return cfg
    overrides = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith('#') or '=' not in stripped:
            continue
        key, _, value = stripped.partition('=')
        key = key.strip()
        value = value.strip()
        if key in ('taxi_classes', 'delivery_classes'):
            clean = _clean_mission_class_list(value.split(','))
            if clean:
                cfg[key] = clean
        elif key == 'offer_timeout':
            cfg[key] = _clean_mission_timeout(
                value, MISSION_OFFER_TIMEOUT_DEFAULT, MISSION_OFFER_TIMEOUT_RANGE)
        elif key == 'active_timeout':
            cfg[key] = _clean_mission_timeout(
                value, MISSION_ACTIVE_TIMEOUT_DEFAULT, MISSION_ACTIVE_TIMEOUT_RANGE)
        elif key == 'tariff_scale':
            cfg[key] = _clean_mission_scale(
                value, MISSION_TARIFF_SCALE_DEFAULT, MISSION_TARIFF_SCALE_RANGE)
        elif key == 'taxi_damage_limit':
            cfg[key] = _clean_mission_timeout(
                value, MISSION_TAXI_DAMAGE_LIMIT_DEFAULT, MISSION_TAXI_DAMAGE_LIMIT_RANGE)
        elif key == 'harsh_cooldown':
            cfg[key] = _clean_mission_timeout(
                value, MISSION_HARSH_COOLDOWN_DEFAULT, MISSION_HARSH_COOLDOWN_RANGE)
        elif key == 'loading_timeout':
            cfg[key] = _clean_mission_timeout(
                value, MISSION_LOADING_TIMEOUT_DEFAULT, MISSION_LOADING_TIMEOUT_RANGE)
        elif key == 'trip_extra_time':
            cfg[key] = _clean_mission_timeout(
                value, MISSION_TRIP_EXTRA_TIME_DEFAULT, MISSION_TRIP_EXTRA_TIME_RANGE)
        elif key == 'rating_window':
            cfg[key] = _clean_mission_timeout(
                value, MISSION_RATING_WINDOW_DEFAULT, MISSION_RATING_WINDOW_RANGE)
        elif key in MISSION_INT_SETTINGS_MAP:
            default, limits = MISSION_INT_SETTINGS_MAP[key]
            cfg[key] = _clean_mission_timeout(value, default, limits)
        elif key in MISSION_FLAG_SETTINGS_MAP:
            cfg[key] = _clean_mission_flag(value, MISSION_FLAG_SETTINGS_MAP[key])
        elif key == 'class_override':
            parts = value.split('|', 1)
            if len(parts) == 2:
                model = _vehicle_classes_safe_model(parts[0]).lower()
                cls = parts[1].strip()
                if model and cls in EVENTS_CLASS_LABELS and len(overrides) < 500:
                    overrides[model] = cls
    cfg['class_overrides'] = overrides
    return cfg


def normalize_mission_config(data, base=None):
    """Validate mission settings against a base config without writing a file."""
    if not isinstance(data, dict):
        raise ValueError('Invalid mission settings')
    cfg = copy.deepcopy(base) if isinstance(base, dict) else load_mission_config()
    if 'taxi_classes' in data:
        raw = data.get('taxi_classes')
        if not isinstance(raw, (list, tuple)):
            raise ValueError('taxi_classes must be a list')
        clean = _clean_mission_class_list(raw)
        if not clean:
            raise ValueError('Select at least one class for taxi')
        cfg['taxi_classes'] = clean
    if 'delivery_classes' in data:
        raw = data.get('delivery_classes')
        if not isinstance(raw, (list, tuple)):
            raise ValueError('delivery_classes must be a list')
        clean = _clean_mission_class_list(raw)
        if not clean:
            raise ValueError('Select at least one class for delivery')
        cfg['delivery_classes'] = clean
    if 'offer_timeout' in data:
        cfg['offer_timeout'] = _parse_mission_timeout(
            data.get('offer_timeout'), MISSION_OFFER_TIMEOUT_RANGE)
    if 'active_timeout' in data:
        cfg['active_timeout'] = _parse_mission_timeout(
            data.get('active_timeout'), MISSION_ACTIVE_TIMEOUT_RANGE)
    if 'tariff_scale' in data:
        cfg['tariff_scale'] = _parse_mission_scale(
            data.get('tariff_scale'), MISSION_TARIFF_SCALE_RANGE)
    for field, limits in (
        ('taxi_damage_limit', MISSION_TAXI_DAMAGE_LIMIT_RANGE),
        ('harsh_cooldown', MISSION_HARSH_COOLDOWN_RANGE),
        ('loading_timeout', MISSION_LOADING_TIMEOUT_RANGE),
        ('trip_extra_time', MISSION_TRIP_EXTRA_TIME_RANGE),
        ('rating_window', MISSION_RATING_WINDOW_RANGE),
    ):
        if field in data:
            cfg[field] = _parse_mission_timeout(data.get(field), limits)
    for field, default, limits in MISSION_INT_SETTINGS:
        if field in data:
            cfg[field] = _parse_mission_timeout(data.get(field), limits)
    for field, _default in MISSION_FLAG_SETTINGS:
        if field in data:
            cfg[field] = _parse_mission_flag(data.get(field))
    if 'class_overrides' in data:
        raw = data.get('class_overrides')
        if not isinstance(raw, dict):
            raise ValueError('class_overrides must be an object')
        overrides = {}
        for model, cls in raw.items():
            key = _vehicle_classes_safe_model(model).lower()
            value = str(cls or '').strip()
            if not key or not value:
                continue
            if value not in EVENTS_CLASS_LABELS or len(overrides) >= 500:
                continue
            overrides[key] = value
        cfg['class_overrides'] = overrides
    return cfg


_MISSION_BUS_KEY_RE = re.compile(r'^bus_[A-Za-z0-9_]+$')
_MISSION_BUS_INT_RANGES = {
    'bus_stops_min': (2, 6),
    'bus_stops_max': (2, 6),
    'bus_capacity_max': (5, 80),
    'bus_stop_radius': (8, 25),
    'bus_damage_limit': (40, 95),
    'bus_shift_max_trips': (1, 50),
    'bus_route_max_km': (1, 100),
    'bus_base': (0, 10000),
    'bus_per_km': (0, 1000),
    'bus_per_stop': (0, 1000),
    'bus_per_pax': (0, 1000),
    'bus_occupancy_bonus': (0, 100),
}


def _mission_bus_line_value(key, value):
    """Canonical value for a bus_* line, matching KE.mission.loadConfig.

    Known int keys are clamped to their server range and floored like
    boundedNumber(..., true); invalid values return None.
    """
    if key in _MISSION_BUS_INT_RANGES:
        raw = value.strip()
        if not raw or '_' in raw:
            return None
        try:
            number = float(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(number):
            return None
        low, high = _MISSION_BUS_INT_RANGES[key]
        if number < low:
            number = low
        elif number > high:
            number = high
        return str(int(math.floor(number)))
    if key == 'bus_classes':
        for token in value.split(','):
            if token.strip().lower() in EVENTS_CLASS_LABELS:
                return value.strip()
        return None
    stripped = value.strip()
    return stripped or None


def _mission_bus_lines():
    """Existing valid bus_* lines from mission_config.txt."""
    bus = {}
    try:
        with open(_mission_config_path(), 'r', encoding='utf-8') as handle:
            lines = handle.read().splitlines()
    except OSError:
        lines = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith('#') or '=' not in stripped:
            continue
        key, _, value = stripped.partition('=')
        key = key.strip()
        if not _MISSION_BUS_KEY_RE.match(key):
            continue
        normalized = _mission_bus_line_value(key, value)
        if normalized is None:
            continue
        bus[key] = key + '=' + normalized
    return list(bus.values())


def save_mission_config(data):
    """Validate and persist mission settings; returns the saved config."""
    cfg = normalize_mission_config(data, load_mission_config())
    bus_lines = _mission_bus_lines()
    lines = [
        'taxi_classes=' + ','.join(cfg['taxi_classes']),
        'delivery_classes=' + ','.join(cfg['delivery_classes']),
        'offer_timeout=' + str(cfg['offer_timeout']),
        'active_timeout=' + str(cfg['active_timeout']),
        'tariff_scale=' + str(cfg['tariff_scale']),
        'taxi_damage_limit=' + str(cfg['taxi_damage_limit']),
        'harsh_cooldown=' + str(cfg['harsh_cooldown']),
        'loading_timeout=' + str(cfg['loading_timeout']),
        'trip_extra_time=' + str(cfg['trip_extra_time']),
        'rating_window=' + str(cfg['rating_window']),
    ]
    for field in (
        'pickup_grace', 'pickup_late_fee', 'waiting_free_seconds',
        'waiting_pay_per_sec', 'rating_bonus_max', 'cargo_weight_bonus_max',
        'events_enabled', 'no_show_chance', 'address_change_chance',
        'multi_stop_enabled', 'multi_stop_chance', 'chaining_enabled',
    ):
        if field in MISSION_FLAG_SETTINGS_MAP:
            lines.append(field + '=' + ('1' if cfg[field] else '0'))
        else:
            lines.append(field + '=' + str(cfg[field]))
    for model, cls in sorted(cfg['class_overrides'].items()):
        lines.append(f'class_override={model}|{cls}')
    lines.extend(bus_lines)
    _dep._atomic_write_text(_mission_config_path(), '\n'.join(lines) + '\n')
    return cfg


def _mission_power_value(value):
    """Finite numeric power figure from a mod scan item, or None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return int(number) if number.is_integer() else number


def mission_config_payload(cfg=None):
    """Configuration plus class options and mod vehicles for the panel UI."""
    cfg = cfg or load_mission_config()
    mod_scan_error = False
    try:
        scanned = scan_modded_vehicles() or []
    except Exception:
        scanned = []
        mod_scan_error = True
        try:
            _dep.app.logger.warning('mission config: mod vehicle scan failed', exc_info=True)
        except Exception:
            pass
    mods = []
    for mv in scanned:
        if not isinstance(mv, dict):
            continue
        model = _vehicle_classes_safe_model(mv.get('model'))
        if not model:
            continue
        zip_name = str(mv.get('zip') or '')
        detected = mv.get('vehicle_class')
        if detected not in EVENTS_CLASS_LABELS:
            detected = 'other'
        override = cfg['class_overrides'].get(model.lower(), '')
        effective = override or detected
        try:
            config_count = int(mv.get('config_count'))
        except (TypeError, ValueError, OverflowError):
            configs = mv.get('configs')
            config_count = len(configs) if isinstance(configs, (list, tuple)) else 0
        if config_count < 0:
            config_count = 0
        mod_id = str(mv.get('id') or '')
        if not mod_id:
            mod_id = f'{zip_name}::{model}' if zip_name else model
        raw_class_label = str(mv.get('class_label') or '')
        mods.append({
            'id': mod_id,
            'model': model,
            'name': str(mv.get('name') or model),
            'zip': zip_name,
            'detected_class': detected,
            'detected_label': _vehicle_class_label(detected),
            'override': override,
            'effective_class': effective,
            'effective_label': _vehicle_class_label(effective),
            'config_count': config_count,
            'class_label': raw_class_label or _vehicle_class_label(detected),
            'is_heavy': bool(mv.get('is_heavy')),
            'power_hp': _mission_power_value(mv.get('power_hp')),
            'power_min_hp': _mission_power_value(mv.get('power_min_hp')),
            'power_max_hp': _mission_power_value(mv.get('power_max_hp')),
            'power_source': str(mv.get('power_source') or ''),
        })
    mods.sort(key=lambda item: (item['name'].lower(), item['model'].lower()))
    limits = {
        'offer_timeout': {'min': MISSION_OFFER_TIMEOUT_RANGE[0],
                          'max': MISSION_OFFER_TIMEOUT_RANGE[1]},
        'active_timeout': {'min': MISSION_ACTIVE_TIMEOUT_RANGE[0],
                           'max': MISSION_ACTIVE_TIMEOUT_RANGE[1]},
        'tariff_scale': {'min': MISSION_TARIFF_SCALE_RANGE[0],
                         'max': MISSION_TARIFF_SCALE_RANGE[1],
                         'step': MISSION_TARIFF_SCALE_STEP},
        'taxi_damage_limit': {'min': MISSION_TAXI_DAMAGE_LIMIT_RANGE[0],
                              'max': MISSION_TAXI_DAMAGE_LIMIT_RANGE[1]},
        'harsh_cooldown': {'min': MISSION_HARSH_COOLDOWN_RANGE[0],
                           'max': MISSION_HARSH_COOLDOWN_RANGE[1]},
        'loading_timeout': {'min': MISSION_LOADING_TIMEOUT_RANGE[0],
                            'max': MISSION_LOADING_TIMEOUT_RANGE[1]},
        'trip_extra_time': {'min': MISSION_TRIP_EXTRA_TIME_RANGE[0],
                            'max': MISSION_TRIP_EXTRA_TIME_RANGE[1]},
        'rating_window': {'min': MISSION_RATING_WINDOW_RANGE[0],
                          'max': MISSION_RATING_WINDOW_RANGE[1]},
    }
    for field, _default, limits_range in MISSION_INT_SETTINGS:
        limits[field] = {'min': limits_range[0], 'max': limits_range[1]}
    for field, _default in MISSION_FLAG_SETTINGS:
        limits[field] = {'min': 0, 'max': 1}
    return {
        'config': cfg,
        'classes': [{'id': key, 'label': label}
                    for key, label in EVENTS_VEHICLE_CLASSES],
        'mod_vehicles': mods,
        'mod_scan_error': mod_scan_error,
        'limits': limits,
    }


def _vanilla_config_overlay():
    """model_lower -> merged config pack data from stock-named mod folders.

    Lives in the same cache as the vehicle scan, so adding/removing a zip
    invalidates it together with the mod list.
    """
    try:
        _dep.scan_modded_vehicles()
    except Exception:
        return {}
    overlay = _MOD_VEHICLES_CACHE.get('vanilla_configs')
    return overlay if isinstance(overlay, dict) else {}


def _merge_vanilla_config_overlay(overlay, model, v_data, zip_name):
    """Accumulate vehicles/<stock_model>/ into the per-model config overlay.

    Stock vehicles live in the game install, not on the BeamMP server.  A pack
    that only ships vehicles/<stock_model>/*.pc therefore extends the stock car
    instead of becoming a separate mod.  Several zips can contribute to one
    model; a per-config value from info_<config>.json wins over a figure parsed
    from the config name, and duplicates keep the strongest source.
    """
    entry = overlay.get(model.lower())
    if entry is None:
        entry = {'model': model, 'configs': {}, 'zips': [], 'previews': {}}
        overlay[model.lower()] = entry
    if zip_name not in entry['zips']:
        entry['zips'].append(zip_name)
    configs = entry['configs']
    previews = entry.setdefault('previews', {})
    _merge_preview_map(previews, v_data.get('previews'))
    info_power = v_data.get('config_power_info') or {}
    derived_power = v_data.get('config_power_derived') or {}
    info_transmission = v_data.get('config_transmission') or {}
    info_stats = v_data.get('config_stats') or {}
    power_rank = {'info_config': 3, _JB_POWER_SOURCE: 2, 'config_name': 1}
    for cfg_name in sorted(v_data.get('pcs') or ()):
        if not cfg_name:
            continue
        hp = info_power.get(cfg_name)
        source = 'info_config' if hp else None
        if hp is None:
            hp = derived_power.get(cfg_name)
            source = _JB_POWER_SOURCE if hp else None
        if hp is None:
            hp = _config_power_hp(cfg_name)
            source = 'config_name' if hp else None
        current = configs.get(cfg_name)
        if current is None:
            current = {'power_hp': None, 'power_source': None,
                       'transmission': None, 'stats': {}}
            configs[cfg_name] = current
        new_rank = power_rank.get(source, 0)
        old_rank = power_rank.get(current.get('power_source'), 0)
        if hp and new_rank > old_rank:
            current['power_hp'] = hp
            current['power_source'] = source
        transmission = info_transmission.get(cfg_name)
        if transmission and not current.get('transmission'):
            current['transmission'] = transmission
        stats = current.setdefault('stats', {})
        _merge_stats_into(stats, info_stats.get(cfg_name))


def _zip_config_pack_marker(z, names):
    """Return the parsed ke_config_pack.json marker, or None for a plain zip.

    The marker sits in the archive root.  Config-pack zips (for example
    KunetskaWinterStock.zip / KunetskaWinterMods.zip) ship only configs and
    info files; they extend an existing vehicle instead of becoming a new mod.
    """
    for name in names:
        parts = [part for part in name.replace('\\', '/').split('/') if part]
        if len(parts) != 1 or parts[0].lower() != 'ke_config_pack.json':
            continue
        try:
            raw = z.read(name).decode('utf-8', errors='ignore')
        except Exception:
            return {'kind': 'ke_config_pack'}
        marker = _json_loads_tolerant(raw)
        if isinstance(marker, dict):
            kind = str(marker.get('kind') or '').strip().lower()
            if kind and kind != 'ke_config_pack':
                return None
            return marker
        # Presence of the root marker is enough even if it is slightly broken.
        return {'kind': 'ke_config_pack'}
    return None


def _merge_mod_config_pack_pending(pending, model, v_data, zip_name):
    """Accumulate config-pack data for a non-stock model until all zips are read."""
    key = model.lower()
    entry = pending.get(key)
    if entry is None:
        entry = {
            'model': model,
            'zips': [],
            'pcs': set(),
            'config_power_info': {},
            'config_transmission': {},
            'config_stats': {},
            'previews': {},
        }
        pending[key] = entry
    if zip_name not in entry['zips']:
        entry['zips'].append(zip_name)
    entry['pcs'].update(v_data.get('pcs') or ())
    for cfg_name, hp in (v_data.get('config_power_info') or {}).items():
        if hp and cfg_name not in entry['config_power_info']:
            entry['config_power_info'][cfg_name] = hp
    for cfg_name, transmission in (v_data.get('config_transmission') or {}).items():
        if transmission and cfg_name not in entry['config_transmission']:
            entry['config_transmission'][cfg_name] = transmission
    for cfg_name, stats in (v_data.get('config_stats') or {}).items():
        if not isinstance(stats, dict) or not stats:
            continue
        target = entry['config_stats'].setdefault(cfg_name, {})
        _merge_stats_into(target, stats)
    _merge_preview_map(entry['previews'], v_data.get('previews'))


def _merge_mod_config_pack(mod_entry, pack):
    """Merge a config pack into an existing active mod entry (same model)."""
    configs = list(mod_entry.get('configs') or [])
    seen = set(configs)
    pack_pcs = sorted(pack.get('pcs') or ())
    for cfg_name in pack_pcs:
        if cfg_name and cfg_name not in seen:
            configs.append(cfg_name)
            seen.add(cfg_name)
    configs.sort()
    info_power = pack.get('config_power_info') or {}
    info_transmission = pack.get('config_transmission') or {}
    config_power = dict(mod_entry.get('config_power') or {})
    for cfg_name in pack_pcs:
        if not cfg_name:
            continue
        if cfg_name in info_power and info_power[cfg_name]:
            config_power[cfg_name] = info_power[cfg_name]
            continue
        hp = _config_power_hp(cfg_name)
        if hp and cfg_name not in config_power:
            config_power[cfg_name] = hp
    for cfg_name, hp in info_power.items():
        if hp:
            config_power[cfg_name] = hp
    config_transmission = dict(mod_entry.get('config_transmission') or {})
    for cfg_name, transmission in info_transmission.items():
        if transmission:
            config_transmission[cfg_name] = transmission
    config_stats = {}
    for cfg_name, stats in (mod_entry.get('config_stats') or {}).items():
        if isinstance(stats, dict):
            config_stats[cfg_name] = dict(stats)
    for cfg_name, stats in (pack.get('config_stats') or {}).items():
        if not isinstance(stats, dict) or not stats:
            continue
        target = config_stats.setdefault(cfg_name, {})
        _merge_stats_into(target, stats)
    preview_files = {}
    _merge_preview_map(preview_files, mod_entry.get('_preview_files'))
    _merge_preview_map(preview_files, pack.get('previews'))
    preview_model = mod_entry.get('model') or pack.get('model')
    config_preview = {}
    for cfg_name in configs:
        path = _resolve_preview(preview_files, preview_model, cfg_name)
        if path:
            config_preview[cfg_name] = path

    old_power_hp = mod_entry.get('power_hp')
    old_power_source = mod_entry.get('power_source')
    values = [hp for hp in config_power.values() if hp]
    if info_power:
        candidates = [hp for hp in info_power.values() if hp]
        if old_power_source in ('info', 'info_config') and old_power_hp:
            candidates.append(old_power_hp)
        if candidates:
            mod_entry['power_hp'] = max(candidates)
            mod_entry['power_source'] = 'info_config'
    elif old_power_source in ('info', 'info_config') and old_power_hp:
        if values:
            mod_entry['power_hp'] = max([old_power_hp] + values)
        mod_entry['power_source'] = old_power_source
    elif values:
        mod_entry['power_hp'] = max(values)
        mod_entry['power_source'] = old_power_source or 'config_name'

    mod_entry['configs'] = configs
    mod_entry['config_count'] = len(configs)
    mod_entry['config_power'] = config_power
    mod_entry['config_transmission'] = config_transmission
    mod_entry['config_stats'] = config_stats
    mod_entry['config_preview'] = config_preview
    mod_entry['_preview_files'] = preview_files
    mod_entry['power_min_hp'] = min(values) if values else None
    mod_entry['power_max_hp'] = max(values) if values else None


def _scan_modded_vehicles_uncached():
    """Return (mod_vehicles, vanilla_config_overlay) from the active zips.

    Folders named after a curated stock model never become a mod entry: their
    configs land in the overlay so the stock car can offer them.  Config-pack
    zips with ke_config_pack.json also extend an existing non-stock mod by
    model name instead of creating a zip::model duplicate; that merge runs
    after all zips are read so archive alphabetical order does not matter.
    """
    results = []
    overlay = {}
    pending_mod_packs = {}
    if not os.path.exists(_dep.MODS_DIR):
        return results, overlay
    for fname in sorted(os.listdir(_dep.MODS_DIR)):
        if not fname.endswith('.zip') or fname == 'KunetskaEvents.zip':
            continue
        fpath = os.path.join(_dep.MODS_DIR, fname)
        try:
            with zipfile.ZipFile(fpath, 'r') as z:
                names = z.namelist()
                is_config_pack = _zip_config_pack_marker(z, names) is not None
                vehicles = {}
                for n in names:
                    parts = n.split('/')
                    if len(parts) >= 3 and parts[0].lower() == 'vehicles' and parts[1]:
                        v = parts[1]
                        if v.lower() == 'common':
                            continue
                        if v not in vehicles:
                            vehicles[v] = {'pcs': [], 'info': None, 'brand': '', 'type': '',
                                           'has_info': False, 'has_root_jbeam': False,
                                           'power_hp': None, 'power_source': None,
                                           'config_power_info': {},
                                           'config_power_derived': {},
                                           'config_transmission': {},
                                           'config_stats': {}, 'previews': {}}
                        if n.lower().endswith('.pc') and len(parts) == 3 and not parts[2].startswith('.'):
                            vehicles[v]['pcs'].append(parts[2][:-3])
                        elif n.lower().endswith('.jbeam') and len(parts) == 3:
                            vehicles[v]['has_root_jbeam'] = True
                        elif parts[2].lower() == 'info.json' and len(parts) == 3:
                            vehicles[v]['has_info'] = True
                            try:
                                raw = z.read(n).decode('utf-8', errors='ignore')
                                info = _json_loads_tolerant(raw)
                                if not isinstance(info, dict):
                                    info = {}
                                vehicles[v]['info'] = info.get('Name') or v
                                vehicles[v]['brand'] = info.get('Brand') or ''
                                vehicles[v]['type'] = info.get('Type') or ''
                                hp, hp_source = _info_power_hp(info)
                                if hp:
                                    vehicles[v]['power_hp'] = hp
                                    vehicles[v]['power_source'] = hp_source
                            except Exception:
                                pass
                        elif (len(parts) == 3 and parts[2].lower().startswith('info_')
                              and parts[2].lower().endswith('.json')):
                            # BeamNG's own per-config stats: Power is metric hp (PS).
                            cfg_key = parts[2][5:-5]
                            try:
                                raw = z.read(n).decode('utf-8', errors='ignore')
                                info = _json_loads_tolerant(raw)
                                if isinstance(info, dict):
                                    stats = _config_stats_from_info(info)
                                    if stats:
                                        vehicles[v]['config_stats'][cfg_key] = stats
                                    hp = stats.get('hp') or _ps_to_hp(info.get('Power'))
                                    if hp:
                                        vehicles[v]['config_power_info'][cfg_key] = hp
                                    transmission = (
                                        stats.get('trans')
                                        or _normalize_transmission(info.get('Transmission')))
                                    if transmission:
                                        vehicles[v]['config_transmission'][cfg_key] = transmission
                            except Exception:
                                pass
                        elif len(parts) == 3 and parts[2]:
                            _merge_preview_file(
                                vehicles[v]['previews'], parts[2])
                try:
                    derived_map = _derive_mod_zip_stats(
                        z, fpath, names, vehicles)
                except Exception:
                    derived_map = {}
                for v_model, derived_stats in derived_map.items():
                    v_data = vehicles.get(v_model)
                    if not v_data:
                        continue
                    for cfg_name, stats in derived_stats.items():
                        if not isinstance(stats, dict) or not stats:
                            continue
                        target = v_data['config_stats'].setdefault(cfg_name, {})
                        _merge_stats_into(target, stats)
                        hp = stats.get('hp')
                        if hp and cfg_name not in v_data['config_power_info']:
                            v_data['config_power_derived'][cfg_name] = hp
                        transmission = _normalize_transmission(
                            stats.get('trans'))
                        if (transmission
                                and cfg_name not in v_data['config_transmission']):
                            v_data['config_transmission'][cfg_name] = transmission
                vanilla_keys = {m.lower() for m in ROULETTE_VANILLA_MODELS} | {'shipping_container'}
                for v_model, v_data in vehicles.items():
                    if v_model.lower() in ROULETTE_VANILLA_MODELS_LOWER:
                        # Stock-named folder: extend the stock car instead of
                        # creating a zip::model duplicate.
                        _merge_vanilla_config_overlay(overlay, v_model, v_data, fname)
                        continue
                    if is_config_pack:
                        # Config pack for a modded model: wait until every zip
                        # is read, then merge into the real mod entry (if any).
                        _merge_mod_config_pack_pending(
                            pending_mod_packs, v_model, v_data, fname)
                        continue
                    if not v_data['has_info'] and not (v_data['has_root_jbeam'] and len(v_data['pcs']) > 0 and v_model.lower() not in vanilla_keys):
                        continue
                    v_type = (v_data['type'] or '').lower()
                    disp = f"{v_data['brand']} {v_data['info']}".strip() if v_data['brand'] else (v_data['info'] or ('GAZelle Next NN' if v_model == '1GazNexKV' else v_model))
                    configs = sorted(v_data['pcs'])
                    config_power = {}
                    # Lowest confidence: a figure embedded in the config name.
                    for cfg_name in configs:
                        hp = _config_power_hp(cfg_name)
                        if hp:
                            config_power[cfg_name] = hp
                    # Estimate from the jbeam engine torque curve.
                    derived_power = v_data.get('config_power_derived') or {}
                    for cfg_name, hp in derived_power.items():
                        if hp:
                            config_power[cfg_name] = hp
                    # Highest confidence: BeamNG's own info_<config>.json.
                    info_power = v_data.get('config_power_info') or {}
                    for cfg_name, hp in info_power.items():
                        if hp:
                            config_power[cfg_name] = hp
                    power_hp = v_data['power_hp']
                    power_source = v_data['power_source']
                    if info_power or derived_power:
                        values = [hp for hp in config_power.values() if hp]
                        power_hp = max(values) if values else None
                        power_source = (
                            'info_config' if info_power and not derived_power
                            else _JB_POWER_SOURCE)
                    elif power_hp is None and config_power:
                        # Not necessarily the vehicle's maximum: it is the
                        # highest figure explicitly encoded in a config name.
                        power_hp = max(config_power.values())
                        power_source = 'config_name'
                    vehicle_class = classify_mod_vehicle(v_model, v_data['type'] or '', disp)
                    is_heavy = (vehicle_class in ('truck', 'bus')
                                or any(hw in v_type for hw in HEAVY_KEYWORDS)
                                or any(hw in v_model.lower() for hw in ('semi', 'bus', 'trailer', 'dump', 'roller')))
                    config_stats = {}
                    for cfg_name, stats in (v_data.get('config_stats') or {}).items():
                        if isinstance(stats, dict) and stats:
                            config_stats[cfg_name] = dict(stats)
                    preview_files = dict(v_data.get('previews') or {})
                    config_preview = {}
                    for cfg_name in configs:
                        path = _resolve_preview(preview_files, v_model, cfg_name)
                        if path:
                            config_preview[cfg_name] = path
                    results.append({
                        'id': f"{fname}::{v_model}",
                        'zip': fname,
                        'model': v_model,
                        'name': disp,
                        'type': v_data['type'] or 'Car',
                        'is_heavy': is_heavy,
                        'vehicle_class': vehicle_class,
                        'class_label': _vehicle_class_label(vehicle_class),
                        'configs': configs,
                        'config_count': len(configs),
                        'config_power': config_power,
                        'config_transmission': dict(v_data.get('config_transmission') or {}),
                        'config_stats': config_stats,
                        'config_preview': config_preview,
                        '_preview_files': preview_files,
                        'power_hp': power_hp,
                        'power_min_hp': min(config_power.values()) if config_power else None,
                        'power_max_hp': max(config_power.values()) if config_power else None,
                        'power_source': power_source,
                    })
        except Exception:
            continue
    for model_key in sorted(pending_mod_packs):
        pack = pending_mod_packs[model_key]
        targets = [
            mv for mv in results
            if str(mv.get('model') or '').lower() == model_key
        ]
        if not targets:
            # No active mod ships this model: ignore the pack configs rather
            # than inventing a standalone mod that only has winter configs.
            continue
        for target in targets:
            _merge_mod_config_pack(target, pack)
    return results, overlay

def _sanitize_vehicle_classes(value):
    """Return the persisted class mask, falling back to 'all' when absent."""
    if value is None:
        return list(EVENTS_CLASS_KEYS)
    if not isinstance(value, (list, tuple, set)):
        return list(EVENTS_CLASS_KEYS)
    seen = []
    for raw in value:
        key = str(raw).strip()
        if key in EVENTS_CLASS_LABELS and key not in seen:
            seen.append(key)
    return seen


def _sanitize_power_limit(value):
    try:
        power = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return 0
    return power if power in EVENTS_POWER_LIMITS else 0


def _sanitize_id_list(value, known):
    """Intersect a submitted id list with the known ids.

    Returns ``(list, dropped)`` or ``(None, [])`` when the value is not a list
    (the caller answers 400 rather than persisting a value that would break
    active_pool.txt generation).
    """
    if not isinstance(value, (list, tuple)):
        return None, []
    kept = []
    dropped = []
    for raw in value:
        key = raw.strip() if isinstance(raw, str) else ''
        if key and key in known:
            if key not in kept:
                kept.append(key)
        else:
            dropped.append(str(raw))
    return kept, dropped


def _sanitize_transmissions(value):
    """Return the persisted transmission mask, falling back to 'all'."""
    if value is None:
        return list(EVENTS_TRANSMISSION_KEYS)
    if not isinstance(value, (list, tuple, set)):
        return list(EVENTS_TRANSMISSION_KEYS)
    seen = []
    for raw in value:
        key = _normalize_transmission(raw)
        if key and key not in seen:
            seen.append(key)
    return seen


def _sanitize_sabotage_target(value):
    """Public modes are random / top_self; legacy values fold into top_self."""
    if value == 'random':
        return 'random'
    return 'top_self'


def _to_str_list(value, default):
    """Coerce a persisted list to a clean list of strings.

    Returns ``(list, was_valid)``; a non-list value falls back to ``default``
    and reports it so the caller can surface a warning.
    """
    if not isinstance(value, (list, tuple)):
        return list(default), False
    out = []
    for item in value:
        if not isinstance(item, str):
            continue
        key = item.strip()
        if key and key not in out:
            out.append(key)
    return out, True


def _build_events_pool_config(mod_vehicles):
    """Build the effective pool config, sanitising each key independently.

    A single malformed key (e.g. ``countdown_sec = "oops"``) used to raise and
    silently reset every key after it.  Each key now has its own safe parser; a
    bad value falls back to the default and is recorded in ``_warnings``.
    """
    default_vanilla = [c['model'] for c in _dep.ROULETTE_VANILLA_CARS
                       if c.get('default_enabled', True)]
    default_mods = [m['id'] for m in mod_vehicles if not m['is_heavy']]

    cfg = {
        'enabled_vanilla': default_vanilla,
        'enabled_mods': default_mods,
        'vanilla_catalog_version': EVENTS_VANILLA_CATALOG_VERSION,
        'vehicle_classes': list(EVENTS_CLASS_KEYS),
        'transmissions': list(EVENTS_TRANSMISSION_KEYS),
        'min_power_hp': 0,
        'max_power_hp': 0,
        'allow_repair': False,
        'random_start': True,
        'bomzh_filter': True,
        'collision_mode': 'off',
        'collision_both': True,
        'cut_mode': 'penalty',
        'cut_penalty_sec': EVENTS_CUT_PENALTY_DEFAULT,
        'cut_limit': EVENTS_CUT_LIMIT_DEFAULT,
        'drag_mode': 'penalty',
        'drag_penalty_sec': EVENTS_DRAG_PENALTY_DEFAULT,
        'drag_limit': EVENTS_DRAG_LIMIT_DEFAULT,
        'ring_laps': EVENTS_RING_LAPS_DEFAULT,
        'reset_limit': 2,
        'countdown_sec': 10,
        'finish_timeout_sec': 45,
        'powerups_enabled': True,
        'powerup_mode': 'arcade',
        'repair_mode': 'disq',
        'race_format': 'sprint',
        'dnf_broken': True,
        'free_mech_repair': True,
        'auto_dnf_delay': EVENTS_AUTO_DNF_DELAY_DEFAULT,
        'checkpoints_enabled': False,
        'ready_check_enabled': False,
        'balance_enabled': True,
        'sabotage_target': 'top_self',
        'finish_radius': 15,
        'winter_tires_mode': 'auto',
        'winter_maps': list(EVENTS_WINTER_MAP_PATHS_DEFAULT),
        'tracks_mode': EVENTS_TRACKS_MODE_DEFAULT,
        'tracks_max': EVENTS_TRACKS_MAX_DEFAULT,
        'tracks_dedupe': EVENTS_TRACKS_DEDUPE_DEFAULT,
        'car_pick_mode': EVENTS_CAR_PICK_MODE_DEFAULT,
        'language': EVENTS_LANGUAGE_DEFAULT
    }
    warnings = []
    if os.path.exists(_dep.EVENTS_POOL_CFG_PATH):
        saved = None
        try:
            with open(_dep.EVENTS_POOL_CFG_PATH, 'r', encoding='utf-8') as f:
                saved = json.load(f)
        except Exception:
            warnings.append('pool_config.json повреждён — применены настройки по умолчанию.')
        if not isinstance(saved, dict):
            if saved is not None:
                warnings.append('pool_config.json имеет неверный формат — применены настройки по умолчанию.')
            saved = {}

        def _warn(key, value):
            warnings.append(f'Настройка «{key}» имела неверное значение, применено значение по умолчанию.')

        if 'enabled_vanilla' in saved:
            cfg['enabled_vanilla'], ok = _to_str_list(saved['enabled_vanilla'], default_vanilla)
            if not ok:
                _warn('enabled_vanilla', saved['enabled_vanilla'])
        saved_vanilla_version = 1
        try:
            saved_vanilla_version = int(saved.get('vanilla_catalog_version') or 1)
        except (TypeError, ValueError, OverflowError):
            saved_vanilla_version = 1
        for version, added_models in sorted(EVENTS_VANILLA_ADDED_BY_VERSION.items()):
            if saved_vanilla_version < version:
                for model in added_models:
                    if model in default_vanilla and model not in cfg['enabled_vanilla']:
                        cfg['enabled_vanilla'].append(model)
        cfg['vanilla_catalog_version'] = EVENTS_VANILLA_CATALOG_VERSION
        if 'enabled_mods' in saved:
            cfg['enabled_mods'], ok = _to_str_list(saved['enabled_mods'], default_mods)
            if not ok:
                _warn('enabled_mods', saved['enabled_mods'])
        if 'vehicle_classes' in saved:
            cfg['vehicle_classes'] = _sanitize_vehicle_classes(saved['vehicle_classes'])
        if 'transmissions' in saved:
            cfg['transmissions'] = _sanitize_transmissions(saved['transmissions'])
        if 'min_power_hp' in saved:
            cfg['min_power_hp'] = _sanitize_power_limit(saved['min_power_hp'])
        if 'max_power_hp' in saved:
            cfg['max_power_hp'] = _sanitize_power_limit(saved['max_power_hp'])
        for key in ('random_start', 'bomzh_filter', 'collision_both', 'dnf_broken',
                    'checkpoints_enabled', 'ready_check_enabled', 'balance_enabled'):
            if key in saved:
                cfg[key] = _dep._as_bool(saved.get(key), cfg[key])
        if 'free_mech_repair' in saved:
            cfg['free_mech_repair'] = _sanitize_free_mech_repair(
                saved.get('free_mech_repair'))
        if 'auto_dnf_delay' in saved:
            cfg['auto_dnf_delay'] = _sanitize_auto_dnf_delay(
                saved.get('auto_dnf_delay'))
        if 'collision_mode' in saved:
            cfg['collision_mode'] = _dep._safe_choice(
                saved.get('collision_mode'), cfg['collision_mode'], EVENTS_COLLISION_MODES)
        if 'cut_mode' in saved:
            cfg['cut_mode'] = _sanitize_fairness_mode(saved.get('cut_mode'))
        if 'cut_penalty_sec' in saved:
            cfg['cut_penalty_sec'] = _sanitize_cut_penalty(saved.get('cut_penalty_sec'))
        if 'cut_limit' in saved:
            cfg['cut_limit'] = _sanitize_cut_limit(saved.get('cut_limit'))
        if 'drag_mode' in saved:
            cfg['drag_mode'] = _sanitize_fairness_mode(saved.get('drag_mode'))
        if 'drag_penalty_sec' in saved:
            cfg['drag_penalty_sec'] = _sanitize_drag_penalty(saved.get('drag_penalty_sec'))
        if 'drag_limit' in saved:
            cfg['drag_limit'] = _sanitize_drag_limit(saved.get('drag_limit'))
        if 'ring_laps' in saved:
            cfg['ring_laps'] = _sanitize_ring_laps(saved.get('ring_laps'))
        cfg['reset_limit'] = _sanitize_reset_limit(saved.get('reset_limit', cfg['reset_limit']))
        if 'countdown_sec' in saved:
            cfg['countdown_sec'] = _dep._safe_int(saved.get('countdown_sec'), cfg['countdown_sec'], 3, 30)
        if 'finish_timeout_sec' in saved:
            cfg['finish_timeout_sec'] = _dep._safe_int(
                saved.get('finish_timeout_sec'), cfg['finish_timeout_sec'], 30, 120)
        if 'finish_radius' in saved:
            cfg['finish_radius'] = _dep._safe_int(saved.get('finish_radius'), cfg['finish_radius'], 5, 150)
        if 'sabotage_target' in saved:
            cfg['sabotage_target'] = _sanitize_sabotage_target(saved.get('sabotage_target'))
        if 'winter_tires_mode' in saved:
            cfg['winter_tires_mode'] = _sanitize_winter_tires_mode(saved.get('winter_tires_mode'))
        if 'winter_maps' in saved:
            cfg['winter_maps'] = _sanitize_winter_maps(saved.get('winter_maps'))
        if 'tracks_mode' in saved:
            cfg['tracks_mode'] = _sanitize_tracks_mode(saved.get('tracks_mode'))
        if 'tracks_max' in saved:
            cfg['tracks_max'] = _sanitize_tracks_max(saved.get('tracks_max'))
        if 'tracks_dedupe' in saved:
            cfg['tracks_dedupe'] = _sanitize_tracks_dedupe(saved.get('tracks_dedupe'))
        if 'car_pick_mode' in saved:
            cfg['car_pick_mode'] = _sanitize_car_pick_mode(saved.get('car_pick_mode'))
        # repair_mode is the single source of truth; allow_repair is derived.
        # Legacy configs only had allow_repair, so honour it when repair_mode
        # is absent (an old allow_repair=true must not silently become disq).
        if 'repair_mode' in saved:
            cfg['repair_mode'] = _dep._safe_choice(
                saved.get('repair_mode'), cfg['repair_mode'], EVENTS_REPAIR_MODES)
        elif 'allow_repair' in saved:
            cfg['repair_mode'] = 'allow' if _dep._as_bool(saved.get('allow_repair')) else 'disq'
        cfg['race_format'] = _dep._safe_choice(
            saved.get('race_format'), 'sprint', EVENTS_RACE_FORMATS)
        cfg['allow_repair'] = cfg['repair_mode'] == 'allow'
        # powerup_mode / powerups_enabled kept consistent, mode wins.
        if 'powerup_mode' in saved:
            cfg['powerup_mode'] = _dep._safe_choice(
                saved.get('powerup_mode'), cfg['powerup_mode'], EVENTS_POWERUP_MODES)
        elif 'powerups_enabled' in saved:
            cfg['powerups_enabled'] = _dep._as_bool(saved.get('powerups_enabled'), True)
            if not cfg['powerups_enabled']:
                cfg['powerup_mode'] = 'off'
        cfg['powerups_enabled'] = cfg['powerup_mode'] != 'off'
        # Checkpoint repair and the ring format need checkpoints; keep the
        # effective config valid.
        if cfg['repair_mode'] == 'checkpoint' or cfg['race_format'] == 'ring':
            cfg['checkpoints_enabled'] = True
        # A legacy min > max would otherwise block unrelated saves forever.
        if cfg['max_power_hp'] > 0 and cfg['min_power_hp'] > cfg['max_power_hp']:
            warnings.append(
                'Сохранённый минимум мощности был больше максимума — минимум сброшен в 0.')
            cfg['min_power_hp'] = 0
    # Random start is always on: the dashboard has no manual start control and
    # every launch uses the shared 1-4 km random start where the format allows.
    # Keep the key in pool_config.json/settings.txt for old servers and tests.
    cfg['random_start'] = True
    # Library dedupe is always on; the key stays for old servers/tests.
    cfg['tracks_dedupe'] = True
    # settings.txt is the single source of truth for the KE language.  A stale
    # language in pool_config.json must never override the in-game setting.
    cfg['language'] = _events_language_from_settings()
    cfg['_warnings'] = warnings
    if warnings:
        try:
            key = tuple(warnings)
            if _POOL_WARNINGS_LOGGED['key'] != key:
                _POOL_WARNINGS_LOGGED['key'] = key
                _dep.app.logger.warning('pool_config sanitised: %s', '; '.join(warnings))
        except Exception:
            pass
    return cfg, mod_vehicles



def load_events_pool_config():
    """Cached pool config + vehicle scan, keyed by the filesystem signature."""
    global _EVENTS_CONFIG_CACHE
    signature = _mod_scan_signature()
    now = time.monotonic()
    cached = _EVENTS_CONFIG_CACHE
    if cached['config'] is not None and cached['signature'] == signature and (now - cached['ts']) < MOD_SCAN_CACHE_TTL:
        return dict(cached['config']), cached['vehicles']
    with _MOD_CACHE_LOCK:
        now = time.monotonic()
        cached = _EVENTS_CONFIG_CACHE
        if cached['config'] is not None and cached['signature'] == signature and (now - cached['ts']) < MOD_SCAN_CACHE_TTL:
            return dict(cached['config']), cached['vehicles']
        mod_vehicles = _dep.scan_modded_vehicles()
        cfg, mod_vehicles = _build_events_pool_config(mod_vehicles)
        _EVENTS_CONFIG_CACHE = {
            'signature': signature,
            'ts': now,
            'config': cfg,
            'vehicles': mod_vehicles,
        }
        return dict(cfg), mod_vehicles

# Maps that run in winter mode (snow/ice): KunetskaEvents enables winter tyres
# via winter_tires=1 in settings.txt.  The list and the auto/on/off mode live
# in pool_config.json; the default keeps snowy_mountain as the only snow map.
EVENTS_WINTER_TIRES_MODES = ('auto', 'on', 'off')
EVENTS_WINTER_MAP_PATHS_DEFAULT = ('/levels/snowy_mountain/info.json',)
# Kept for backwards compatibility with code/tests that imported the old set.
EVENTS_WINTER_MAP_PATHS = frozenset(EVENTS_WINTER_MAP_PATHS_DEFAULT)


def _sanitize_winter_tires_mode(value):
    """Winter tyres mode: auto (by map), always on, always off."""
    if isinstance(value, str):
        mode = value.strip().lower()
        if mode in EVENTS_WINTER_TIRES_MODES:
            return mode
    return 'auto'


def _sanitize_tracks_mode(value):
    """Track mode: ``library`` or ``generate``; anything else uses ``library``."""
    if isinstance(value, str):
        mode = value.strip().lower()
        if mode in EVENTS_TRACKS_MODES:
            return mode
    return EVENTS_TRACKS_MODE_DEFAULT


def _sanitize_car_pick_mode(value):
    """Car pick mode: random from pool, each player chooses, or a shared vote."""
    if isinstance(value, str):
        mode = value.strip().lower()
        if mode in EVENTS_CAR_PICK_MODES:
            return mode
    return EVENTS_CAR_PICK_MODE_DEFAULT


def _sanitize_tracks_max(value):
    """Per-bucket limit: 10..100; old values above 100 clamp to 100."""
    return _dep._safe_int(value, EVENTS_TRACKS_MAX_DEFAULT, *EVENTS_TRACKS_MAX_RANGE)


def _sanitize_tracks_dedupe(value):
    """Deduplication is always enabled; keep the key for compatibility."""
    return True


def _sanitize_winter_maps(value, default=None):
    """Clean a list of BeamNG ``Map`` paths (``/levels/<name>/info.json``).

    Accepts a list/tuple or a string split on newlines, commas and semicolons.
    ``None`` returns the default list; an explicitly empty value returns ``[]``
    so the operator can disable auto winter mode for every map.
    """
    fallback = EVENTS_WINTER_MAP_PATHS_DEFAULT if default is None else default
    if value is None:
        return list(fallback)
    if isinstance(value, str):
        items = re.split(r'[\r\n,;]+', value)
    elif isinstance(value, (list, tuple)):
        items = value
    else:
        return list(fallback)
    out = []
    seen = set()
    for item in items:
        if not isinstance(item, str):
            continue
        path = item.strip()
        if not path or len(path) < 3 or len(path) > 200:
            continue
        if not path.startswith('/'):
            continue
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
            continue
        if '|' in path:
            continue
        key = path.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


def _events_current_map_path():
    try:
        return str(_dep.get_server_config().get('Map', '') or '').strip()
    except Exception:
        return ''


def _events_winter_settings_from_pool_file():
    """Raw winter fields from pool_config.json without a full mod scan."""
    mode = 'auto'
    maps = list(EVENTS_WINTER_MAP_PATHS_DEFAULT)
    try:
        with open(_dep.EVENTS_POOL_CFG_PATH, 'r', encoding='utf-8') as handle:
            raw = json.load(handle)
    except Exception:
        raw = None
    if isinstance(raw, dict):
        mode = _sanitize_winter_tires_mode(raw.get('winter_tires_mode'))
        if 'winter_maps' in raw:
            maps = _sanitize_winter_maps(raw.get('winter_maps'))
    return mode, maps


def _events_winter_tires_enabled(cfg=None):
    """Whether winter tyres are active for the current map and config mode."""
    if isinstance(cfg, dict):
        mode = _sanitize_winter_tires_mode(cfg.get('winter_tires_mode'))
        if 'winter_maps' in cfg:
            maps = _sanitize_winter_maps(cfg.get('winter_maps'))
        else:
            maps = list(EVENTS_WINTER_MAP_PATHS_DEFAULT)
    else:
        mode, maps = _events_winter_settings_from_pool_file()
    if mode == 'on':
        return True
    if mode == 'off':
        return False
    map_path = _dep._events_current_map_path().lower()
    if not map_path:
        return False
    return map_path in {str(item).lower() for item in maps}


def _events_map_is_winter(cfg=None):
    return _events_winter_tires_enabled(cfg)


def _events_winter_tires_line(cfg=None):
    return f"winter_tires={'1' if _events_map_is_winter(cfg) else '0'}"


def _sanitize_language(value):
    """Only ru/en are persisted; unknown or missing values mean English."""
    if isinstance(value, str):
        language = value.strip().lower()
        if language in EVENTS_LANGUAGES:
            return language
    return EVENTS_LANGUAGE_DEFAULT


def _read_events_settings_values():
    """Parse settings.txt into a dict without creating or repairing it."""
    values = {}
    try:
        with open(_dep.EVENTS_SETTINGS_PATH, 'r', encoding='utf-8') as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, _, value = line.partition('=')
                values[key.strip()] = value.strip()
    except OSError:
        pass
    return values


def events_language_configured():
    value = _read_events_settings_values().get('language')
    return isinstance(value, str) and value.strip().lower() in EVENTS_LANGUAGES


def _events_language_from_settings():
    """The KE language lives in settings.txt; pool_config.json cannot override it."""
    value = _read_events_settings_values().get('language')
    if isinstance(value, str) and value.strip().lower() in EVENTS_LANGUAGES:
        return value.strip().lower()
    return EVENTS_LANGUAGE_DEFAULT


def _persistable_events_pool_config(cfg):
    """Drop derived keys so pool_config.json stays a pool/rules file only."""
    return {key: value for key, value in cfg.items()
            if key not in ('language', '_warnings')}


def _events_pool_revision(cfg):
    """Stable revision for optimistic concurrency checks on pool saves."""
    persisted = _persistable_events_pool_config(cfg or {})
    payload = json.dumps(persisted, sort_keys=True, ensure_ascii=False,
                         separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


def _events_language_command(cfg, previous_language):
    """Return SET_LANGUAGE only when the effective language actually changed."""
    language = _sanitize_language(cfg.get('language'))
    if language == _sanitize_language(previous_language):
        return None
    return f'SET_LANGUAGE|{language}'


def _sanitize_reset_limit(value):
    """Accept only the supported reset-limit choices; unknown values default to 2."""
    if isinstance(value, bool):
        return 2
    try:
        limit = int(value)
    except (TypeError, ValueError, OverflowError):
        return 2
    if isinstance(value, float) and not value.is_integer():
        return 2
    if isinstance(value, str) and str(limit) != value.strip():
        return 2
    return limit if limit in (0, 1, 2, 3, 5) else 2


def _sanitize_fairness_mode(value, default='penalty'):
    """Fairness mode: off, penalty or disq; unknown values fall back to default."""
    if isinstance(value, str):
        mode = value.strip().lower()
        if mode in EVENTS_FAIRNESS_MODES:
            return mode
    return default


def _sanitize_cut_penalty(value):
    return _dep._safe_int(value, EVENTS_CUT_PENALTY_DEFAULT, *EVENTS_CUT_PENALTY_RANGE)


def _sanitize_cut_limit(value):
    return _dep._safe_int(value, EVENTS_CUT_LIMIT_DEFAULT, *EVENTS_CUT_LIMIT_RANGE)


def _sanitize_drag_penalty(value):
    return _dep._safe_int(value, EVENTS_DRAG_PENALTY_DEFAULT, *EVENTS_DRAG_PENALTY_RANGE)


def _sanitize_drag_limit(value):
    return _dep._safe_int(value, EVENTS_DRAG_LIMIT_DEFAULT, *EVENTS_DRAG_LIMIT_RANGE)


def _sanitize_ring_laps(value):
    return _dep._safe_int(value, EVENTS_RING_LAPS_DEFAULT, *EVENTS_RING_LAPS_RANGE)


def _sanitize_free_mech_repair(value):
    """Boolean toggle with a true default for missing or unknown values."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value == 1:
            return True
        if value == 0:
            return False
        return True
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ('1', 'true', 'on', 'yes'):
            return True
        if text in ('0', 'false', 'off', 'no'):
            return False
    return True


def _sanitize_auto_dnf_delay(value):
    """Auto-DNF delay choices: 0/5/10/15 seconds or off; unknown -> 10."""
    if isinstance(value, bool):
        return EVENTS_AUTO_DNF_DELAY_DEFAULT
    if isinstance(value, int):
        value = str(value)
    elif isinstance(value, float):
        if not value.is_integer():
            return EVENTS_AUTO_DNF_DELAY_DEFAULT
        value = str(int(value))
    if isinstance(value, str):
        text = value.strip().lower()
        if text in EVENTS_AUTO_DNF_DELAYS:
            return text
    return EVENTS_AUTO_DNF_DELAY_DEFAULT


def write_events_settings_file(cfg):
    # repair_mode is authoritative; allow_repair is derived from it here too so
    # settings.txt can never disagree with pool_config.json.
    repair_mode = _dep._safe_choice(cfg.get('repair_mode'), 'disq', EVENTS_REPAIR_MODES)
    race_format = _dep._safe_choice(cfg.get('race_format'), 'sprint', EVENTS_RACE_FORMATS)
    allow_repair = repair_mode == 'allow'
    countdown = _dep._safe_int(cfg.get('countdown_sec'), 10, 3, 30)
    finish_timeout = _dep._safe_int(cfg.get('finish_timeout_sec'), 45, 30, 120)
    radius = _dep._safe_int(cfg.get('finish_radius'), 15, 5, 150)
    checkpoints_enabled = (_dep._as_bool(cfg.get('checkpoints_enabled'), False)
                           or repair_mode == 'checkpoint' or race_format == 'ring')
    lines = [
        f"allow_repair={'1' if allow_repair else '0'}",
        f"repair_mode={repair_mode}",
        f"race_format={race_format}",
        f"ring_laps={_sanitize_ring_laps(cfg.get('ring_laps'))}",
        f"reset_limit={_sanitize_reset_limit(cfg.get('reset_limit', 2))}",
        f"dnf_broken={'1' if _dep._as_bool(cfg.get('dnf_broken'), True) else '0'}",
        f"free_mech_repair={'1' if _sanitize_free_mech_repair(cfg.get('free_mech_repair')) else '0'}",
        f"auto_dnf_delay={_sanitize_auto_dnf_delay(cfg.get('auto_dnf_delay'))}",
        f"checkpoints_enabled={'1' if checkpoints_enabled else '0'}",
        f"ready_check_enabled={'1' if _dep._as_bool(cfg.get('ready_check_enabled'), False) else '0'}",
        f"balance_enabled={'1' if _dep._as_bool(cfg.get('balance_enabled'), True) else '0'}",
        f"sabotage_target={_sanitize_sabotage_target(cfg.get('sabotage_target'))}",
        "random_start=1",
        f"bomzh_filter={'1' if _dep._as_bool(cfg.get('bomzh_filter'), True) else '0'}",
        f"collision_mode={_dep._safe_choice(cfg.get('collision_mode'), 'off', EVENTS_COLLISION_MODES)}",
        f"collision_both={'1' if _dep._as_bool(cfg.get('collision_both'), True) else '0'}",
        f"cut_mode={_sanitize_fairness_mode(cfg.get('cut_mode'))}",
        f"cut_penalty_sec={_sanitize_cut_penalty(cfg.get('cut_penalty_sec'))}",
        f"cut_limit={_sanitize_cut_limit(cfg.get('cut_limit'))}",
        f"drag_mode={_sanitize_fairness_mode(cfg.get('drag_mode'))}",
        f"drag_penalty_sec={_sanitize_drag_penalty(cfg.get('drag_penalty_sec'))}",
        f"drag_limit={_sanitize_drag_limit(cfg.get('drag_limit'))}",
        f"countdown_sec={countdown}",
        f"finish_timeout={finish_timeout}",
        f"powerup_mode={_dep._safe_choice(cfg.get('powerup_mode'), 'arcade', EVENTS_POWERUP_MODES)}",
        f"finish_radius={radius}",
        f"language={_sanitize_language(cfg.get('language'))}",
        _events_winter_tires_line(cfg),
        f"tracks_mode={_sanitize_tracks_mode(cfg.get('tracks_mode'))}",
        f"tracks_max={_sanitize_tracks_max(cfg.get('tracks_max'))}",
        f"tracks_dedupe={'1' if _sanitize_tracks_dedupe(cfg.get('tracks_dedupe')) else '0'}",
        f"car_pick_mode={_sanitize_car_pick_mode(cfg.get('car_pick_mode'))}",
    ]
    _dep._atomic_write_text(_dep.EVENTS_SETTINGS_PATH, '\n'.join(lines) + '\n')


def _update_events_settings_file_key(key, value):
    """Replace one key in an existing settings.txt without touching the rest."""
    try:
        with open(_dep.EVENTS_SETTINGS_PATH, 'r', encoding='utf-8') as handle:
            lines = handle.read().splitlines()
    except OSError:
        return False
    out = []
    found = False
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith('#') and '=' in stripped:
            line_key, _, _rest = stripped.partition('=')
            if line_key.strip() == key:
                if not found:
                    out.append(f'{key}={value}')
                    found = True
                continue
        out.append(line)
    if not found:
        out.append(f'{key}={value}')
    try:
        _dep._atomic_write_text(_dep.EVENTS_SETTINGS_PATH, '\n'.join(out) + '\n')
    except OSError:
        return False
    return True


def _sync_events_winter_settings():
    """Refresh winter_tires in settings.txt after the active map changed.

    When pool_config.json exists, rewrite settings.txt from it (same path as a
    pool save, so every key stays consistent).  Otherwise patch only the
    winter_tires line of an existing settings.txt; a server without any KE
    files is left untouched.  No runtime command is queued: the running server
    still has the old map loaded, and the mod reads settings.txt on restart or
    on the next race preparation anyway.
    """
    synced = False
    if os.path.isfile(_dep.EVENTS_POOL_CFG_PATH):
        try:
            cfg, _vehicles = _dep.load_events_pool_config()
            if isinstance(cfg, dict):
                _dep.write_events_settings_file(cfg)
                synced = True
        except Exception:
            _dep.app.logger.exception('winter settings sync via pool config failed')
    if not synced:
        active = _events_winter_tires_enabled()
        if os.path.isfile(_dep.EVENTS_SETTINGS_PATH):
            synced = _update_events_settings_file_key(
                'winter_tires', '1' if active else '0')
    return synced

def _pool_class_mask(cfg):
    raw = cfg.get('vehicle_classes')
    if raw is None:
        return set(EVENTS_CLASS_KEYS)
    return {c for c in _sanitize_vehicle_classes(raw)}


def _pool_power_limit(cfg):
    return _sanitize_power_limit(cfg.get('max_power_hp', 0))


def _pool_min_power_limit(cfg):
    return _sanitize_power_limit(cfg.get('min_power_hp', 0))


def _pool_transmission_mask(cfg):
    raw = cfg.get('transmissions')
    if raw is None:
        return set(EVENTS_TRANSMISSION_KEYS)
    return set(_sanitize_transmissions(raw))


def _transmission_filter_active(cfg):
    return _pool_transmission_mask(cfg) != set(EVENTS_TRANSMISSION_KEYS)


def _filter_configs_by_power(configs, config_power, min_limit, max_limit):
    """Drop configs outside the hp window.

    Unknown power is acceptable for a maximum-only filter (we cannot prove the
    car is too strong), but it cannot satisfy a minimum: a car with unknown hp
    may be far below the requested floor, so it is excluded when min is set.
    """
    kept = []
    skipped = 0
    unknown = 0
    unknown_skipped = 0
    power_map = config_power if isinstance(config_power, dict) else {}
    for config_name in configs:
        hp = power_map.get(config_name)
        if hp is None:
            if min_limit:
                unknown_skipped += 1
            else:
                kept.append(config_name)
                unknown += 1
        elif ((max_limit and float(hp) > float(max_limit))
              or (min_limit and float(hp) < float(min_limit))):
            skipped += 1
        else:
            kept.append(config_name)
    return kept, skipped, unknown, unknown_skipped


def _filter_configs_by_transmission(configs, transmission_map, allowed):
    """Drop configs whose known transmission type is disabled.

    Unknown transmissions (or a model with no data at all) are kept: we cannot
    prove they are excluded, and silently removing a whole car would be worse.
    """
    kept = []
    skipped = 0
    unknown = 0
    allowed = set(allowed or ())
    mapping = transmission_map if isinstance(transmission_map, dict) else {}
    for config_name in configs:
        transmission = _normalize_transmission(mapping.get(config_name))
        if transmission is None:
            kept.append(config_name)
            unknown += 1
        elif transmission in allowed:
            kept.append(config_name)
        else:
            skipped += 1
    return kept, skipped, unknown


_POOL_MODEL_RE = re.compile(r'[A-Za-z0-9_.\-]+')


def _pool_model(value):
    """Only plain BeamNG model keys may become active_pool.txt line prefixes."""
    text = str(value or '').strip()
    return text if text and _POOL_MODEL_RE.fullmatch(text) else None


def _pool_text(value, limit=160):
    """Flatten a display name/config for the pipe-delimited active_pool.txt."""
    text = re.sub(r'[\r\n|,]+', ' ', str(value if value is not None else ''))
    text = re.sub(r'\s{2,}', ' ', text).strip()
    return text[:limit]


def build_active_pool_entries(cfg, mod_vehicles):
    """Build active_pool.txt lines plus filter statistics (no file write)."""
    enabled_v = set(cfg.get('enabled_vanilla', []))
    enabled_m = set(cfg.get('enabled_mods', []))
    allowed_classes = _pool_class_mask(cfg)
    power_limit = _pool_power_limit(cfg)
    min_power_limit = _pool_min_power_limit(cfg)
    allowed_transmissions = _pool_transmission_mask(cfg)
    transmission_filter_active = allowed_transmissions != set(EVENTS_TRANSMISSION_KEYS)
    lines = ['# model|display_name|comma_separated_configs|hp|weight|drive|trans|top|accel|torque|induction|preview']
    stats = {
        'active_count': 0,
        'active_vanilla': 0,
        'active_mods': 0,
        'skipped_classes': 0,
        'skipped_vehicles_power': 0,
        'filtered_configs': 0,
        'unknown_power_configs': 0,
        'unknown_power_skipped': 0,
        'skipped_vehicles_transmission': 0,
        'skipped_transmission_configs': 0,
        'unknown_transmission_configs': 0,
        'skipped_invalid_lines': 0,
        'power_limit_hp': power_limit,
        'min_power_hp': min_power_limit,
    }
    vanilla_power = _dep._load_vanilla_power_ps()
    vanilla_transmission = _dep._load_vanilla_transmission()
    vanilla_stats = _dep._load_vanilla_stats()
    overlay = _dep._vanilla_config_overlay()
    for vc in _dep.ROULETTE_VANILLA_CARS:
        model = _pool_model(vc.get('model'))
        if not model:
            stats['skipped_invalid_lines'] += 1
            continue
        if model not in enabled_v:
            continue
        if vc.get('vehicle_class', 'other') not in allowed_classes:
            stats['skipped_classes'] += 1
            continue
        configs = []
        ps_map = vanilla_power.get(vc['model']) or {}
        hp_map = {}
        for cfg_name, ps in ps_map.items():
            hp = _ps_to_hp(ps)
            if hp:
                hp_map[cfg_name] = hp
        overlay_entry = overlay.get(model.lower()) or {}
        overlay_cfgs = overlay_entry.get('configs') or {}
        overlay_previews = overlay_entry.get('previews') or {}
        config_names = set(hp_map)
        power_map = dict(hp_map)
        for cfg_name, cfg_data in overlay_cfgs.items():
            if not cfg_name:
                continue
            config_names.add(cfg_name)
            hp = cfg_data.get('power_hp') if isinstance(cfg_data, dict) else None
            if hp:
                # A mod config overrides the stock .pc of the same name.
                power_map[cfg_name] = hp
            elif cfg_name not in power_map:
                power_map[cfg_name] = None
        trans_map = dict(vanilla_transmission.get(model) or {})
        for cfg_name, cfg_data in overlay_cfgs.items():
            transmission = cfg_data.get('transmission') if isinstance(cfg_data, dict) else None
            if transmission:
                trans_map[cfg_name] = transmission
        if not any(power_map.values()) and min_power_limit > 0:
            # No power data: a minimum cannot be verified, so exclude it.
            stats['skipped_vehicles_power'] += 1
            stats['unknown_power_skipped'] += 1
            continue
        if config_names:
            if power_limit > 0 or min_power_limit > 0:
                kept, skipped, unknown, unknown_skipped = _filter_configs_by_power(
                    sorted(config_names), power_map, min_power_limit, power_limit)
                stats['filtered_configs'] += skipped
                stats['unknown_power_configs'] += unknown
                stats['unknown_power_skipped'] += unknown_skipped
                if not kept:
                    stats['skipped_vehicles_power'] += 1
                    continue
                configs = kept
            else:
                # Pin the exact configs server-side so every client spawns the
                # same variant instead of each rolling its own __random__.
                configs = sorted(config_names)
        if transmission_filter_active and configs:
            kept, skipped, unknown = _filter_configs_by_transmission(
                configs, trans_map, allowed_transmissions)
            stats['skipped_transmission_configs'] += skipped
            stats['unknown_transmission_configs'] += unknown
            if not kept:
                stats['skipped_vehicles_transmission'] += 1
                continue
            configs = kept
        model_stats = vanilla_stats.get(vc['model']) or {}
        meta_by_cfg = {}
        for cfg_name in configs:
            base_stats = model_stats.get(cfg_name)
            entry_stats = dict(base_stats) if isinstance(base_stats, dict) else {}
            overlay_cfg = overlay_cfgs.get(cfg_name)
            if isinstance(overlay_cfg, dict):
                _merge_stats_into(entry_stats, overlay_cfg.get('stats'), overwrite=True)
            hp_value = power_map.get(cfg_name)
            if not hp_value:
                hp_value = entry_stats.get('hp')
            if hp_value:
                entry_stats['hp'] = hp_value
            transmission = _normalize_transmission(trans_map.get(cfg_name))
            if transmission:
                entry_stats['trans'] = transmission
            overlay_preview = _resolve_preview(
                overlay_previews, model, cfg_name,
                allow_default=cfg_name in overlay_cfgs)
            if overlay_preview:
                entry_stats['preview'] = overlay_preview
            meta_by_cfg[cfg_name] = entry_stats
        safe_name = _pool_text(vc.get('name') or model)
        cfgs, meta_columns = _pool_metadata_columns(configs, meta_by_cfg)
        lines.append('|'.join([model, safe_name, cfgs] + meta_columns))
        stats['active_count'] += 1
        stats['active_vanilla'] += 1
    for mv in mod_vehicles:
        if mv['id'] not in enabled_m:
            continue
        model = _pool_model(mv.get('model'))
        if not model:
            stats['skipped_invalid_lines'] += 1
            continue
        if mv.get('vehicle_class', 'other') not in allowed_classes:
            stats['skipped_classes'] += 1
            continue
        configs = [str(c) for c in mv.get('configs', [])]
        if (power_limit > 0 or min_power_limit > 0) and configs:
            kept, skipped, unknown, unknown_skipped = _filter_configs_by_power(
                configs, mv.get('config_power'), min_power_limit, power_limit)
            stats['filtered_configs'] += skipped
            stats['unknown_power_configs'] += unknown
            stats['unknown_power_skipped'] += unknown_skipped
            if not kept:
                # Every known config is outside the window; skipping the
                # vehicle is safer than letting the plugin pick at random.
                stats['skipped_vehicles_power'] += 1
                continue
            configs = kept
        elif (power_limit > 0 or min_power_limit > 0) and not configs:
            power_hp = mv.get('power_hp')
            if power_hp is None and min_power_limit > 0:
                stats['skipped_vehicles_power'] += 1
                stats['unknown_power_skipped'] += 1
                continue
            if power_hp is not None and (
                    (power_limit > 0 and int(power_hp) > power_limit)
                    or (min_power_limit > 0 and int(power_hp) < min_power_limit)):
                stats['skipped_vehicles_power'] += 1
                continue
        raw_transmission = mv.get('config_transmission')
        if not isinstance(raw_transmission, dict):
            raw_transmission = mv.get('transmission')
        if isinstance(raw_transmission, str):
            normalized = _normalize_transmission(raw_transmission)
            raw_transmission = (
                {config_name: normalized for config_name in configs}
                if normalized else {}
            )
        elif not isinstance(raw_transmission, dict):
            raw_transmission = {}
        if transmission_filter_active and configs:
            kept, skipped, unknown = _filter_configs_by_transmission(
                configs, raw_transmission, allowed_transmissions)
            stats['skipped_transmission_configs'] += skipped
            stats['unknown_transmission_configs'] += unknown
            if not kept:
                stats['skipped_vehicles_transmission'] += 1
                continue
            configs = kept
        mod_stats = mv.get('config_stats')
        if not isinstance(mod_stats, dict):
            mod_stats = {}
        mod_preview = mv.get('config_preview')
        if not isinstance(mod_preview, dict):
            mod_preview = {}
        preview_files = mv.get('_preview_files')
        if not isinstance(preview_files, dict):
            preview_files = {}
        power_map_mod = mv.get('config_power')
        if not isinstance(power_map_mod, dict):
            power_map_mod = {}
        meta_by_cfg = {}
        for cfg_name in configs:
            base_stats = mod_stats.get(cfg_name)
            entry_stats = dict(base_stats) if isinstance(base_stats, dict) else {}
            hp_value = power_map_mod.get(cfg_name)
            if not hp_value:
                hp_value = entry_stats.get('hp')
            if not hp_value:
                hp_value = _config_power_hp(cfg_name)
            if hp_value:
                entry_stats['hp'] = hp_value
            transmission = _normalize_transmission(raw_transmission.get(cfg_name))
            if transmission:
                entry_stats['trans'] = transmission
            preview = mod_preview.get(cfg_name)
            if not preview and preview_files:
                preview = _resolve_preview(preview_files, model, cfg_name)
            if preview:
                entry_stats['preview'] = preview
            meta_by_cfg[cfg_name] = entry_stats
        safe_name = _pool_text(mv.get('name') or model)
        cfgs, meta_columns = _pool_metadata_columns(configs, meta_by_cfg)
        lines.append('|'.join([model, safe_name, cfgs] + meta_columns))
        stats['active_count'] += 1
        stats['active_mods'] += 1
    return lines, stats


_ACTIVE_POOL_CFG_KEYS = (
    'enabled_vanilla', 'enabled_mods', 'vehicle_classes', 'transmissions',
    'min_power_hp', 'max_power_hp',
)


def active_pool_entries_cached(cfg, mod_vehicles):
    """Build active pool entries once per mods/config signature (hot polls)."""
    cfg_key = tuple((key, repr(cfg.get(key))) for key in _ACTIVE_POOL_CFG_KEYS)
    mod_key = tuple(sorted(
        str(item.get('id', '')) for item in (mod_vehicles or [])
        if isinstance(item, dict)))
    signature = (
        _mod_scan_signature(),
        cfg_key,
        mod_key,
        os.path.abspath(getattr(_dep, 'EVENTS_POOL_CFG_PATH', '') or ''),
        os.path.abspath(getattr(_dep, 'EVENTS_SETTINGS_PATH', '') or ''),
        os.path.abspath(getattr(_dep, 'MODS_DIR', '') or ''),
        os.path.abspath(getattr(_dep, 'DISABLED_MODS_DIR', '') or ''),
    )
    now = time.monotonic()
    cached = _ACTIVE_POOL_CACHE
    if (cached.get('lines') is not None
            and cached.get('signature') == signature
            and (now - cached.get('ts', 0.0)) < MOD_SCAN_CACHE_TTL):
        return cached['lines'], cached['stats']
    with _MOD_CACHE_LOCK:
        now = time.monotonic()
        cached = _ACTIVE_POOL_CACHE
        if (cached.get('lines') is not None
                and cached.get('signature') == signature
                and (now - cached.get('ts', 0.0)) < MOD_SCAN_CACHE_TTL):
            return cached['lines'], cached['stats']
        lines, stats = _dep.build_active_pool_entries(cfg, mod_vehicles)
        _ACTIVE_POOL_CACHE.update({
            'signature': signature, 'ts': now,
            'lines': lines, 'stats': stats,
        })
        return lines, stats


def write_active_pool_lines(lines):
    _dep._atomic_write_text(_dep.EVENTS_ACTIVE_POOL_PATH, '\n'.join(lines) + '\n')


def write_active_pool_file(cfg, mod_vehicles):
    lines, stats = _dep.build_active_pool_entries(cfg, mod_vehicles)
    _dep.write_active_pool_lines(lines)
    _dep.write_events_settings_file(cfg)
    _dep.write_vehicle_classes()
    return stats

_EVENTS_CMD_LOCK = threading.Lock()
_EVENTS_CMD_MAX_LEN = 300


def _events_cmd_line(line):
    """One safe command line; control chars can never split into two commands."""
    if not isinstance(line, str):
        return None
    text = re.sub(r'[\x00-\x1f\x7f]+', ' ', line).strip()
    if not text or len(text) > _EVENTS_CMD_MAX_LEN:
        return None
    return text


def _ensure_cmd_append_marker():
    """Mark the command file as append-only so the plugin switches to the
    offset/ack reader (never renaming cmd.txt) instead of the legacy rename
    protocol.  Older plugins simply ignore the marker and keep working.
    """
    marker = _dep.EVENTS_CMD_PATH + '.append'
    try:
        if not os.path.exists(marker):
            with open(marker, 'w', encoding='utf-8') as handle:
                handle.write('v2\n')
                handle.flush()
    except OSError:
        pass


def send_events_cmd(line):
    """Append a command for KunetskaEvents and force it to disk.

    The lock serialises dashboard writers; flush and fsync make each append
    durable before the HTTP request returns.  The plugin-side append marker is
    created before the first append so it never consumes this file by rename.
    """
    text = _events_cmd_line(line)
    if text is None:
        return False
    with _EVENTS_CMD_LOCK:
        directory = os.path.dirname(_dep.EVENTS_CMD_PATH)
        if directory:
            os.makedirs(directory, exist_ok=True)
        _ensure_cmd_append_marker()
        with open(_dep.EVENTS_CMD_PATH, 'a', encoding='utf-8') as f:
            f.write(text + '\n')
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
    return True

def _fresh_online_ids():
    """Set of online player ids, or None when the players file is stale."""
    players, _updated, fresh = _dep._read_players_file()
    if not fresh:
        return None
    return {str(p['id']) for p in players}


def _fresh_online_count():
    """Online player count from a fresh players snapshot, or None when stale."""
    ids = _fresh_online_ids()
    return None if ids is None else len(ids)


def clear_events_finish():
    """Forget the saved race finish and tell the running plugin too.

    Called when the map changes: the point was picked on the previous map, so
    its height is wrong on the new one and the finish becomes unreachable.
    Deleting the file also covers a plugin that is down for the restart.
    """
    path = os.path.join(_dep.SERVER_MODS_DIR, 'KunetskaEvents', 'finish_point.txt')
    removed = False
    try:
        os.remove(path)
        removed = True
    except FileNotFoundError:
        removed = True
    except OSError:
        _dep.app.logger.warning('could not remove %s', path)
    sent = _dep.send_events_cmd('CLEAR_FINISH')
    return removed or sent


def queue_race_selection(data):
    """Send the dashboard's participant list before a race start command.

    ``'*'`` is the explicit all-players marker.  An empty list means "clear the
    selection" (the plugin then races everyone), so callers must not send one
    unless that is intended.  A non-empty list that matches no fresh online
    player is rejected instead of silently falling back to everyone.
    """
    if not _events_server_running():
        return 'Сервер остановлен — команда не поставлена в очередь'
    ids = data.get('player_ids') if isinstance(data, dict) else None
    if ids == '*':
        _dep.send_events_cmd('SET_RACE_SELECTION|*')
        return None
    if not isinstance(ids, list):
        # No selection supplied (older UI): clear any previous selection.
        _dep.send_events_cmd('SET_RACE_SELECTION|')
        return None
    clean = []
    for value in ids:
        try:
            pid = int(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if pid >= 0:
            clean.append(str(pid))
    online = _fresh_online_ids()
    if clean and online is not None and not (set(clean) & online):
        return ('Выбранные участники не в сети. Обнови список игроков '
                'или запусти заезд для всех.')
    _dep.send_events_cmd('SET_RACE_SELECTION|' + ','.join(clean))
    return None

@app.route('/api/events/status')
def api_events_status():
    state = {'phase': 'idle', 'mode': 'race', 'car_name': '', 'participants': [], 'finish_order': [], 'finish': None}
    if os.path.exists(_dep.EVENTS_STATE_PATH):
        try:
            with open(_dep.EVENTS_STATE_PATH, 'r', encoding='utf-8') as f:
                state = json.load(f)
        except Exception:
            pass
    cfg = {}
    mod_vehicles = []
    try:
        cfg, mod_vehicles = _dep.load_events_pool_config()
    except Exception:
        cfg = {}
        mod_vehicles = []
    if not isinstance(cfg, dict):
        cfg = {}

    online = False
    try:
        online = bool(_dep.get_server_process().get('running'))
    except Exception:
        online = False

    players, players_source = _dep._player_count()

    pool_count = 0
    try:
        _lines, pool_stats = _dep.active_pool_entries_cached(cfg, mod_vehicles)
        pool_count = int(pool_stats.get('active_count') or 0)
    except Exception:
        for key in ('enabled_vanilla', 'enabled_mods'):
            value = cfg.get(key)
            if isinstance(value, (list, tuple, set, dict)):
                pool_count += len(value)

    return jsonify({
        'state': state,
        'config': cfg,
        'warnings': cfg.get('_warnings', []) if isinstance(cfg, dict) else [],
        'online': online,
        'players': players,
        'players_source': players_source,
        'server_time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'pool_count': pool_count,
    })

@app.route('/api/events/players')
def api_events_players():
    players, updated, fresh = _dep._read_players_file()
    players.sort(key=lambda p: p['name'].lower())
    return jsonify({'players': players, 'updated': updated, 'fresh': fresh})

def _vanilla_pool_item(car, vanilla_power, vanilla_transmission, overlay, enabled):
    """One stock-vehicle row for GET /api/events/pool, with overlay configs merged.

    Config pack data must be visible here too: otherwise the panel shows the
    stock config count and power range while active_pool.txt already contains
    the mod configs.  The merge mirrors build_active_pool_entries: overlay
    configs extend the stock list, and mod power/transmission replace the
    stock value for the same config name.
    """
    model = car['model']
    ps_map = vanilla_power.get(model) or {}
    trans_map = vanilla_transmission.get(model) or {}
    overlay_cfgs = ((overlay or {}).get(model.lower()) or {}).get('configs') or {}
    hp_map = {}
    for cfg_name, ps in ps_map.items():
        hp = _ps_to_hp(ps)
        if hp:
            hp_map[cfg_name] = hp
    config_names = set(ps_map)
    transmissions = dict(trans_map)
    for cfg_name, cfg_data in overlay_cfgs.items():
        if not cfg_name:
            continue
        config_names.add(cfg_name)
        if not isinstance(cfg_data, dict):
            continue
        hp = cfg_data.get('power_hp')
        if hp:
            hp_map[cfg_name] = hp
        transmission = cfg_data.get('transmission')
        if transmission:
            transmissions[cfg_name] = transmission
    hp_values = list(hp_map.values())
    return {
        **car,
        'class_label': _vehicle_class_label(car.get('vehicle_class', 'other')),
        'power_hp': round(max(hp_values)) if hp_values else None,
        'power_min_hp': round(min(hp_values)) if hp_values else None,
        'config_count': len(config_names),
        'power_source': 'info_config' if hp_values else None,
        'has_power_data': bool(hp_values),
        'has_transmission_data': bool(transmissions),
        'enabled': enabled,
    }


@app.route('/api/events/pool', methods=['GET', 'POST'])
def api_events_pool():
    if request.method == 'GET':
        cfg, mod_vehicles = _dep.load_events_pool_config()
        try:
            _dep.write_vehicle_classes()
        except Exception:
            _dep.app.logger.warning('vehicle classes refresh failed', exc_info=True)
        # Read-only: report a missing/stale active_pool.txt instead of writing.
        try:
            _pool_lines, pool_stats = _dep.active_pool_entries_cached(cfg, mod_vehicles)
        except Exception:
            # A corrupt legacy config/data file must not take the whole page
            # down; the UI falls back to the selected-vehicle counters.
            _dep.app.logger.exception('failed to build pool stats for GET')
            pool_stats = {}
        active_pool_exists = os.path.isfile(_dep.EVENTS_ACTIVE_POOL_PATH)
        active_pool_count = None
        pool_stale = True
        if active_pool_exists:
            try:
                with open(_dep.EVENTS_ACTIVE_POOL_PATH, 'r', encoding='utf-8') as f:
                    active_pool_count = sum(
                        1 for line in f
                        if line.strip() and not line.lstrip().startswith('#'))
                pool_mtime = os.stat(_dep.EVENTS_ACTIVE_POOL_PATH).st_mtime_ns
                try:
                    cfg_mtime = os.stat(_dep.EVENTS_POOL_CFG_PATH).st_mtime_ns
                except OSError:
                    cfg_mtime = 0
                pool_stale = (
                    active_pool_count != int(pool_stats.get('active_count') or 0)
                    or pool_mtime < cfg_mtime)
            except Exception:
                active_pool_count = None
                pool_stale = True
        enabled_v = set(cfg.get('enabled_vanilla') or [])
        enabled_m = set(cfg.get('enabled_mods') or [])
        vanilla_power = _dep._load_vanilla_power_ps()
        vanilla_transmission = _dep._load_vanilla_transmission()
        overlay = _dep._vanilla_config_overlay()
        vanilla_list = []
        missing_power = []
        missing_transmission = []
        for c in _dep.ROULETTE_VANILLA_CARS:
            item = _vanilla_pool_item(
                c, vanilla_power, vanilla_transmission, overlay,
                c['model'] in enabled_v)
            if not item['has_power_data']:
                missing_power.append(c['model'])
            if not item['has_transmission_data']:
                missing_transmission.append(c['model'])
            vanilla_list.append(item)
        mod_list = [
            {**{k: v for k, v in m.items()
                if k != 'config_power' and not k.startswith('_')},
             'enabled': m['id'] in enabled_m}
            for m in mod_vehicles
        ]
        power_limit = _pool_power_limit(cfg)
        min_power_limit = _pool_min_power_limit(cfg)
        if power_limit > 0 or min_power_limit > 0:
            if min_power_limit and power_limit:
                window = f'от {min_power_limit} до {power_limit}'
            elif min_power_limit:
                window = f'от {min_power_limit}'
            else:
                window = f'до {power_limit}'
            if min_power_limit:
                unknown_note = ('Машины без данных о мощности исключены: минимум '
                                'нельзя подтвердить.')
            else:
                unknown_note = 'Конфиги без данных о мощности сохраняются.'
            power_note = (
                f'Фильтр мощности {window} л.с. использует данные BeamNG из '
                'info_<config>.json (Power в PS → л.с.): точные значения для '
                'стоковых машин и для модов, которые поставляют info-файлы. '
                'Для модов без Power оценка берётся по кривой момента '
                'двигателя из jbeam и помечается как оценка. '
                + unknown_note
            )
        else:
            power_note = 'Фильтр мощности выключен — в пул попадают все выбранные машины.'
        allowed_transmissions = _pool_transmission_mask(cfg)
        if allowed_transmissions != set(EVENTS_TRANSMISSION_KEYS):
            enabled_labels = [label for key, label in EVENTS_TRANSMISSIONS
                              if key in allowed_transmissions]
            transmission_note = (
                'Фильтр по коробке передач: '
                + (', '.join(enabled_labels) if enabled_labels else 'ничего не выбрано')
                + '. Моды без данных о коробке передач не фильтруются.'
            )
        else:
            transmission_note = ('Фильтр по коробке передач выключен — '
                                 'в пул попадают все выбранные машины.')
        data_warnings = []
        if not vanilla_power:
            data_warnings.append(
                'vanilla_power_ps.json не найден — фильтр мощности не сможет '
                'отфильтровать стоковые машины. Переустановите панель.')
        if not vanilla_transmission:
            data_warnings.append(
                'vanilla_transmission.json не найден — фильтр по коробке передач '
                'не сможет отфильтровать стоковые машины. Переустановите панель.')
        enabled_missing_power = [m for m in missing_power if m in enabled_v]
        enabled_missing_trans = [m for m in missing_transmission if m in enabled_v]
        power_filter_active = power_limit > 0 or min_power_limit > 0
        transmission_filter_active = allowed_transmissions != set(EVENTS_TRANSMISSION_KEYS)
        no_data_models = sorted(set(enabled_missing_power) & set(enabled_missing_trans))
        if power_filter_active and enabled_missing_power:
            data_warnings.append(
                'Нет данных о мощности (конфиги не фильтруются): '
                + ', '.join(enabled_missing_power[:10])
                + (' и др.' if len(enabled_missing_power) > 10 else '') + '.')
        if transmission_filter_active and enabled_missing_trans:
            data_warnings.append(
                'Нет данных о коробке передач (конфиги не фильтруются): '
                + ', '.join(enabled_missing_trans[:10])
                + (' и др.' if len(enabled_missing_trans) > 10 else '') + '.')
        # large_roller has no power/transmission rows in the shipped JSON.  Name
        # it even when both filters are off so the operator is not surprised by
        # an unfilterable/empty-config entry in active_pool.txt.
        if not power_filter_active and not transmission_filter_active and no_data_models:
            data_warnings.append(
                'Нет данных о мощности и коробке передач: '
                + ', '.join(no_data_models[:10])
                + (' и др.' if len(no_data_models) > 10 else '')
                + ' — фильтры по этим параметрам для них не действуют.')
        if not active_pool_exists:
            data_warnings.append(
                'active_pool.txt отсутствует — пул ещё не сохранён из панели.')
        elif pool_stale:
            data_warnings.append(
                f'active_pool.txt устарел: строк {active_pool_count}, '
                f'в конфиге {pool_stats.get("active_count")} — сохраните пул.')
        return jsonify({
            'vanilla': vanilla_list,
            'mods': mod_list,
            'classes': [{'id': key, 'label': label}
                        for key, label in EVENTS_VEHICLE_CLASSES],
            'vehicle_classes': cfg['vehicle_classes'],
            'transmissions': cfg['transmissions'],
            'transmission_options': [{'id': key, 'label': label}
                                     for key, label in EVENTS_TRANSMISSIONS],
            'min_power_hp': cfg['min_power_hp'],
            'max_power_hp': cfg['max_power_hp'],
            'language': cfg['language'],
            'power_limits': list(EVENTS_POWER_LIMITS),
            'power_filter_note': power_note,
            'transmission_filter_note': transmission_note,
            'data_warnings': data_warnings,
            'warnings': cfg.get('_warnings', []),
            'pool_stats': pool_stats,
            'pool_stale': pool_stale,
            'active_pool_exists': active_pool_exists,
            'active_pool_count': active_pool_count,
            'power_data_loaded': bool(vanilla_power),
            'transmission_data_loaded': bool(vanilla_transmission),
            'power_data_models': len(vanilla_power),
            'transmission_data_models': len(vanilla_transmission),
            'allow_repair': cfg['allow_repair'],
            'random_start': cfg['random_start'],
            'bomzh_filter': cfg['bomzh_filter'],
            'collision_mode': cfg['collision_mode'],
            'collision_both': cfg['collision_both'],
            'cut_mode': cfg.get('cut_mode', 'penalty'),
            'cut_penalty_sec': cfg.get('cut_penalty_sec', EVENTS_CUT_PENALTY_DEFAULT),
            'cut_limit': cfg.get('cut_limit', EVENTS_CUT_LIMIT_DEFAULT),
            'drag_mode': cfg.get('drag_mode', 'penalty'),
            'drag_penalty_sec': cfg.get('drag_penalty_sec', EVENTS_DRAG_PENALTY_DEFAULT),
            'drag_limit': cfg.get('drag_limit', EVENTS_DRAG_LIMIT_DEFAULT),
            'ring_laps': cfg.get('ring_laps', EVENTS_RING_LAPS_DEFAULT),
            'countdown_sec': cfg['countdown_sec'],
            'finish_timeout_sec': cfg['finish_timeout_sec'],
            'powerups_enabled': cfg['powerups_enabled'],
            'powerup_mode': cfg['powerup_mode'],
            'repair_mode': cfg['repair_mode'],
            'race_format': cfg['race_format'],
            'reset_limit': cfg['reset_limit'],
            'dnf_broken': cfg['dnf_broken'],
            'free_mech_repair': cfg['free_mech_repair'],
            'auto_dnf_delay': cfg['auto_dnf_delay'],
            'checkpoints_enabled': cfg['checkpoints_enabled'],
            'ready_check_enabled': cfg['ready_check_enabled'],
            'balance_enabled': cfg['balance_enabled'],
            'sabotage_target': cfg['sabotage_target'],
            'finish_radius': cfg['finish_radius'],
            'winter_tires_mode': cfg.get('winter_tires_mode', 'auto'),
            'winter_maps': list(cfg.get('winter_maps') or []),
            'tracks_mode': cfg.get('tracks_mode', EVENTS_TRACKS_MODE_DEFAULT),
            'tracks_max': cfg.get('tracks_max', EVENTS_TRACKS_MAX_DEFAULT),
            'tracks_dedupe': cfg.get('tracks_dedupe', EVENTS_TRACKS_DEDUPE_DEFAULT),
            'car_pick_mode': cfg.get('car_pick_mode', EVENTS_CAR_PICK_MODE_DEFAULT),
            'revision': _events_pool_revision(cfg),
            'current_map': _dep._events_current_map_path(),
            'winter_tires_active': _events_winter_tires_enabled(cfg)
        })
    else:
        data, error = _dep._request_json_dict()
        if error:
            return error

        with _EVENTS_POOL_LOCK:
            current_cfg, mod_vehicles = _dep.load_events_pool_config()
            previous_language = current_cfg.get('language')
            current_revision = _events_pool_revision(current_cfg)
            client_revision = data.get('revision')
            if isinstance(client_revision, str) and client_revision.strip():
                if client_revision.strip() != current_revision:
                    return jsonify({
                        'success': False,
                        'code': 'stale_config',
                        'error': ('Настройки пула уже изменились в другой вкладке. '
                                  'Данные перезагружены — повторите действие.'),
                        'revision': current_revision,
                    }), 409
            known_vanilla = set(ROULETTE_VANILLA_MODELS)
            known_mods = {m['id'] for m in mod_vehicles}

            if 'enabled_vanilla' in data:
                enabled_vanilla, dropped_vanilla = _sanitize_id_list(
                    data.get('enabled_vanilla'), known_vanilla)
                if enabled_vanilla is None:
                    return jsonify({
                        'success': False,
                        'error': 'enabled_vanilla должен быть списком известных моделей.'
                    }), 400
            else:
                enabled_vanilla = list(current_cfg.get('enabled_vanilla') or [])
                dropped_vanilla = []
            if 'enabled_mods' in data:
                enabled_mods, dropped_mods = _sanitize_id_list(
                    data.get('enabled_mods'), known_mods)
                if enabled_mods is None:
                    return jsonify({
                        'success': False,
                        'error': 'enabled_mods должен быть списком известных модов.'
                    }), 400
            else:
                enabled_mods = list(current_cfg.get('enabled_mods') or [])
                dropped_mods = []

            if 'vehicle_classes' in data:
                vehicle_classes = _sanitize_vehicle_classes(data.get('vehicle_classes'))
            else:
                vehicle_classes = list(
                    current_cfg.get('vehicle_classes') or EVENTS_CLASS_KEYS)
            if 'transmissions' in data:
                transmissions = _sanitize_transmissions(data.get('transmissions'))
            else:
                transmissions = list(
                    current_cfg.get('transmissions') or EVENTS_TRANSMISSION_KEYS)
            if not vehicle_classes:
                return jsonify({
                    'success': False,
                    'error': 'Выберите хотя бы один класс машин — иначе пул будет пуст.'
                }), 400
            if not transmissions:
                return jsonify({
                    'success': False,
                    'error': 'Выберите хотя бы один тип коробки передач — иначе пул будет пуст.'
                }), 400

            if 'min_power_hp' in data:
                min_power_hp = _sanitize_power_limit(data.get('min_power_hp'))
            else:
                min_power_hp = current_cfg.get('min_power_hp', 0)
            if 'max_power_hp' in data:
                max_power_hp = _sanitize_power_limit(data.get('max_power_hp'))
            else:
                max_power_hp = current_cfg.get('max_power_hp', 0)
            if max_power_hp > 0 and min_power_hp > max_power_hp:
                return jsonify({
                    'success': False,
                    'error': 'Минимум мощности больше максимума — сохранение отменено.'
                }), 400

            allow_empty = _dep._as_bool(data.get('allow_empty'), False)
            warnings = []
            if dropped_vanilla or dropped_mods:
                warnings.append(
                    'Неизвестные машины исключены из пула: '
                    + str(len(dropped_vanilla) + len(dropped_mods)) + '.')
            if not enabled_vanilla and not enabled_mods and not allow_empty:
                return jsonify({
                    'success': False,
                    'error': 'Не выбрано ни одной машины. Отметьте машины и сохраните пул.'
                }), 400

            # Missing keys keep the current value: partial saves from an old
            # client or a background tab must not reset unrelated settings.
            def current(key, default=None):
                return data.get(key, current_cfg.get(key, default))

            # repair_mode is the single source of truth: the legacy
            # allow_repair flag in the request is ignored.
            repair_mode = _dep._safe_choice(
                data.get('repair_mode'), current_cfg.get('repair_mode', 'disq'),
                EVENTS_REPAIR_MODES)
            race_format = _dep._safe_choice(
                data.get('race_format'), current_cfg.get('race_format', 'sprint'),
                EVENTS_RACE_FORMATS)
            powerup_mode = _dep._safe_choice(
                data.get('powerup_mode'), current_cfg.get('powerup_mode', 'arcade'),
                EVENTS_POWERUP_MODES)
            if ('powerup_mode' not in data and 'powerups_enabled' in data
                    and not _dep._as_bool(data.get('powerups_enabled'), True)):
                powerup_mode = 'off'
            cfg = {
                'enabled_vanilla': enabled_vanilla,
                'enabled_mods': enabled_mods,
                'vanilla_catalog_version': EVENTS_VANILLA_CATALOG_VERSION,
                'vehicle_classes': vehicle_classes,
                'transmissions': transmissions,
                'min_power_hp': min_power_hp,
                'max_power_hp': max_power_hp,
                'allow_repair': repair_mode == 'allow',
                # Always-on compatibility field: the panel no longer lets the
                # operator disable the shared random start.
                'random_start': True,
                'bomzh_filter': _dep._as_bool(
                    data.get('bomzh_filter'), current_cfg.get('bomzh_filter', True)),
                'collision_mode': _dep._safe_choice(
                    data.get('collision_mode'),
                    current_cfg.get('collision_mode', 'off'),
                    EVENTS_COLLISION_MODES),
                'collision_both': _dep._as_bool(
                    data.get('collision_both'), current_cfg.get('collision_both', True)),
                'cut_mode': _sanitize_fairness_mode(current('cut_mode', 'penalty')),
                'cut_penalty_sec': _sanitize_cut_penalty(current('cut_penalty_sec')),
                'cut_limit': _sanitize_cut_limit(current('cut_limit')),
                'drag_mode': _sanitize_fairness_mode(current('drag_mode', 'penalty')),
                'drag_penalty_sec': _sanitize_drag_penalty(current('drag_penalty_sec')),
                'drag_limit': _sanitize_drag_limit(current('drag_limit')),
                'ring_laps': _sanitize_ring_laps(current('ring_laps')),
                'reset_limit': _sanitize_reset_limit(
                    current('reset_limit', 2)),
                'countdown_sec': _dep._safe_int(
                    current('countdown_sec', 10),
                    current_cfg.get('countdown_sec', 10), 3, 30),
                'finish_timeout_sec': _dep._safe_int(
                    current('finish_timeout_sec', 45),
                    current_cfg.get('finish_timeout_sec', 45), 30, 120),
                'powerups_enabled': powerup_mode != 'off',
                'powerup_mode': powerup_mode,
                'dnf_broken': _dep._as_bool(
                    data.get('dnf_broken'), current_cfg.get('dnf_broken', True)),
                'free_mech_repair': _sanitize_free_mech_repair(
                    current('free_mech_repair', True)),
                'auto_dnf_delay': _sanitize_auto_dnf_delay(
                    current('auto_dnf_delay', EVENTS_AUTO_DNF_DELAY_DEFAULT)),
                'checkpoints_enabled': _dep._as_bool(
                    data.get('checkpoints_enabled'),
                    current_cfg.get('checkpoints_enabled', False)),
                'ready_check_enabled': _dep._as_bool(
                    data.get('ready_check_enabled'),
                    current_cfg.get('ready_check_enabled', False)),
                'balance_enabled': _dep._as_bool(
                    data.get('balance_enabled'),
                    current_cfg.get('balance_enabled', True)),
                'sabotage_target': _sanitize_sabotage_target(
                    current('sabotage_target', 'top_self')),
                'repair_mode': repair_mode,
                'race_format': race_format,
                'finish_radius': _dep._safe_int(
                    current('finish_radius', 15),
                    current_cfg.get('finish_radius', 15), 5, 150),
                'winter_tires_mode': _sanitize_winter_tires_mode(
                    current('winter_tires_mode')),
                'winter_maps': _sanitize_winter_maps(
                    current('winter_maps')),
                'tracks_mode': _sanitize_tracks_mode(
                    current('tracks_mode', EVENTS_TRACKS_MODE_DEFAULT)),
                'tracks_max': _sanitize_tracks_max(
                    current('tracks_max', EVENTS_TRACKS_MAX_DEFAULT)),
                'tracks_dedupe': _sanitize_tracks_dedupe(
                    current('tracks_dedupe', EVENTS_TRACKS_DEDUPE_DEFAULT)),
                'car_pick_mode': _sanitize_car_pick_mode(
                    current('car_pick_mode', EVENTS_CAR_PICK_MODE_DEFAULT)),
                'language': _sanitize_language(current('language')),
            }
            if repair_mode == 'checkpoint':
                # Rollback needs checkpoints; enable them together with the mode.
                cfg['checkpoints_enabled'] = True
            if race_format == 'ring':
                # Ring laps are counted through checkpoints around the loop.
                cfg['checkpoints_enabled'] = True

            # Build before persisting: a config that cannot produce a pool is
            # rejected instead of leaving a broken active_pool.txt behind.
            try:
                pool_lines, pool_stats = _dep.build_active_pool_entries(cfg, mod_vehicles)
            except Exception:
                _dep.app.logger.exception('Failed to build active pool')
                return jsonify({
                    'success': False,
                    'error': 'Не удалось собрать пул машин — настройки не сохранены.'
                }), 400

            if int(pool_stats.get('active_count') or 0) <= 0 and not allow_empty:
                return jsonify({
                    'success': False,
                    'error': ('После фильтров в пуле не осталось машин. '
                              'Ослабьте фильтры или выберите машины.'),
                    'pool_stats': pool_stats,
                }), 400

            try:
                _dep._atomic_write_json(_dep.EVENTS_POOL_CFG_PATH, _persistable_events_pool_config(cfg))
                _dep.write_active_pool_lines(pool_lines)
                # settings.txt is authoritative and is written before the mod
                # command below, so it survives a lost SET_LANGUAGE.
                _dep.write_events_settings_file(cfg)
                _dep.write_vehicle_classes()
            except Exception:
                _dep.app.logger.exception('Failed to persist events pool config')
                return jsonify({
                    'success': False,
                    'error': 'Не удалось сохранить настройки пула на диск.'
                }), 500

            _dep.invalidate_events_pool_cache()
            try:
                _dep._track_publish_context(force=True)
            except Exception:
                _dep.app.logger.warning('track projection refresh after pool save failed',
                                   exc_info=True)
            language_cmd = _events_language_command(cfg, previous_language)
            _dep.send_events_cmd(f"SET_REPAIR|{'1' if cfg['allow_repair'] else '0'}")
            _dep.send_events_cmd("SET_RANDOM_START|1")
            _dep.send_events_cmd(f"SET_BOMZH_FILTER|{'1' if cfg['bomzh_filter'] else '0'}")
            _dep.send_events_cmd(f"SET_COLLISION_MODE|{cfg['collision_mode']}")
            _dep.send_events_cmd(f"SET_COLLISION_BOTH|{'1' if cfg['collision_both'] else '0'}")
            _dep.send_events_cmd(f"SET_RESET_LIMIT|{cfg['reset_limit']}")
            _dep.send_events_cmd(f"SET_COUNTDOWN|{cfg['countdown_sec']}")
            _dep.send_events_cmd(f"SET_CAR_PICK_MODE|{cfg['car_pick_mode']}")
            _dep.send_events_cmd(f"SET_FINISH_TIMEOUT|{cfg['finish_timeout_sec']}")
            _dep.send_events_cmd(f"SET_POWERUP_MODE|{cfg['powerup_mode']}")
            _dep.send_events_cmd(f"SET_REPAIR_MODE|{cfg['repair_mode']}")
            _dep.send_events_cmd(f"SET_RACE_FORMAT|{cfg['race_format']}")
            _dep.send_events_cmd(f"SET_RING_LAPS|{cfg['ring_laps']}")
            _dep.send_events_cmd(f"SET_DNF_BROKEN|{'1' if cfg['dnf_broken'] else '0'}")
            _dep.send_events_cmd(f"SET_FREE_MECH_REPAIR|{'1' if cfg['free_mech_repair'] else '0'}")
            _dep.send_events_cmd(f"SET_AUTO_DNF_DELAY|{cfg['auto_dnf_delay']}")
            _dep.send_events_cmd(f"SET_CHECKPOINTS|{'1' if cfg['checkpoints_enabled'] else '0'}")
            _dep.send_events_cmd(f"SET_READY_CHECK|{'1' if cfg['ready_check_enabled'] else '0'}")
            _dep.send_events_cmd(f"SET_BALANCE|{'1' if cfg['balance_enabled'] else '0'}")
            _dep.send_events_cmd(f"SET_SABOTAGE_TARGET|{cfg['sabotage_target']}")
            try:
                _dep.send_events_cmd(f"SET_CUT_MODE|{cfg['cut_mode']}")
                _dep.send_events_cmd(f"SET_CUT_PENALTY|{cfg['cut_penalty_sec']}")
                _dep.send_events_cmd(f"SET_CUT_LIMIT|{cfg['cut_limit']}")
                _dep.send_events_cmd(f"SET_DRAG_MODE|{cfg['drag_mode']}")
                _dep.send_events_cmd(f"SET_DRAG_PENALTY|{cfg['drag_penalty_sec']}")
                _dep.send_events_cmd(f"SET_DRAG_LIMIT|{cfg['drag_limit']}")
            except Exception:
                _dep.app.logger.exception('Failed to queue fairness settings after pool save')
            try:
                winter_active = _events_winter_tires_enabled(cfg)
                _dep.send_events_cmd(f"SET_WINTER_TIRES|{'1' if winter_active else '0'}")
            except Exception:
                _dep.app.logger.exception('Failed to queue SET_WINTER_TIRES after pool save')
                winter_active = _events_winter_tires_enabled(cfg)
            if language_cmd:
                _dep.send_events_cmd(language_cmd)
        return jsonify({
            'success': True,
            'active_count': pool_stats['active_count'],
            'pool_stats': pool_stats,
            'reset_limit': cfg['reset_limit'],
            'config': cfg,
            'revision': _events_pool_revision(cfg),
            'warnings': warnings,
            'current_map': _dep._events_current_map_path(),
            'winter_tires_active': winter_active,
        })

def _read_events_state():
    if not os.path.exists(_dep.EVENTS_STATE_PATH):
        return {}
    try:
        with open(_dep.EVENTS_STATE_PATH, 'r', encoding='utf-8') as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def _int_action_param(data, key, default, minimum=None, maximum=None):
    try:
        value = int(float(data.get(key, default)))
    except (TypeError, ValueError, OverflowError):
        return None
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _choice_action_param(data, key, default, allowed):
    value = data.get(key, default)
    return value if value in allowed else default


def _events_server_running():
    """True when the server process is running (unknown counts as running)."""
    getter = getattr(_dep, 'get_server_process', None)
    if not callable(getter):
        return True
    try:
        info = getter()
    except Exception:
        return False
    if isinstance(info, dict):
        return bool(info.get('running'))
    return bool(info)


def _server_down_response():
    return jsonify({
        'success': False,
        'error': 'Сервер остановлен — команда не поставлена в очередь',
        'code': 'server_down',
    }), 409


def _queue_events_command(cmd, **extra):
    """Append a command for the plugin to pick up; never claim execution."""
    plugin_main = os.path.join(_dep.SERVER_MODS_DIR, 'KunetskaEvents', 'main.lua')
    if not os.path.isfile(plugin_main):
        return jsonify({
            'success': False,
            'error': 'Серверный мод KunetskaEvents не установлен — команда не будет выполнена',
            'code': 'mod_missing'
        }), 409
    if not _events_server_running():
        return _server_down_response()
    try:
        _dep.send_events_cmd(cmd)
    except Exception:
        _dep.app.logger.exception('Failed to queue events command')
        return jsonify({'success': False, 'error': 'Failed to queue command'}), 500
    payload = {'success': True, 'queued': True, 'command': cmd}
    payload.update(extra)
    return jsonify(payload)


def _events_bad_param_response(name):
    return jsonify({'success': False, 'error': f'Invalid {name}'}), 400


@app.route('/api/events/action', methods=['POST'])
def api_events_action():
    data, error = _dep._request_json_dict()
    if error:
        return error
    action = data.get('action', '')
    if not isinstance(action, str) or not action:
        return jsonify({'success': False, 'error': 'Action required'}), 400

    if action == 'start_auto':
        # Auto mode lets the plugin pick race/derby and its own random finish,
        # so a pre-set finish point is not required here.
        cfg, mod_vehicles = _dep.load_events_pool_config()
        _dep.write_active_pool_file(cfg, mod_vehicles)
        rep = '1' if cfg['allow_repair'] else '0'
        rad = _int_action_param(data, 'radius', cfg['finish_radius'], 1, 1000)
        if rad is None:
            return _events_bad_param_response('radius')
        selection_error = _dep.queue_race_selection(data)
        if selection_error:
            return jsonify({'success': False, 'error': selection_error}), 409
        return _dep._queue_events_command(f"START_AUTO|{rep}|{rad}|1")

    if action == 'start_race':
        cfg, mod_vehicles = _dep.load_events_pool_config()
        _dep.write_active_pool_file(cfg, mod_vehicles)
        rep = '1' if cfg['allow_repair'] else '0'
        rad = _int_action_param(data, 'radius', cfg['finish_radius'], 1, 1000)
        if rad is None:
            return _events_bad_param_response('radius')
        selection_error = _dep.queue_race_selection(data)
        if selection_error:
            return jsonify({'success': False, 'error': selection_error}), 409
        race_format = cfg.get('race_format') or 'sprint'
        # Drag and rally pick their own finish/road. Every other format gets a
        # fresh random finish on a straight road; the server then picks the
        # random start (or starts a ring from the finish line).
        if race_format in ('drag', 'rally'):
            return _dep._queue_events_command(f"START_RACE|{rep}|{rad}|1")
        mode = _choice_action_param(data, 'mode', 'auto', ('auto', 'road', 'poi'))
        mn = _int_action_param(data, 'min_dist', 700, 10, 50000)
        mx = _int_action_param(data, 'max_dist', 3200, 10, 50000)
        if None in (mn, mx):
            return _events_bad_param_response('distance')
        # The format always travels before rs.
        return _dep._queue_events_command(
            f"START_RANDOM_RACE|{rep}|{rad}|{mode}|{mn}|{mx}|{race_format}|1")

    if action == 'roll_car':
        cfg, mod_vehicles = _dep.load_events_pool_config()
        _dep.write_active_pool_file(cfg, mod_vehicles)
        return _dep._queue_events_command("ROLL_CAR")

    if action == 'stop_race':
        return _dep._queue_events_command("STOP_RACE")

    if action == 'dnf_player':
        pid = _int_action_param(data, 'pid', -1)
        if pid is None or pid < 0:
            return _events_bad_param_response('player id')
        return _dep._queue_events_command(f"DNF_PLAYER|{pid}")

    return jsonify({'success': False, 'error': 'Unknown action'}), 400

@app.route('/api/telemetry/stats')
def api_telemetry_stats():
    data = {'stats': [], 'feed': []}
    if os.path.exists(_dep.TELEMETRY_STATS_PATH):
        try:
            with open(_dep.TELEMETRY_STATS_PATH, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception:
            pass
    return jsonify(data)

@app.route('/api/telemetry/action', methods=['POST'])
def api_telemetry_action():
    data, error = _dep._request_json_dict()
    if error:
        return error
    action = data.get('action', '')
    if action == 'reset_stats':
        _dep.send_events_cmd("RESET_STATS")
        return jsonify({'success': True})
    return jsonify({'error': 'Unknown action'}), 400

# Race presets reuse the normal pool save route. Calling it inside a short
# request context keeps validation, persistence, and command dispatch in one
# place rather than maintaining a second settings path.
def _call_events_route_for_preset(endpoint, payload):
    with _dep.app.test_request_context('/api/events/pool', method='POST', json=payload):
        response = _dep.app.make_response(endpoint())
        return response.get_json(silent=True) or {}, response.status_code


def apply_race_preset_config(config):
    current, vehicles = _dep.load_events_pool_config()
    current = dict(current)
    if isinstance(config, dict):
        # Global race settings are never part of a race config: applying a
        # config (apply/start/proposal/calendar) must leave them untouched even
        # if an old snapshot still carries one of these keys.
        blocked = {
            'countdown_sec', 'ready_check_enabled', 'language',
            'winter_tires_mode', 'winter_maps',
            'tracks_mode', 'tracks_max', 'tracks_dedupe',
            'car_pick_mode',
        }
        current.update({key: value for key, value in config.items()
                        if key not in blocked})
    # A race config carries only rules and pool characteristics.  The specific
    # vehicle selection (enabled_vanilla/enabled_mods) is a global pool setting:
    # applying a config keeps the operator's checked cars and only applies the
    # class/transmission/power/beater filters on top of that selected pool.
    return _call_events_route_for_preset(api_events_pool, current)


def start_race_event_action(action):
    """Queue a selected event through the existing action endpoint helper."""
    with _dep.app.test_request_context('/api/events/action', method='POST', json={'action': action}):
        response = _dep.app.make_response(api_events_action())
        return response.get_json(silent=True) or {}, response.status_code


def announce_calendar_event(event):
    title = re.sub(r'[\x00-\x1f\x7f|]', ' ', str(event.get('title') or 'Ивент'))
    title = re.sub(r'\s{2,}', ' ', title).strip()[:120]
    if event.get('kind') == 'race':
        start = 'Авто-старт при двух и более игроках.' if event.get('auto_start') else 'Старт даст организатор.'
        message = f'Запланирован заезд «{title}». {start}'
    else:
        message = 'Ивент «%s» начинается сейчас.' % title
    if not _dep.send_screen_command('say ' + message):
        raise OSError('Could not queue calendar announcement')


def register(flask_app, deps):
    global _dep
    _dep = deps
    for rule, options, view in app.rules:
        flask_app.add_url_rule(rule, endpoint=view.__name__, view_func=view, **options)
