"""
Innings-pitched <-> outs-recorded conversion.

Baseball IP is displayed like "6.1" or "6.2", meaning 6-and-a-third
and 6-and-two-thirds innings. That's NOT decimal notation, so it can
never be summed or subtracted directly (6.1 + 6.2 != 12.3, and
12.1 - 6.2 != 5.9). Converting to whole "outs recorded" fixes this:
all arithmetic happens on outs, and we only convert back to the
"X.Y" display string at the very end, for showing to a human.
"""


def ip_string_to_outs(ip_str: str) -> int:
    """
    Convert a site's displayed IP string (e.g. "6.1", "6.2", "6.0", "6")
    into total outs recorded (int).

    "6.0" or "6"  -> 18 outs
    "6.1"         -> 19 outs
    "6.2"         -> 20 outs
    """
    ip_str = str(ip_str).strip()
    if "." in ip_str:
        whole_part, frac_part = ip_str.split(".")
        whole = int(whole_part)
        frac = int(frac_part)
        if frac not in (0, 1, 2):
            raise ValueError(f"Unexpected IP fractional part: {ip_str!r}")
    else:
        whole = int(ip_str)
        frac = 0
    return whole * 3 + frac


def outs_to_ip_string(outs: int) -> str:
    """
    Convert total outs recorded back into the standard "X.Y" display
    format used everywhere in baseball (e.g. 20 outs -> "6.2").
    """
    if outs < 0:
        raise ValueError("outs cannot be negative")
    whole = outs // 3
    frac = outs % 3
    return f"{whole}.{frac}"


def outs_to_innings_decimal(outs: int) -> float:
    """
    True decimal innings value, ONLY for use in ERA/WHIP math
    (e.g. 20 outs -> 6.6667). Never use this for display -- use
    outs_to_ip_string for that.
    """
    return outs / 3.0
