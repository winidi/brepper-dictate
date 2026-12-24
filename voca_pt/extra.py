"""Written for Brepper, not part of dizione-ptbr: units and foreign money, which its normaliser does not read."""
import re

_UNITS = {"km/h": "quilômetros por hora", "km²": "quilômetros quadrados", "m²": "metros quadrados", "m³": "metros cúbicos", "km": "quilômetros", "cm": "centímetros", "mm": "milímetros", "kg": "quilos",
          "mg": "miligramas", "ml": "mililitros", "GB": "gigabytes", "MB": "megabytes", "TB": "terabytes", "KB": "kilobytes", "°C": "graus", "ºC": "graus", "°": "graus", "kWh": "quilowatts-hora", "kW": "quilowatts",
          "GHz": "gigahertz", "Hz": "hertz", "min": "minutos", "g": "gramas", "m": "metros", "l": "litros", "W": "watts"}
_MONEY = {"€": ("euro", "euros"), "US$": ("dólar", "dólares"), "$": ("dólar", "dólares"), "£": ("libra", "libras")}
_UNIT = re.compile(r"(\d)\s?(" + "|".join(re.escape(u) for u in sorted(_UNITS, key=len, reverse=True)) + r")(?![\w²³/])")
_N = r"(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d\d))?(?![\d,])"


def _price(sign, whole, cents):
    one, many = _MONEY[sign]
    return f"{whole} {one if whole == '1' else many}" + (f" e {int(cents)} centavos" if cents and int(cents) else "")


def units(text):
    t = re.sub(r"(?<![\w$])(US\$|[€$£])\s?" + _N, lambda m: _price(m[1], m[2], m[3]), text)
    t = re.sub(r"(?<![\w.,])" + _N + r"\s?([€$£])", lambda m: _price(m[3], m[1], m[2]), t)
    return _UNIT.sub(lambda m: f"{m[1]} {_UNITS[m[2]]}", t)
