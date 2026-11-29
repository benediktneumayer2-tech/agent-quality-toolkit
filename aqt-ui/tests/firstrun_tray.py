"""The tray legend of the first run shows the tray icons as the tray draws them: static/tray-<state>.svg is
aqt-desktop/icons-src/tray/<state>.svg with its style classes written out as attributes (the page's CSP allows no
inline style), so the two can be compared exactly. Regenerate a copy with page_copy() when an icon changes."""

import re

TRAY_LEGEND = ("quiet", "needs-you", "later", "paused", "fault")


def page_copy(source: str, state: str) -> str:
    rules = {name: dict(part.split(":", 1) for part in body.split(";") if part)
             for names, body in re.findall(r"([.\w,-]+)\{([^}]*)\}", re.search(r"<style>(.*?)</style>", source, re.S)[1])
             for name in names.split(",")}
    body = re.sub(r"<!--.*?-->\n?", "", source, flags=re.S)
    body = re.sub(r"<style>.*?</style>\n?", "", body, flags=re.S)

    def attrs(match):
        props = rules.get("." + match[1], {})
        return " ".join(f'{key}="{value}"' for key, value in props.items())

    body = re.sub(r'class="([\w-]+)"', attrs, body)
    head, rest = body.split("\n", 1)
    return (f"{head}\n<!-- The tray icon \"{state}\" for the first run's legend: aqt-desktop/icons-src/tray/{state}.svg "
            f"with its style written out as attributes. -->\n{rest}")
