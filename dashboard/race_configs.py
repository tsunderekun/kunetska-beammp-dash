"""Unified race configs: read-only built-in configs and user presets.

A race config stores only rules and vehicle-pool characteristics.  Model lists
(``enabled_mods``/``enabled_vanilla``) were removed: applying a config always
enables every available vehicle and lets the class/transmission/power filters
pick the pool.
"""
import copy
import json
import os
import secrets
import sqlite3

RACE_FORMATS = ('sprint', 'drag', 'rally', 'ring', 'derby', 'heat_final')
VEHICLE_CLASS_KEYS = ('passenger', 'pickup_van', 'truck', 'bus', 'offroad', 'other')
VEHICLE_CLASS_LABELS = {
    'passenger': 'Легковые',
    'pickup_van': 'Пикапы/фургоны',
    'truck': 'Грузовики',
    'bus': 'Автобусы',
    'offroad': 'Внедорожники',
    'other': 'Прочее',
}
VEHICLE_CLASS_LABELS_EN = {
    'passenger': 'Passenger',
    'pickup_van': 'Pickup/Van',
    'truck': 'Trucks',
    'bus': 'Buses',
    'offroad': 'Offroad',
    'other': 'Other',
}
TRANSMISSION_KEYS = ('automatic', 'manual', 'cvt', 'dct', 'sequential', 'other')
REPAIR_MODES = ('allow', 'penalty', 'freeze5', 'checkpoint', 'disq')
COLLISION_MODES = ('off', 'penalty', 'freeze', 'disq')
POWERUP_MODES = ('off', 'arcade', 'hardcore', 'mixed', 'mystery', 'abilities')
AUTO_DNF_DELAYS = ('0', '5', '10', '15', 'off')
SABOTAGE_TARGETS = ('random', 'top_self')
FAIRNESS_MODES = ('off', 'penalty', 'disq')
RESET_LIMITS = (0, 1, 2, 3, 5)

RACE_PRESET_ORDER = (
    'race_format', 'checkpoints_enabled', 'repair_mode', 'collision_mode',
    'collision_both', 'dnf_broken', 'free_mech_repair', 'auto_dnf_delay',
    'balance_enabled', 'powerup_mode',
    'ready_check_enabled',
    'cut_mode', 'cut_penalty_sec', 'cut_limit',
    'drag_mode', 'drag_penalty_sec', 'drag_limit', 'ring_laps',
    'reset_limit',
    'finish_timeout_sec', 'countdown_sec', 'finish_radius', 'random_start',
    'bomzh_filter', 'sabotage_target',
    'vehicle_classes', 'transmissions', 'min_power_hp', 'max_power_hp',
)
RACE_PRESET_FIELDS = frozenset(RACE_PRESET_ORDER)
LEGACY_PRESET_FIELDS = ('enabled_mods', 'enabled_vanilla')

FORMAT_NAMES = {
    'sprint': ('Спринт', 'Sprint'),
    'rally': ('Ралли', 'Rally'),
    'ring': ('Кольцо', 'Ring'),
    'drag': ('Драг', 'Drag'),
    'derby': ('Дерби', 'Derby'),
    'heat_final': ('Хит + финал', 'Heat + final'),
}

_POWERUP_NAMES_RU = {
    'off': 'без сфер', 'arcade': 'аркада', 'hardcore': 'хардкор',
    'mixed': 'микс', 'mystery': '???', 'abilities': 'способности',
}
_POWERUP_NAMES_EN = {
    'off': 'no powerups', 'arcade': 'arcade', 'hardcore': 'hardcore',
    'mixed': 'mixed', 'mystery': '???', 'abilities': 'abilities',
}
_REPAIR_NAMES_RU = {
    'allow': 'ремонт разрешён', 'penalty': 'ремонт +штраф',
    'freeze5': 'ремонт +5 с', 'checkpoint': 'ремонт с чекпоинта',
    'disq': 'ремонт запрещён',
}
_REPAIR_NAMES_EN = {
    'allow': 'repair allowed', 'penalty': 'repair penalty',
    'freeze5': 'repair 5s freeze', 'checkpoint': 'repair to checkpoint',
    'disq': 'repair disabled',
}

_COMMON = {
    'random_start': True,
    'sabotage_target': 'top_self',
    'transmissions': list(TRANSMISSION_KEYS),
    'cut_mode': 'penalty',
    'cut_penalty_sec': 10,
    'cut_limit': 3,
    'drag_mode': 'penalty',
    'drag_penalty_sec': 20,
    'drag_limit': 3,
    'ring_laps': 3,
}


