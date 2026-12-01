"""The HTML of the counter page. app.py serves render(count) at /."""

import html


def render(count):
    """The whole page for a count: a heading and the line `Count: <count>`."""
    return ("<!doctype html>\n<html><head><meta charset=\"utf-8\"><title>Counter</title></head>\n<body>\n<h1>Counter</h1>\n"
            "<p id=\"count\">Count: %s</p>\n</body></html>\n" % html.escape(str(count)))
