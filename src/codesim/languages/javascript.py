"""Select JavaScript and JSX files for Oxc."""

from codesim.languages.ecmascript import ECMAScript


class JavaScript(ECMAScript):
    """Recognize scripts, CommonJS, ES modules and JSX components."""

    name = "javascript"
    extensions = (".js", ".mjs", ".cjs", ".jsx")