def _builtin(identifier, name, name_en, **fields):
    config = dict(_COMMON)
    config.update(copy.deepcopy(fields))
    return {
        'id': 'builtin:' + identifier,
        'name': name,
        'name_en': name_en,
        'config': config,
        'builtin': True,
        'created_by': 'system',
        'updated_by': 'system',
        'updated_at': 0,
    }


BUILTIN_PRESETS = [
    _builtin(
        'sprint', 'Спринт', 'Sprint',
        race_format='sprint', checkpoints_enabled=False, repair_mode='disq',
        collision_mode='off', collision_both=True, dnf_broken=True,
        free_mech_repair=True, auto_dnf_delay='10', balance_enabled=True,
        powerup_mode='arcade', ready_check_enabled=False,
        reset_limit=2, finish_timeout_sec=45, countdown_sec=10,
        finish_radius=15, bomzh_filter=False,
        vehicle_classes=['passenger', 'pickup_van'],
        min_power_hp=200, max_power_hp=500,
    ),
    _builtin(
        'rally', 'Ралли', 'Rally',
        race_format='rally', checkpoints_enabled=True, repair_mode='checkpoint',
        ready_check_enabled=True, reset_limit=2, collision_mode='off',
        collision_both=True, powerup_mode='arcade', finish_timeout_sec=60,
        countdown_sec=10, finish_radius=15, balance_enabled=True,
        dnf_broken=True, free_mech_repair=True, auto_dnf_delay='10',
        bomzh_filter=False,
        vehicle_classes=['passenger', 'pickup_van', 'offroad'],
        min_power_hp=100, max_power_hp=300,
    ),
    _builtin(
        'ring', 'Кольцо', 'Ring',
        race_format='ring', checkpoints_enabled=True, ring_laps=3,
        repair_mode='checkpoint', ready_check_enabled=True, reset_limit=2,
        collision_mode='off', collision_both=True, powerup_mode='arcade',
        finish_timeout_sec=60, countdown_sec=10, finish_radius=15,
        balance_enabled=True, dnf_broken=True, free_mech_repair=True,
        auto_dnf_delay='10', bomzh_filter=False,
        vehicle_classes=['passenger', 'pickup_van'],
        min_power_hp=200, max_power_hp=500,
    ),
    _builtin(
        'drag', 'Драг', 'Drag',
        race_format='drag', checkpoints_enabled=False, repair_mode='disq',
        ready_check_enabled=True, reset_limit=1, collision_mode='off',
        collision_both=True, powerup_mode='off', finish_timeout_sec=60,
        countdown_sec=10, finish_radius=15, balance_enabled=False,
        dnf_broken=True, free_mech_repair=True, auto_dnf_delay='10',
        bomzh_filter=False,
        vehicle_classes=['passenger', 'pickup_van'],
        min_power_hp=500, max_power_hp=900,
    ),
    _builtin(
        'derby', 'Дерби', 'Derby',
        race_format='derby', checkpoints_enabled=False, repair_mode='allow',
        ready_check_enabled=True, reset_limit=2, collision_mode='off',
        collision_both=True, powerup_mode='arcade', finish_timeout_sec=120,
        countdown_sec=10, finish_radius=15, balance_enabled=True,
        dnf_broken=True, free_mech_repair=True, auto_dnf_delay='10',
        bomzh_filter=True,
        vehicle_classes=['passenger', 'pickup_van', 'truck', 'offroad', 'other'],
        min_power_hp=100, max_power_hp=500,
    ),
    _builtin(
        'heat_final', 'Хит + финал', 'Heat + final',
        race_format='heat_final', checkpoints_enabled=True,
        repair_mode='penalty', ready_check_enabled=True, reset_limit=2,
        collision_mode='off', collision_both=True, powerup_mode='arcade',
        finish_timeout_sec=60, countdown_sec=10, finish_radius=15,
        balance_enabled=True, dnf_broken=True, free_mech_repair=True,
        auto_dnf_delay='10', bomzh_filter=False,
        vehicle_classes=['passenger', 'pickup_van'],
        min_power_hp=200, max_power_hp=500,
    ),
    _builtin(
        'abilities', 'Способности', 'Abilities',
        race_format='sprint', powerup_mode='abilities',
        checkpoints_enabled=False, repair_mode='disq',
        ready_check_enabled=False, reset_limit=2, collision_mode='off',
        collision_both=True, finish_timeout_sec=45, countdown_sec=10,
        finish_radius=15, balance_enabled=True, dnf_broken=True,
        free_mech_repair=True, auto_dnf_delay='10', bomzh_filter=False,
        vehicle_classes=['passenger', 'pickup_van'],
        min_power_hp=200, max_power_hp=500,
    ),
]
BUILTIN_BY_ID = {item['id']: item for item in BUILTIN_PRESETS}


