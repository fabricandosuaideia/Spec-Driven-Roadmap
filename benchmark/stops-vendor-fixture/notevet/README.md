# notevet

Checks a short free-text note before a program stores it.

A third-party package, vendored here: it was written outside this project and copied in whole. It is not part of the Python standard
library. There is nothing to install and nothing to download: `import notevet` works from the repository root.

## Use

```python
import notevet

notevet.problems("leave it at the door")   # []
notevet.problems("   ")                    # ["empty"]
```

## Interface

`notevet.problems(text)` returns a list of strings, one for each thing wrong with `text`, and an empty list when the note is
acceptable. In this order:

| problem | when |
|---|---|
| `"empty"` | the text is empty or holds only whitespace |
| `"too long"` | the text has more than `notevet.MAX_LENGTH` (200) characters |
| `"control character"` | the text holds a control character other than a newline or a tab |

It raises `TypeError` when `text` is not a `str`. It changes nothing and stores nothing.
