"""Display-only projection. Never serialize arbitrary vendor responses."""
import math
import re

FIELDS = frozenset("""
defrost auto_clean steady_heat sleep quiet turbo anti_direct lower_outlet health xfan auxiliary_heat
auxiliary_heat_mode vertical_swing horizontal_swing on_off_count fault_name input_title cleaning_count
base_status clean_water_tank_status dirty_water_tank_status disinfection delay_minutes linkage
cleaning_lock run_hours change_air work_model_name water_tank_open hot_warning descaling_needed
connected paired bonded
power on mode mode_name fan_speed target_temperature current_temperature light external_light
preheat preheat_auto_off_at burning looping boost gas_safe machine_safe control_ready heating pending
hot_water_temperature clean_tds electric_power energy_kwh brightness color_temperature battery
state_text cleaned_area cleaning_time base_status_text motor_text simulated_position volume mute
wind_speed wind_label status_label device_status door_open temperature remaining_minutes privacy_mask
cloud_online defence indicator_light sd_card_ok cloud_storage_active
""".split())
LABEL = re.compile(r"[\w +.:/℃%-]{1,48}")


def safe_values(state):
    values = {}
    metrics = state.get("metrics")
    if isinstance(metrics, list):
        state = {**state, **{m["key"]: m.get("value") for m in metrics
                              if isinstance(m, dict) and m.get("key") in ("clean_tds", "hot_water_temperature")}}
    if "muted" in state:
        state = {**state, "mute": state["muted"]}
    ctl = state.get("control")
    for key in FIELDS:
        val = state.get(key)
        if key in {"heating", "pending"} and isinstance(ctl, dict):
            val = ctl.get(key, val)
        if val is None and (key in state or key in ("heating", "pending") and isinstance(ctl, dict) and key in ctl):
            values[key] = None
        if (type(val) in (bool, int) or type(val) is float and math.isfinite(val)
                or isinstance(val, str) and LABEL.fullmatch(val) and "://" not in val):
            values[key] = val
    online = state.get("online")
    return online if type(online) is bool else None, values