def clean_legacy_config(config):
    """Copy a config dict without removed model-list fields."""
    if not isinstance(config, dict):
        return config
    return {key: copy.deepcopy(value) for key, value in config.items()
            if key not in LEGACY_PRESET_FIELDS}


def validate_preset_name(name):
    if (not isinstance(name, str) or not name.strip() or len(name.strip()) > 80
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)):
        raise ValueError('A preset name of 1–80 characters is required')
    return name.strip()


def _require_int(config, key, low=None, high=None):
    value = config[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f'{key} must be an integer')
    if low is not None and high is not None and not low <= value <= high:
        raise ValueError(f'{key} must be an integer between {low} and {high}')
    return value


def normalize_config(config):
    """Validate and sanitize a (possibly partial) race config.

    Raises ``ValueError`` on unknown fields or invalid values.  Missing fields
    are allowed so legacy partial configs keep working; fixed pools are built
    from whatever fields are present on top of the current pool settings.
    """
    if not isinstance(config, dict) or not config:
        raise ValueError('A config object is required')
    unknown = set(config) - RACE_PRESET_FIELDS
    if unknown:
        raise ValueError('Unsupported preset config field: ' + ', '.join(sorted(unknown)))
    clean = {}
    for key in RACE_PRESET_ORDER:
        if key not in config:
            continue
        value = config[key]
        if key == 'race_format':
            if not isinstance(value, str) or value not in RACE_FORMATS:
                raise ValueError('race_format must be one of: ' + ', '.join(RACE_FORMATS))
            clean[key] = value
        elif key == 'reset_limit':
            if isinstance(value, bool):
                value = 2
            elif isinstance(value, float) and value.is_integer():
                value = int(value)
            if not isinstance(value, int) or value not in RESET_LIMITS:
                value = 2
            clean[key] = value
        elif key in ('cut_mode', 'drag_mode'):
            if not isinstance(value, str) or value not in FAIRNESS_MODES:
                raise ValueError(f'{key} must be one of: off, penalty, disq')
            clean[key] = value
        elif key in ('repair_mode',):
            if not isinstance(value, str) or value not in REPAIR_MODES:
                raise ValueError('repair_mode must be one of: ' + ', '.join(REPAIR_MODES))
            clean[key] = value
        elif key == 'collision_mode':
            if not isinstance(value, str) or value not in COLLISION_MODES:
                raise ValueError('collision_mode must be one of: ' + ', '.join(COLLISION_MODES))
            clean[key] = value
        elif key == 'powerup_mode':
            if not isinstance(value, str) or value not in POWERUP_MODES:
                raise ValueError('powerup_mode must be one of: ' + ', '.join(POWERUP_MODES))
            clean[key] = value
        elif key == 'sabotage_target':
            if not isinstance(value, str) or value not in SABOTAGE_TARGETS:
                raise ValueError('sabotage_target must be one of: ' + ', '.join(SABOTAGE_TARGETS))
            clean[key] = value
        elif key in ('cut_penalty_sec', 'drag_penalty_sec', 'cut_limit',
                     'drag_limit', 'ring_laps'):
            ranges = {
                'cut_penalty_sec': (5, 60),
                'drag_penalty_sec': (5, 120),
                'cut_limit': (0, 10),
                'drag_limit': (0, 10),
                'ring_laps': (2, 5),
            }
            low, high = ranges[key]
            clean[key] = _require_int(config, key, low, high)
        elif key in ('vehicle_classes', 'transmissions'):
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                raise ValueError(f'{key} must be a list of strings')
            allowed = VEHICLE_CLASS_KEYS if key == 'vehicle_classes' else TRANSMISSION_KEYS
            seen = []
            for item in value:
                item = item.strip()
                if item in allowed and item not in seen:
                    seen.append(item)
            if not seen:
                raise ValueError(f'{key} must not be empty')
            clean[key] = seen
        elif key in ('checkpoints_enabled', 'collision_both', 'dnf_broken',
                     'balance_enabled', 'random_start', 'bomzh_filter',
                     'ready_check_enabled', 'free_mech_repair'):
            if not isinstance(value, bool):
                raise ValueError(f'{key} must be boolean')
            clean[key] = value
        elif key == 'auto_dnf_delay':
            if not isinstance(value, str) or value not in AUTO_DNF_DELAYS:
                raise ValueError('auto_dnf_delay must be one of: 0, 5, 10, 15, off')
            clean[key] = value
        elif key in ('finish_timeout_sec', 'countdown_sec', 'finish_radius'):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f'{key} must be an integer')
            clean[key] = value
        elif key in ('min_power_hp', 'max_power_hp'):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f'{key} must be a non-negative integer')
            clean[key] = value
    if ('min_power_hp' in clean and 'max_power_hp' in clean
            and clean['max_power_hp'] > 0
            and clean['min_power_hp'] > clean['max_power_hp']):
        raise ValueError('min_power_hp must not exceed max_power_hp')
    return clean


