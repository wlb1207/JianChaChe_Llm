"""Shared fabrication identities. Safe to import in a standard-library CAD worker."""
MODULES = {
    "anti_derail_hooks": ("JT/T 1430—2022 6.1.4", ("anti_derail_hook", "truck node gusset")),
    "wind_lock_clamps": ("JT/T 1430—2022 6.1.3", (
        "wind_lock_clamp", "lock bolt shank", "lock bolt head", "lock nut")),
    "drive_motor_mounts": ("JT/T 1430—2022 6.1.2 / GB/T 4208—2017 IP65", (
        "drive_motor_mount", "drive_motor_envelope", "drive_motor_seat")),
    "end_buffers_and_limits": ("JT/T 1430—2022 6.3 / 6.4", (
        "rail_end_buffer_bracket", "rail_end_rubber_buffer", "rail_end_seat")),
}
BY_KIND = {kind: key for key, (_, kinds) in MODULES.items() for kind in kinds}
RUBBER_DENSITY_KG_M3 = 1150.
STEEL_DENSITY_KG_M3 = 7850.


# Each safety occurrence has one designated parent. A proximity edge to the
# adjacent running flange must never replace the mounting joint.
SAFETY_PARENT = {
    "truck node gusset": ("truck cheek",),
    "anti_derail_hook": ("truck node gusset",),
    "wind_lock_clamp": ("anti_derail_hook",),
    "lock bolt shank": ("wind_lock_clamp",),
    "lock bolt head": ("lock bolt shank",),
    "lock nut": ("lock bolt shank",),
    "drive_motor_seat": ("truck cheek",),
    "drive_motor_mount": ("drive_motor_seat",),
    "drive_motor_envelope": ("drive_motor_mount",),
    "rail_end_seat": ("HN200 rail","compact header","H160 header","H200 header"),
    "rail_end_buffer_bracket": ("rail_end_seat",),
    "rail_end_rubber_buffer": ("rail_end_buffer_bracket",),
}


PARAPET = "Ref_Bridge_Parapet_SoundBarrier"
DUCT = "Ref_Bridge_UtilityDuct"
BRIDGE_CLAUSE = "JTG D81—2017 / JT/T 646.1—2025 / JT/T 646.4—2025"
NAMES = {"parapet base":PARAPET, "sound barrier post":PARAPET, "sound screen":PARAPET,
         "suspended duct":DUCT, "duct hanger":DUCT, "concrete":"Ref_Bridge_Deck"}
