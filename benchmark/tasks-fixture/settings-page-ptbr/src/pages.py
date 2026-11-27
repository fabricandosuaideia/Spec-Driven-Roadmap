"""The pages of the app, rendered as HTML text."""

import html


def page(title, body):
    """A whole HTML page around `body`."""
    return "<!doctype html>\n<html><head><title>%s</title></head><body>%s</body></html>\n" % (html.escape(title), body)