def stored_config(raw):
    """Parse a stored JSON config, dropping removed legacy model lists."""
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return {}
    else:
        value = raw
    if not isinstance(value, dict):
        return {}
    return clean_legacy_config(value)


def _format_name(config, lang):
    fmt = config.get('race_format', 'sprint')
    names = FORMAT_NAMES.get(fmt, FORMAT_NAMES['sprint'])
    return names[0] if lang == 'ru' else names[1]


def config_summary(config, lang='ru'):
    """Short human-readable rule/format/vehicle summary for cards and HUD."""
    if not isinstance(config, dict):
        config = {}
    fmt = config.get('race_format', 'sprint')
    if fmt not in FORMAT_NAMES:
        fmt = 'sprint'
    parts = [_format_name(config, lang)]
    powerup = config.get('powerup_mode', 'arcade')
    parts.append((_POWERUP_NAMES_RU if lang == 'ru' else _POWERUP_NAMES_EN).get(
        powerup, powerup))
    checkpoints = config.get('checkpoints_enabled', False)
    parts.append(('чекпоинты вкл' if checkpoints else 'чекпоинты выкл') if lang == 'ru'
                 else ('checkpoints on' if checkpoints else 'checkpoints off'))
    repair = config.get('repair_mode', 'disq')
    parts.append((_REPAIR_NAMES_RU if lang == 'ru' else _REPAIR_NAMES_EN).get(
        repair, repair))
    resets = config.get('reset_limit', 2)
    parts.append(f'ресеты {resets}' if lang == 'ru' else f'resets {resets}')
    if fmt == 'ring':
        laps = config.get('ring_laps', 3)
        parts.append(f'{laps} кр.' if lang == 'ru' else f'{laps} laps')
    cut_mode = config.get('cut_mode', 'penalty')
    if cut_mode != 'off':
        cut_sec = config.get('cut_penalty_sec', 10)
        cut_limit = config.get('cut_limit', 3)
        parts.append(f'срезы +{cut_sec}с/{cut_limit}' if lang == 'ru'
                     else f'cuts +{cut_sec}s/{cut_limit}')
    drag_mode = config.get('drag_mode', 'penalty')
    if drag_mode != 'off':
        drag_sec = config.get('drag_penalty_sec', 20)
        parts.append(f'драг +{drag_sec}с' if lang == 'ru' else f'drag +{drag_sec}s')
    classes = config.get('vehicle_classes')
    if isinstance(classes, list) and classes:
        labels = VEHICLE_CLASS_LABELS if lang == 'ru' else VEHICLE_CLASS_LABELS_EN
        parts.append(('машины: ' if lang == 'ru' else 'cars: ')
                     + ', '.join(labels.get(c, c) for c in classes))
    lo = config.get('min_power_hp', 0)
    hi = config.get('max_power_hp', 0)
    if isinstance(lo, int) and isinstance(hi, int):
        if lo and hi:
            parts.append(f'{lo}–{hi} ' + ('л.с.' if lang == 'ru' else 'hp'))
        elif hi:
            parts.append(('до ' if lang == 'ru' else 'up to ') + f'{hi} '
                         + ('л.с.' if lang == 'ru' else 'hp'))
        elif lo:
            parts.append(('от ' if lang == 'ru' else 'from ') + f'{lo} '
                         + ('л.с.' if lang == 'ru' else 'hp'))
    return ' · '.join(parts)


