"""Maya-side code: scene <-> Maya conversion, skinning tools, validation."""


def parse_options(option_string, defaults=None):
    """Parse a Maya translator option string ``k=v;k=v``.

    Maya PREPENDS registered defaults, so the LAST occurrence of a key wins.  Values 0/1/true/false
    become bool, numbers become int/float.  A dict is accepted and merged as-is.  Returns a dict.
    """
    out = dict(defaults or {})
    if isinstance(option_string, dict):
        out.update(option_string)
        return out
    for pair in (option_string or "").split(";"):
        k, sep, v = pair.partition("=")
        if not sep:
            continue
        k = k.strip()
        v = v.strip()
        low = v.lower()
        if low in ("true", "yes", "on"):
            val = True
        elif low in ("false", "no", "off"):
            val = False
        else:
            try:
                val = int(v)
            except ValueError:
                try:
                    val = float(v)
                except ValueError:
                    val = v
        out[k] = val
    return out