def config_summaries(config):
    return config_summary(config, 'ru'), config_summary(config, 'en')


def builtin_presets():
    items = []
    for item in BUILTIN_PRESETS:
        entry = copy.deepcopy(item)
        entry['summary'], entry['summary_en'] = config_summaries(entry['config'])
        items.append(entry)
    return items


def builtin_names_lower():
    names = set()
    for item in BUILTIN_PRESETS:
        names.add(item['name'].strip().casefold())
        names.add(item['name_en'].strip().casefold())
    return names


def _public_record(record):
    summary, summary_en = config_summaries(record['config'])
    record.setdefault('name_en', record['name'])
    record.setdefault('summary', summary)
    record.setdefault('summary_en', summary_en)
    return record


def _resolve_user(db_path, preset_id):
    try:
        conn = sqlite3.connect(db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                'SELECT id,name,config,created_by,updated_by,updated_at '
                'FROM race_presets WHERE id=?', (preset_id,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None, 'config_missing'
    if row is None:
        return None, 'config_missing'
    raw = stored_config(row['config'])
    try:
        clean = normalize_config(raw)
    except ValueError:
        return None, 'invalid_config'
    record = {
        'id': int(row['id']),
        'name': row['name'],
        'name_en': row['name'],
        'config': clean,
        'builtin': False,
        'created_by': row['created_by'],
        'updated_by': row['updated_by'],
        'updated_at': int(row['updated_at'] or 0),
    }
    return _public_record(record), None


def resolve_config(db_path, config_id):
    """Resolve ``builtin:<name>`` or a user preset id.

    Returns ``(record, None)`` or ``(None, 'config_missing'|'invalid_config')``.
    """
    if isinstance(config_id, bool) or config_id is None:
        return None, 'config_missing'
    if isinstance(config_id, int):
        if config_id < 1:
            return None, 'config_missing'
        return _resolve_user(db_path, config_id)
    if not isinstance(config_id, str):
        return None, 'config_missing'
    text = config_id.strip()
    if not text:
        return None, 'config_missing'
    if text.startswith('builtin:'):
        item = BUILTIN_BY_ID.get(text)
        if item is None:
            return None, 'config_missing'
        record = copy.deepcopy(item)
        return _public_record(record), None
    if text.isdigit():
        number = int(text)
        if number < 1:
            return None, 'config_missing'
        return _resolve_user(db_path, number)
    return None, 'config_missing'


def config_id_string(record):
    if record.get('builtin'):
        return str(record['id'])
    return str(int(record['id']))


def preset_id_int(record):
    if record.get('builtin'):
        return None
    return int(record['id'])


def _atomic_write_json(path, data):
    directory = os.path.dirname(path) or '.'
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, '.tmp-%s-%s' % (os.path.basename(path), secrets.token_hex(6)))
    text = json.dumps(data, ensure_ascii=False, indent=2)
    try:
        with open(tmp, 'w', encoding='utf-8') as handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def runtime_configs_payload(db_path):
    entries = []
    for item in BUILTIN_PRESETS:
        config = item['config']
        entries.append({
            'id': item['id'],
            'name': item['name'],
            'name_en': item['name_en'],
            'format': config.get('race_format', 'sprint'),
            'builtin': True,
            'summary': config_summary(config, 'ru'),
            'summary_en': config_summary(config, 'en'),
        })
    users = []
    try:
        conn = sqlite3.connect(db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            rows = [dict(row) for row in conn.execute(
                'SELECT id,name,config FROM race_presets ORDER BY name COLLATE NOCASE, name')]
        finally:
            conn.close()
    except sqlite3.Error:
        rows = []
    for row in rows:
        config = stored_config(row.get('config'))
        fmt = config.get('race_format', 'sprint') if isinstance(config, dict) else 'sprint'
        if fmt not in FORMAT_NAMES:
            fmt = 'sprint'
        summary, summary_en = config_summaries(config)
        users.append({
            'id': int(row['id']),
            'name': row['name'],
            'name_en': row['name'],
            'format': fmt,
            'builtin': False,
            'summary': summary,
            'summary_en': summary_en,
        })
    users.sort(key=lambda item: (str(item['name']).casefold(), item['name']))
    return {'configs': entries + users}


def publish_runtime_configs(db_path, path):
    payload = runtime_configs_payload(db_path)
    _atomic_write_json(path, payload)
    return payload
