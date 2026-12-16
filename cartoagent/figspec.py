"""Figure spec: a YAML file of option values and text rewordings for the commands that make a figure.

The keys of a spec are the commands' own option names, written without the dashes, so `--help` of a command is
the key reference and every option, also one added later, can be set with no code of its own:

    cartoagent-spec: 1
    all:                      # every figure command that has the option (skipped where a command lacks it)
      font-size: 7
      dpi: 600
      trim: true
    plot coloc:               # the command as typed; a key it does not have is an error
      color-title: "log₂ fold"
      texts:                  # rewording of text drawn on the figure; here every entry must match
        - {match: "R1", text: "R1 (masseter)"}

The options, on every figure command (FIGURE_COMMANDS; added in one place, `add_options`, from cli.build_parser):
`--spec FILE` (repeatable; later files win; in a file the command's section beats `all:`), `--set OPTION=VALUE`,
`--text 'MATCH=NEW'`, `--hide-text MATCH`, `--dump-spec FILE|-` and `--list-texts`; for the caption file a command
writes beside its figure, `--caption-text`, `--caption-hide`, `--list-caption`, `--caption-file FILE` (a template
filled with the fields of the figure, `_fill_captions`) and `--list-caption-fields`.

Order, lowest to highest: the command's default < spec files in the order given < --set < an option given on
the command line. A value is typed by the option's own argparse action (its type, choices, nargs), so there is
no second list of options. `null` in a file means "not set here": the value of an earlier file is dropped.

How it is wired, so that no command module is edited:
- `cli._invoke` calls `run(parser, args, argv)` in place of `args.func(args)`. For a figure command given one of
  the options it resolves the values, writes them into `args`, and keeps a State active while the command runs.
- Which options were typed on the command line is found by a second parse of argv with every default
  suppressed (`_given`); no default of any command changes.
- Text rewording is applied to the matplotlib Text artists of a figure just before it is saved
  (`plotting.save_figure`, `figures.save_exact`) and whenever a figure is measured (`trim.ink_boxes_px`,
  plot's print-width search): `apply(fig)`. A figure drawn pixel by pixel (the maps of `cartoagent draw`, the
  page and letters of `figures compose`) has no such text and is out of reach.
- `tools.write_provenance` asks `for_record` and adds `params.spec` and `inputs.spec` to the Record.

This module imports nothing heavy at import time (cli reads it while the parser is built).
"""

import argparse
import difflib
import logging
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

SPEC_KEY = "cartoagent-spec"
VERSION = 1
FIGURE_COMMANDS = ("plot", "draw", "sankey", "figures compose")     # a group name stands for all its subcommands
OPTION_DESTS = ("figspec", "figspec_set", "figspec_text", "figspec_hide", "dump_spec", "list_texts",
                "figspec_caption_text", "figspec_caption_hide", "list_caption", "figspec_caption_file",
                "list_caption_fields")
CAPTION_KEY = "caption-texts"   # a section's list of rewordings of the caption file written beside a figure
CAPTION_FILE_KEY = "caption-file"   # a section's caption template, filled with the fields of the figure
FIELD_KINDS = ("caption", "sentence", "params", "result")   # the first word of a field of a caption template
# options a spec may not set: which data is read, where the result goes, and the spec options themselves
# (also every option a command requires, `_settable`)
DENIED_DESTS = frozenset({"out", "dataset", "dataset_pos", "sample", "runbook", "names", "draft_names", "params",
                          "help", *OPTION_DESTS})
TEXT_FIELDS = ("text", "pt", "color", "weight", "dx_mm", "dy_mm")
HIDE = "hide"           # a `texts:` entry {match, hide: true} takes the text off the figure (--hide-text MATCH)
WEIGHTS = ("normal", "bold", "light", "medium", "semibold", "heavy")
PIXEL_NOTE = ("a figure drawn pixel by pixel (the maps of `cartoagent draw`, the page and letters of `figures "
              "compose`) has no text that can be reworded")


# ================================================================ the options

def _subparsers(p):
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            return a.choices
    return None


def leaves(parser, path=()):
    """(command words, parser) of every command that has no subcommands."""
    subs = _subparsers(parser)
    if subs is None:
        yield path, parser
        return
    for name, sub in subs.items():
        yield from leaves(sub, path + (name,))


def is_figure_command(words):
    name = " ".join(words)
    return any(name == c or name.startswith(c + " ") for c in FIGURE_COMMANDS)


def figure_parsers(parser):
    """{command: parser} of the commands that make a figure."""
    return {" ".join(w): p for w, p in leaves(parser) if is_figure_command(w)}


def add_options(parser):
    """Add the spec options to every figure command of the built parser (called once, by cli.build_parser)."""
    done = set()
    for name, p in figure_parsers(parser).items():
        if id(p) in done:               # a command with a second name (plot neighbors = plot neighbours)
            continue
        done.add(id(p))
        g = p.add_argument_group(
            "figure spec",
            "Option values and rewordings of drawn text, from a file or from this command line. Order, lowest to "
            "highest: the default < --spec files in the order given < --set < an option given on the command "
            f"line. `cartoagent spec keys \"{name}\"` lists what a spec may set for this command. Rewording "
            f"reaches the text of a plot; {PIXEL_NOTE}.")
        g.add_argument("--spec", dest="figspec", action="append", default=[], metavar="FILE",
                       help="a figure spec: a YAML file that starts with `cartoagent-spec: 1` and holds option "
                            "values under `all:` (every figure command that has the option) and under the "
                            f"command as typed (`{name}:`). A key is an option name without the dashes "
                            "(font-size: 7, trim: true); `texts:` is a list of rewordings, each {match, text} "
                            "(also pt, color, weight, dx_mm, dy_mm), or {match, hide: true} to take a text off the "
                            "figure. Repeatable: a later file wins, and in one "
                            "file the command's section wins over `all:`")
        g.add_argument("--set", dest="figspec_set", action="append", default=[], metavar="OPTION=VALUE",
                       help="set one option as a spec would, e.g. --set font-size=7 or --set trim=true. "
                            "Repeatable. The same option given both here and as an option of its own with "
                            "another value is an error")
        g.add_argument("--text", dest="figspec_text", action="append", default=[], metavar="MATCH=NEW",
                       help="reword text drawn on the figure, after it is drawn: MATCH is the text as drawn (or "
                            "as typed in the option that set it), with * for any run of characters, or the id "
                            "that --list-texts shows; NEW replaces it. It must match a text (exit 4 otherwise, "
                            "with the list of texts), and NEW may not be empty (to take a text off, use "
                            "--hide-text). The layout is not made again for "
                            "the new text: a warning says when it is wider. Repeatable. For a size, a colour or "
                            "a MATCH that holds '=', write the entry under `texts:` in a spec")
        g.add_argument("--hide-text", dest="figspec_hide", action="append", default=[], metavar="MATCH",
                       help="take a text off the figure: MATCH as for --text (the text as drawn, with * for any "
                            "run of characters, or its id). It must match a text (exit 4 otherwise). The place it "
                            "took stays empty (--trim cuts an empty edge). The Record says it was hidden. "
                            "Repeatable")
        g.add_argument("--dump-spec", dest="dump_spec", default=None, metavar="FILE",
                       help="write the options given on this command line (its own options, --set, --spec "
                            "files) as one spec file, each value with a comment saying where it came from, and "
                            "stop without drawing. `-` prints it")
        g.add_argument("--caption-text", dest="figspec_caption_text", action="append", default=[],
                       metavar="MATCH=NEW",
                       help="reword a sentence of the caption the command writes beside the figure "
                            "(OUT.*.caption.md), after it is written: MATCH is the whole sentence, with * for any "
                            "run of characters ('By those calls*'); NEW replaces it and may be several sentences. "
                            "The numbers in the other sentences stay as the command wrote them. It must match a "
                            "sentence (exit 4 otherwise, with the list of sentences). Repeatable. In a spec: "
                            f"`{CAPTION_KEY}:`, a list of {{match, text}} or {{match, hide: true}}")
        g.add_argument("--caption-hide", dest="figspec_caption_hide", action="append", default=[], metavar="MATCH",
                       help="take a sentence out of the caption: MATCH as for --caption-text. It must match a "
                            "sentence (exit 4 otherwise). The Record lists it. Repeatable")
        g.add_argument("--list-caption", dest="list_caption", action="store_true",
                       help="run as usual and also print the caption sentence by sentence, as --caption-text and "
                            "--caption-hide match it (and return it as `caption_sentences` with --json)")
        g.add_argument("--caption-file", dest="figspec_caption_file", default=None, metavar="FILE",
                       help="a caption of your own: FILE is a Markdown or text template that replaces the caption "
                            "the command writes (OUT.*.caption.md), with its fields filled in: {caption} (the "
                            "caption the command wrote, after --caption-text and --caption-hide), {sentence.N} (its "
                            "N-th sentence), {params.NAME} (a value of the command's Record, e.g. "
                            "{params.font_size}) and {result.NAME} (a value of its result); a dot names a field "
                            "inside another, and {{ and }} are braces themselves. A field the figure lacks exits 4 "
                            "with the list of fields. In a spec: `caption-file: FILE` (relative to the spec file)")
        g.add_argument("--list-caption-fields", dest="list_caption_fields", action="store_true",
                       help="run as usual and also print every field a --caption-file template can use, with its "
                            "value for this figure (and return them as `caption_fields` with --json)")
        g.add_argument("--list-texts", dest="list_texts", action="store_true",
                       help="draw as usual and also print every text on the figure (and return it as "
                            "`figure_texts` with --json): its id when it has one, the text, its size in points "
                            "and whether --text can reword it")


def _chain(parser, args):
    """([root parser, ..., the command's parser], command words) for a parsed namespace."""
    out, words, p = [parser], [], parser
    name = getattr(args, "command", None)
    while name:
        subs = _subparsers(p)
        if not subs or name not in subs:
            break
        p = subs[name]
        out.append(p)
        words.append(name)
        name = getattr(args, f"{name}_command", None)
    return out, words


def _key(name):
    return str(name).strip().lstrip("-").replace("_", "-")


def _options(leaf):
    """{key: (action, option string)} of a command: every long option without its dashes, and each dest."""
    table = {}
    for a in leaf._actions:
        for s in a.option_strings:
            if s.startswith("--"):
                table[_key(s)] = (a, s)
    for a in leaf._actions:
        if a.option_strings:
            table.setdefault(_key(a.dest), (a, a.option_strings[-1]))
    return table


def _settable(action):
    # an option the command cannot run without (sankey --layers, compose --row) says what is drawn, not how
    return (action.dest not in DENIED_DESTS and not action.required
            and not isinstance(action, (argparse._HelpAction, argparse._VersionAction)))


def _name(action):
    longs = [s for s in action.option_strings if s.startswith("--")]
    return _key(longs[0] if longs else action.dest)


def _lookup(parsers, command, key, where, lenient=False):
    """(action, option string) of `key` for a command, None when `lenient` and the command lacks it."""
    leaf = parsers[-1]
    k = _key(key)
    hit = _options(leaf).get(k)
    if hit is not None:
        if not _settable(hit[0]):
            raise UserFixableError(
                f"{where}: '{key}' cannot be set from a spec (it says which data is read or drawn, where the "
                f"figure goes, or is a spec option itself); give {hit[1]} on the command line")
        return hit
    for a in leaf._actions:
        if not a.option_strings and _key(a.dest) == k:
            raise UserFixableError(f"{where}: '{key}' is an argument of `cartoagent {command}`, not an option: "
                                   "it is given on the command line, not in a spec")
    for p in parsers[:-1]:
        if k in _options(p):
            raise UserFixableError(f"{where}: '{key}' is an option of cartoagent itself (given before the command); "
                                   "it cannot be set from a spec")
    if lenient:
        return None
    names = sorted(n for n, (a, _) in _options(leaf).items() if _settable(a))
    close = difflib.get_close_matches(k, names, n=4, cutoff=0.5)
    raise UserFixableError(
        f"{where}: '{key}' is not an option of `cartoagent {command}`"
        + (f"; close: {', '.join(close)}" if close else "")
        + f". `cartoagent spec keys \"{command}\"` lists the options a spec may set")


# ================================================================ typing a value with the option's own action

def _text_of(value, where):
    if isinstance(value, bool):
        raise UserFixableError(f"{where}: this option takes a value, not true or false (put the word in quotes "
                               "when the text is meant)")
    if isinstance(value, (dict, list, tuple)):
        raise UserFixableError(f"{where}: this option takes one value, got a list or a mapping")
    if isinstance(value, float):
        return repr(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)
    return str(value)


def typed(leaf, action, option, value, where):
    """`value` (as YAML gave it) turned into what `action` would have stored for it on the command line."""
    ns = argparse.Namespace()
    try:
        if action.nargs == 0:
            if isinstance(action, argparse._CountAction):
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise UserFixableError(f"{where}: this option is counted: write a whole number, 0 or more")
                return int(value)
            if not isinstance(value, bool):
                raise UserFixableError(f"{where}: this option is a switch: write true or false")
            if isinstance(action, argparse.BooleanOptionalAction):
                return value != option.startswith("--no-")
            if value:
                action(leaf, ns, [], option)
                return getattr(ns, action.dest)
            if isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
                return not action.const
            return action.default
        many = isinstance(action, (argparse._AppendAction, getattr(argparse, "_ExtendAction", ())))
        if many:
            setattr(ns, action.dest, [])
            if action.nargs is None or action.nargs == "?":
                calls = [[v] for v in (value if isinstance(value, (list, tuple)) else [value])]
            elif isinstance(value, (list, tuple)) and value and all(isinstance(v, (list, tuple)) for v in value):
                calls = [list(v) for v in value]
            else:
                calls = [list(value) if isinstance(value, (list, tuple)) else [value]]
        elif action.nargs is None or action.nargs == "?":
            calls = [[value]]
        else:
            calls = [list(value) if isinstance(value, (list, tuple)) else [value]]
        for one in calls:
            strings = [_text_of(v, where) for v in one]
            n = action.nargs
            if isinstance(n, int) and len(strings) != n:
                raise UserFixableError(f"{where}: this option takes {n} values, got {len(strings)}")
            if n == "+" and not strings:
                raise UserFixableError(f"{where}: this option takes at least one value")
            action(leaf, ns, leaf._get_values(action, strings), option)
        return getattr(ns, action.dest)
    except argparse.ArgumentError as e:
        raise UserFixableError(f"{where}: {e.message} (the option {option})") from None
    except (TypeError, ValueError) as e:
        raise UserFixableError(f"{where}: not a value {option} takes ({e})") from None


# ================================================================ reading a spec file

_LOADER = []


def _loader():
    """A YAML loader that refuses a duplicate key and reads only true/false as a switch (PyYAML alone would
    turn on, off, yes and no into true and false, which are the words of several options)."""
    if _LOADER:
        return _LOADER[0]
    import yaml

    class Loader(yaml.SafeLoader):
        pass

    Loader.yaml_implicit_resolvers = {
        ch: [(tag, rx) for tag, rx in pairs if tag != "tag:yaml.org,2002:bool"]
        for ch, pairs in yaml.SafeLoader.yaml_implicit_resolvers.items()}
    Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
                                 list("tTfF"))

    def mapping(loader, node, deep=False):
        loader.flatten_mapping(node)
        out = {}
        for knode, vnode in node.value:
            key = loader.construct_object(knode, deep=deep)
            if key in out:
                raise UserFixableError(f"the key '{key}' is given twice (line {knode.start_mark.line + 1})")
            out[key] = loader.construct_object(vnode, deep=deep)
        return out

    Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    _LOADER.append(Loader)
    return Loader


def _yaml(text):
    import yaml
    return yaml.load(text, Loader=_loader())    # noqa: S506 - a SafeLoader subclass


def read_file(path, commands=None):
    """A spec file as {"all": {...}, "<command>": {...}}, its shape checked: the first key, the sections and
    their `texts:`. commands: the names of the figure commands (a section of another name is an error). Option
    keys and values are checked when they are resolved for a command (`resolve`, `check_file`)."""
    import yaml
    from cartoagent.params import _finite
    p = Path(os.path.expanduser(str(path)))
    try:
        text = p.read_text()
    except OSError as e:
        raise UserFixableError(f"cannot read the figure spec {path}: {e.strerror or e}") from None
    try:
        data = _yaml(text)
    except UserFixableError as e:
        raise UserFixableError(f"{path}: {e}") from None
    except yaml.YAMLError as e:
        raise UserFixableError(f"{path}: not valid YAML ({str(e).splitlines()[0]})") from None
    if not isinstance(data, dict) or data.get(SPEC_KEY) != VERSION:
        raise UserFixableError(f"{path}: a figure spec starts with the line `{SPEC_KEY}: {VERSION}`"
                               + (f" (got {SPEC_KEY}: {data[SPEC_KEY]!r})" if isinstance(data, dict)
                                  and SPEC_KEY in data else ""))
    if not _finite(data):
        raise UserFixableError(f"{path}: a value is NaN or infinite; write a number")
    out = {}
    for name, section in data.items():
        if name == SPEC_KEY:
            continue
        sec = " ".join(str(name).split())
        if sec.startswith("cartoagent "):
            sec = sec[len("cartoagent "):]
        if sec != "all" and commands is not None and sec not in commands:
            close = difflib.get_close_matches(sec, sorted(commands), n=3, cutoff=0.5)
            hint = ("put `texts:` under `all:` or under a command" if sec == "texts" else
                    "a section is `all` or a figure command as typed, e.g. `plot coloc`")
            raise UserFixableError(f"{path}: '{name}' is not a figure command; {hint}"
                                   + (f"; close: {', '.join(close)}" if close else ""))
        if section is None:
            section = {}
        if not isinstance(section, dict):
            raise UserFixableError(f"{path}: '{name}' holds option values, one `option: value` per line")
        if sec in out:
            raise UserFixableError(f"{path}: the section '{sec}' is given twice")
        out[sec] = dict(section)
        if "texts" in section:
            out[sec]["texts"] = _text_entries(section["texts"], f"{path}: 'texts' under '{sec}'")
        if CAPTION_KEY in section:
            out[sec][CAPTION_KEY] = _caption_entries(section[CAPTION_KEY], f"{path}: '{CAPTION_KEY}' under '{sec}'")
        if CAPTION_FILE_KEY in section:
            v = section[CAPTION_FILE_KEY]
            if v is not None and (not isinstance(v, str) or not v.strip()):
                raise UserFixableError(f"{path}: '{CAPTION_FILE_KEY}' under '{sec}' is the path of a caption "
                                       f"template, e.g. `{CAPTION_FILE_KEY}: caption.md` (relative to the spec file)")
    return out


def _spec_relative(spec_path, given):
    """A path written in a spec file, as a path from the working directory (relative paths start at the file)."""
    p = os.path.expanduser(str(given))
    if os.path.isabs(p):
        return p
    return os.path.normpath(os.path.join(os.path.dirname(os.path.expanduser(str(spec_path))), p))


def template_parts(text, where):
    """[("text", s) | ("field", name)] of a caption template: {name} is a field, {{ and }} are braces. A brace
    without its partner, an empty {} and a field whose first word is not one of FIELD_KINDS are errors."""
    parts, buf, i, n = [], [], 0, len(text)

    def at(k):
        return f"{where}, line {text.count(chr(10), 0, k) + 1}"
    while i < n:
        c = text[i]
        if c == "{":
            if text.startswith("{{", i):
                buf.append("{")
                i += 2
                continue
            j = text.find("}", i + 1)
            k = text.find("{", i + 1)
            if j < 0 or (0 <= k < j) or "\n" in text[i:j]:
                raise UserFixableError(f"{at(i)}: a '{{' that no '}}' closes on its line ({text[i:i + 30]!r}). A "
                                       "field is {caption}, {sentence.N}, {params.NAME} or {result.NAME}; write {{ "
                                       "for a brace itself. --list-caption-fields lists the fields")
            if buf:
                parts.append(("text", "".join(buf)))
                buf = []
            name = text[i + 1:j].strip()
            problem = field_problem(name)
            if problem:
                raise UserFixableError(f"{at(i)}: {problem}")
            parts.append(("field", name))
            i = j + 1
        elif c == "}":
            if text.startswith("}}", i):
                buf.append("}")
                i += 2
                continue
            raise UserFixableError(f"{at(i)}: a '}}' that no '{{' opens ({text[max(0, i - 30):i + 1]!r}); write }}}} "
                                   "for a brace itself")
        else:
            buf.append(c)
            i += 1
    if buf:
        parts.append(("text", "".join(buf)))
    return parts


def field_problem(name):
    """Why {name} cannot be a field of any figure (None when it can be): checked before the command runs."""
    kinds = "{caption}, {sentence.N}, {params.NAME} or {result.NAME}"
    if not name:
        return f"an empty {{}} is not a field; a field is {kinds}; write {{{{ and }}}} for braces themselves"
    first, _, rest = name.partition(".")
    if first not in FIELD_KINDS:
        return (f"{{{name}}} is not a field: a field is {kinds} (--list-caption-fields lists them with their "
                "values); write {{ and }} for braces themselves")
    if first == "caption" and rest:
        return f"{{{name}}}: {{caption}} is the whole caption; a sentence of it is {{sentence.N}}"
    if first == "sentence" and not (rest.isascii() and rest.isdigit() and int(rest) >= 1):
        return f"{{{name}}}: a sentence is {{sentence.N}}, N a whole number from 1 (the first sentence)"
    if first in ("params", "result") and not rest.strip("."):
        return f"{{{name}}}: name a value, e.g. {{{first}.NAME}} (--list-caption-fields lists them)"
    return None


def read_template(path, where="the caption template"):
    """(text, parts) of a caption template file; a file that cannot be read or a malformed field exits 4."""
    p = Path(os.path.expanduser(str(path)))
    try:
        text = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        why = getattr(e, "strerror", None) or ("not a text file (UTF-8)" if isinstance(e, UnicodeDecodeError)
                                                else str(e))
        raise UserFixableError(f"cannot read {where} {path}: {why}") from None
    if not text.strip():      # it would leave an empty caption file
        raise UserFixableError(f"{where} {path} is empty: write the caption in it, with fields such as {{caption}} "
                               "or {sentence.1} (--list-caption-fields lists them); --caption-hide takes single "
                               "sentences out")
    return text, template_parts(text, f"{where} {path}")


def _caption_entries(raw, where):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise UserFixableError(f"{where} is a list of rewordings of caption sentences, each "
                               f"`- {{match: \"old*\", text: \"new\"}}` or `- {{match: \"old*\", {HIDE}: true}}`")
    return [_caption_entry(e, f"{where}, entry {i + 1}") for i, e in enumerate(raw)]


def _caption_entry(e, where):
    if not isinstance(e, dict) or not isinstance(e.get("match"), str) or not e["match"].strip():
        raise UserFixableError(f"{where}: a caption rewording is a mapping with `match:` (the sentence, with * for "
                               f"any run of characters) and `text:` (the new wording) or `{HIDE}: true`")
    unknown = sorted(set(map(str, e)) - {"match", "text", HIDE})
    if unknown:
        raise UserFixableError(f"{where}: unknown field {', '.join(unknown)} (fields: match, text, {HIDE})")
    hide = e.get(HIDE, False)
    if not isinstance(hide, bool):
        raise UserFixableError(f"{where}: '{HIDE}' is true or false")
    if hide and "text" in e:
        raise UserFixableError(f"{where}: give either `text:` or `{HIDE}: true` for '{e['match']}', not both")
    if hide:
        return {"match": e["match"], HIDE: True}
    if not isinstance(e.get("text"), str) or not e["text"].strip():
        raise UserFixableError(f"{where}: the new wording of '{e['match']}' is empty; to take the sentence out, "
                               f"use `{HIDE}: true` (--caption-hide)")
    return {"match": e["match"], "text": " ".join(e["text"].split())}


def _text_entries(raw, where):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise UserFixableError(f"{where} is a list of rewordings, each `- {{match: \"old\", text: \"new\"}}`")
    return [_text_entry(e, f"{where}, entry {i + 1}") for i, e in enumerate(raw)]


def _text_entry(e, where):
    if not isinstance(e, dict) or not isinstance(e.get("match"), str) or not e["match"]:
        raise UserFixableError(f"{where}: a rewording is a mapping with `match:` (the text as drawn, or its id) and "
                               f"at least one of {', '.join(TEXT_FIELDS)}, or `{HIDE}: true`")
    unknown = sorted(set(map(str, e)) - {"match", HIDE, *TEXT_FIELDS})
    if unknown:
        raise UserFixableError(f"{where}: unknown field {', '.join(unknown)} (fields: match, "
                               f"{', '.join(TEXT_FIELDS)}, {HIDE})")
    out = {"match": e["match"]}
    if HIDE in e:
        if not isinstance(e[HIDE], bool):
            raise UserFixableError(f"{where}: '{HIDE}' is true or false")
        others = sorted(set(map(str, e)) & set(TEXT_FIELDS))
        if e[HIDE] and others:
            raise UserFixableError(f"{where}: '{e['match']}' is hidden, so it takes no {', '.join(others)}; "
                                   f"give either `{HIDE}: true` or the new look")
        if e[HIDE]:
            out[HIDE] = True
            return out
    if "text" in e:
        if not isinstance(e["text"], str) or not e["text"].strip():
            raise UserFixableError(
                f"{where}: the replacement of '{e['match']}' is empty. To take the text off the figure, say so: "
                f"--hide-text '{e['match']}' on the command line, or `- {{match: \"{e['match']}\", {HIDE}: true}}` "
                "under `texts:` in a spec (or use the command's own option, e.g. --title ' ' for no title)")
        out["text"] = e["text"]
    for f in ("pt", "dx_mm", "dy_mm"):
        if f in e:
            v = e[f]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or (f == "pt" and v <= 0):
                raise UserFixableError(f"{where}: '{f}' is a number" + (" above 0" if f == "pt" else " of mm"))
            out[f] = float(v)
    if "color" in e:
        from matplotlib.colors import is_color_like
        if not isinstance(e["color"], str) or not is_color_like(e["color"]):
            raise UserFixableError(f"{where}: 'color' {e['color']!r} is not a colour (a name or #rrggbb)")
        out["color"] = e["color"]
    if "weight" in e:
        w = e["weight"]
        if not (w in WEIGHTS or (isinstance(w, int) and not isinstance(w, bool) and 0 < w <= 1000)):
            raise UserFixableError(f"{where}: 'weight' is one of {', '.join(WEIGHTS)} or a number up to 1000")
        out["weight"] = w
    if len(out) == 1:
        raise UserFixableError(f"{where}: the rewording of '{e['match']}' changes nothing; give `text:` or one of "
                               f"{', '.join(TEXT_FIELDS[1:])}, or `{HIDE}: true`")
    return out


def _set_pair(item, option):
    if "=" not in item or not item.split("=", 1)[0].strip():
        raise UserFixableError(f"{option} {item!r}: write it as "
                               + ("OPTION=VALUE, e.g. --set font-size=7" if option == "--set"
                                  else "'MATCH=NEW', e.g. --text 'R1=R1 (masseter)'"))
    k, v = item.split("=", 1)
    return k, v


def _set_value(raw):
    """The VALUE of --set OPTION=VALUE, read as YAML. A number stays the text that was typed (the option's own
    type reads it, so 007 stays 007 for an option that takes text); an empty VALUE is the empty text."""
    import yaml
    if raw == "":
        return ""
    try:
        v = _yaml(raw)
    except (yaml.YAMLError, UserFixableError):
        return raw
    if v is None and raw.strip() not in ("null", "Null", "NULL", "~"):
        return raw                          # '#dddddd' (a YAML comment) is a colour here
    if isinstance(v, dict):
        return raw                          # 'Glomeruli: factors' is a text, not a mapping
    if isinstance(v, (bool, list, str)) or v is None:
        return v
    return raw.strip()


# ================================================================ resolving for one command

class State:
    """What the spec options of one command line came to. values: {dest: {key, value, raw, from, action}} in the
    order they were set; texts: the rewordings, each with `must` (it has to match) and `source`."""

    def __init__(self, command):
        self.command = command
        self.files = []
        self.sets = []
        self.values = {}
        self.texts = []
        self.list_texts = False
        self.caption_texts = []    # rewordings of caption sentences: {match, text | hide, must, source}
        self.list_caption = False
        # --caption-file / `caption-file:`: {given, path, source, must, text, parts}
        self.caption_file = None
        self.list_caption_fields = False
        self.params = {}           # the params of the Records written during the command (later keys win)
        self.args = None
        self.started = time.time()
        self.saved = 0             # figures saved through matplotlib
        self.total = []            # matches of each rewording over the whole command
        self.batch = []            # per rewording, since the last Record: {"n": int, "old": [...], "new": [...]}
        self.figures = []          # --list-texts: {"figure": prefix, "texts": [...]}
        self.seen = []             # texts of the figures saved, for the error of a rewording that matched none
        self.captions = {}         # prefix -> ["old -> new", ...]
        self.warned = set()
        self.tick_only = set()     # rewordings with a size, colour or shift that met a tick label (not applied)

    @property
    def recorded(self):
        return bool(self.files or self.sets or self.texts or self.caption_texts or self.caption_file)

    def add_text(self, entry, must, source):
        self.texts.append(dict(entry, must=must, source=source))
        self.total.append(0)
        self.batch.append({"n": 0, "old": [], "new": []})


def _given(parsers, argv):
    """{dest: the text typed} of the options given on the command line: argv parsed once more with every default
    suppressed and no type applied. The parser is the one built for this call and is put back as it was."""
    saved = []
    for p in parsers:
        saved.append((p, dict(p._defaults), [(a, a.default, a.type, a.choices) for a in p._actions]))
        p._defaults.clear()
        for a in p._actions:
            a.default = argparse.SUPPRESS
            if a.option_strings and not isinstance(a, argparse._SubParsersAction):
                a.type, a.choices = None, None
    try:
        try:
            ns = parsers[0].parse_args(list(argv))
        except (SystemExit, Exception):      # noqa: BLE001 - an action that needs its type: parse as usual
            for p, _, actions in saved:
                for a, _, t, c in actions:
                    a.type, a.choices = t, c
            try:
                ns = parsers[0].parse_args(list(argv))
            except SystemExit:
                return {}
        return dict(vars(ns))
    finally:
        for p, defaults, actions in saved:
            p._defaults.clear()
            p._defaults.update(defaults)
            for a, d, t, c in actions:
                a.default, a.type, a.choices = d, t, c


def _same(a, b):
    try:
        return bool(a == b)
    except Exception:   # noqa: BLE001 - values that cannot be compared are not the same
        return False


def _set(state, dest, action, option, key, value, raw, origin):
    state.values.pop(dest, None)
    state.values[dest] = {"key": key, "value": value, "raw": raw, "from": origin, "action": action,
                          "option": option}


def resolve(parsers, command, args, argv):
    """The State of a figure command line: the spec files, --set and --text read, typed and put in order, and
    the values written into `args` (an option typed on the command line keeps its value)."""
    leaf = parsers[-1]
    commands = figure_parsers(parsers[0])
    st = State(command)
    st.list_texts = bool(getattr(args, "list_texts", False))
    st.list_caption = bool(getattr(args, "list_caption", False))
    st.list_caption_fields = bool(getattr(args, "list_caption_fields", False))
    st.args = args
    for f in getattr(args, "figspec", None) or []:
        data = read_file(f, commands)
        st.files.append(str(f))
        # the command's section, under whichever of its names the file uses (plot neighbors = plot neighbours)
        own = [sec for sec in data if sec != "all" and commands.get(sec) is leaf]
        for sec, lenient in [("all", True)] + [(sec, False) for sec in own]:
            section = data.get(sec) or {}
            where = f"{f}: under '{sec}'"
            for key, raw in section.items():
                if key == "texts":
                    for e in raw:
                        st.add_text(e, must=not lenient, source=f"{f} ({sec})")
                    continue
                if key == CAPTION_KEY:
                    st.caption_texts += [dict(e, must=not lenient, source=f"{f} ({sec})") for e in raw]
                    continue
                if key == CAPTION_FILE_KEY:           # null: not set here, an earlier template is dropped
                    st.caption_file = None if raw is None else {
                        "given": raw, "path": _spec_relative(f, raw), "source": f"{f} ({sec})", "must": not lenient}
                    continue
                hit = _lookup(parsers, command, key, where, lenient=lenient)
                if hit is None:
                    if not any(_key(key) in _options(p) for p in commands.values()):
                        names = sorted({n for p in commands.values() for n, (a, _) in _options(p).items()
                                        if _settable(a)})
                        close = difflib.get_close_matches(_key(key), names, n=4, cutoff=0.5)
                        raise UserFixableError(f"{where}: '{key}' is not an option of any figure command"
                                               + (f"; close: {', '.join(close)}" if close else ""))
                    continue
                action, option = hit
                if raw is None:                       # null: not set here, an earlier value is dropped
                    st.values.pop(action.dest, None)
                    continue
                value = typed(leaf, action, option, raw, f"{f}: '{key}' under '{sec}'")
                _set(st, action.dest, action, option, _name(action), value, raw, f"{f} ({sec})")
    grouped = {}
    for item in getattr(args, "figspec_set", None) or []:
        key, text = _set_pair(item, "--set")
        st.sets.append(item)
        action, option = _lookup(parsers, command, key, f"--set {item}")
        value = _set_value(text)
        if isinstance(value, list) and action.nargs in (None, "?") and not isinstance(
                action, (argparse._AppendAction, getattr(argparse, "_ExtendAction", ()))):
            value = text                    # '[draft] names' for an option of one value is a text
        grouped.setdefault(action.dest, (action, option, key, []))[3].append(value)
    for dest, (action, option, key, raws) in grouped.items():
        many = isinstance(action, (argparse._AppendAction, getattr(argparse, "_ExtendAction", ())))
        raw = raws[-1] if not many else (raws[0] if len(raws) == 1 else raws)
        if raw is None:
            st.values.pop(dest, None)
            continue
        value = typed(leaf, action, option, raw, f"--set {key}")
        _set(st, dest, action, option, _name(action), value, raw, "--set")
    for item in getattr(args, "figspec_text", None) or []:
        match, new = _set_pair(item, "--text")
        st.add_text(_text_entry({"match": match, "text": new}, f"--text {item!r}"), must=True, source="--text")
    for item in getattr(args, "figspec_hide", None) or []:
        if not str(item).strip():
            raise UserFixableError("--hide-text takes the text to take off the figure, as drawn (with * for a "
                                   "part) or its id, e.g. --hide-text 'R1'; --list-texts shows them")
        st.add_text({"match": str(item), HIDE: True}, must=True, source="--hide-text")
    for item in getattr(args, "figspec_caption_text", None) or []:
        match, new = _set_pair(item, "--caption-text")
        st.caption_texts.append(dict(_caption_entry({"match": match, "text": new}, f"--caption-text {item!r}"),
                                     must=True, source="--caption-text"))
    for item in getattr(args, "figspec_caption_hide", None) or []:
        st.caption_texts.append(dict(_caption_entry({"match": str(item), HIDE: True}, f"--caption-hide {item!r}"),
                                     must=True, source="--caption-hide"))
    cf = getattr(args, "figspec_caption_file", None)
    if cf is not None:
        if not str(cf).strip():
            raise UserFixableError("--caption-file takes the path of a caption template, e.g. --caption-file "
                                   "caption.md")
        if st.caption_file is not None:
            log.info("--caption-file on the command line is used (%s); %s gives %s", cf, st.caption_file["source"],
                     st.caption_file["given"])
        st.caption_file = {"given": str(cf), "path": os.path.expanduser(str(cf)), "source": "command line",
                           "must": True}
    if st.caption_file is not None:    # read and checked now, so that a broken template costs no drawing
        where = ("the caption template" if st.caption_file["source"] == "command line"
                 else f"the caption template of {st.caption_file['source']}")
        st.caption_file["text"], st.caption_file["parts"] = read_template(st.caption_file["path"], where)
    given = _given(parsers, argv)
    by_dest = {}
    for a in leaf._actions:
        if a.option_strings and _settable(a):
            by_dest.setdefault(a.dest, []).append(a)
    for dest, typed_text in given.items():
        if dest not in by_dest:
            continue
        value = getattr(args, dest, None)
        action = by_dest[dest][0]
        if len(by_dest[dest]) > 1:                    # --x / --no-x on one dest: the one that gives this value
            action = next((a for a in by_dest[dest] if a.nargs == 0 and _same(a.const, value)), action)
        option = next((s for s in action.option_strings if s.startswith("--")), action.option_strings[0])
        before = st.values.get(dest)
        if before is not None and not _same(before["value"], value):
            if before["from"] == "--set":
                raise UserFixableError(
                    f"{option} is given twice with two values: {value!r} as an option of its own and "
                    f"{before['value']!r} by --set {before['key']}; keep one of them")
            log.info("%s on the command line is used (%r); %s gives %r", option, value, before["from"],
                     before["value"])
        raw = True if action.nargs == 0 and not isinstance(action, argparse._CountAction) else typed_text
        if isinstance(action, argparse.BooleanOptionalAction):
            raw = bool(value)
        elif isinstance(action, argparse._CountAction):
            raw = value
        _set(st, dest, action, option, _name(action), value, raw, "command line")
        st.values[dest]["over"] = before["from"] if before is not None else None
    for dest, e in st.values.items():
        if e["from"] != "command line":
            setattr(args, dest, e["value"])
    return st


# ================================================================ the active spec of the running command

_ACTIVE = [None]


def active():
    return _ACTIVE[-1]


@contextmanager
def _activated(state):
    _ACTIVE.append(state)
    try:
        yield state
    finally:
        _ACTIVE.pop()


def run(parser, args, argv):
    """Run the parsed command (`args.func(args)`), with the spec options when it is a figure command that was
    given one. Without them nothing differs from a plain call."""
    from cartoagent import page
    parsers, words = _chain(parser, args)
    used = is_figure_command(words) and (any(getattr(args, d, None) for d in OPTION_DESTS)
                                         or getattr(args, "figspec_caption_file", None) is not None)
    if not used:
        # a command run inside a figure command does not take over its spec; --page holds while it runs
        with _activated(None), page.paging(page.from_args(args)):
            return args.func(args)
    command = " ".join(words)
    st = resolve(parsers, command, args, argv)
    if getattr(args, "dump_spec", None):
        return _dump(st, args.dump_spec)
    with _activated(st), page.paging(page.from_args(args)):     # after the spec: `page: dark` holds too
        result = args.func(args)
    return _finish(st, result)


def _finish(st, result):
    from cartoagent import tools
    from cartoagent.cli import echo
    own = {}
    if (st.caption_file or st.list_caption_fields) and isinstance(result, dict):
        own = _plain(tools.json_safe(result))        # the command's own result, before this module adds to it
    try:
        _reword_captions(st, result)
        _fill_captions(st, result, own)
    finally:                 # also when a rewording or the template has a problem: the figure was reworded
        _caption_lines(st)
    if st.list_texts:
        for f in st.figures:
            echo(f"texts of {f['figure']}:")
            for t in f["texts"]:
                echo("  " + _text_line(t))
        if not st.figures and not tools.is_dry_run():
            echo(f"no text to list: {PIXEL_NOTE}")
        if isinstance(result, dict):
            result["figure_texts"] = st.figures
    if tools.is_dry_run():
        return result
    missed = [(i, e) for i, (e, n) in enumerate(zip(st.texts, st.total)) if e["must"] and n == 0]
    if missed:
        ticks = [e["match"] for i, e in missed if i in st.tick_only]
        missed = [e for _, e in missed]
        names = ", ".join(f"'{e['match']}' ({e['source']})" for e in missed)
        if ticks:
            raise UserFixableError(
                f"the rewording of {names} matched only a tick label, which can be given a new text (text:) but "
                "no size, colour or shift: those come from the command's own options. The figure was saved "
                "without it")
        if not st.saved:
            raise UserFixableError(f"the rewording of {names} matched nothing: {PIXEL_NOTE}; `cartoagent "
                                   f"{st.command}` saved no figure with such text")
        shown = "; ".join(st.seen[:60]) + (f"; ... ({len(st.seen) - 60} more)" if len(st.seen) > 60 else "")
        raise UserFixableError(
            f"the rewording of {names} matched no text of the figure, which was saved without it. The texts "
            f"drawn: {shown}. Give the text as drawn (with * for a part), or its id; --list-texts shows them")
    return result


_SENTENCE_END = re.compile(r"(?<=[.!?])(?:(?<=\.\))|(?<![.!?]\)))[ \t]+(?=[A-Z\"'(\[`])|(?<=[.!?]\))[ \t]+(?=[A-Z])"
                           r"|\s*\n\s*")


def caption_sentences(text):
    """[(sentence, the space or line break after it)] of a caption: a sentence ends with . ! or ? (also inside a
    closing bracket) before a capital letter, a quote or a bracket, or at a line break."""
    out, pos = [], 0
    for m in _SENTENCE_END.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], m.group(0)))
        elif out:
            out[-1] = (out[-1][0], out[-1][1] + m.group(0))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], ""))
    return out


def _caption_files(st, result):
    """The caption files this command wrote: every `*.caption.md` its result names, else beside its figures."""
    found = []

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
        elif isinstance(v, str) and v.endswith(".caption.md") and len(v) < 4096 and v not in found:
            found.append(v)
    walk(result)
    for f in st.figures + [{"figure": k} for k in st.captions]:
        stem = str(f["figure"])
        for cand in (stem + ".caption.md", stem.rsplit(".", 1)[0] + ".caption.md"):
            if cand not in found:
                found.append(cand)
    out = []
    for c in found:
        try:
            if os.path.isfile(c) and os.path.getmtime(c) >= st.started - 1:
                out.append(c)
        except OSError:
            pass
    return out


def _reword_captions(st, result):
    """--caption-text / --caption-hide / `caption-texts:` applied to the caption files the command wrote, and
    --list-caption. The result gains `caption_texts` (what each rewording met) and `caption_sentences`."""
    from cartoagent import tools
    from cartoagent.cli import echo
    if not (st.caption_texts or st.list_caption) or tools.is_dry_run():
        return
    files = _caption_files(st, result)
    rows = [{"match": e["match"], **({"hidden": True} if e.get(HIDE) else {"new": e["text"]}), "n": 0, "old": [],
             "from": e["source"]} for e in st.caption_texts]
    listed = []
    for path in files:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        tail = text[len(text.rstrip()):]
        parts = caption_sentences(text.rstrip())
        kept = []
        for sentence, sep in parts:
            new = sentence
            for e, row in zip(st.caption_texts, rows):
                if _pattern(e["match"]).fullmatch(sentence):
                    row["n"] += 1
                    row["old"].append(sentence)
                    new = None if e.get(HIDE) else e["text"]
            if new is None:
                if not sep.strip(" \t") == "" and kept:       # a hidden sentence that ended a paragraph
                    kept[-1] = (kept[-1][0], sep)
                continue
            kept.append((new, sep))
        if st.caption_texts and kept != parts:
            body = "".join(s_ + sep for s_, sep in kept[:-1]) + (kept[-1][0] if kept else "")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body + (tail or "\n"))
        listed.append({"caption": path, "sentences": [s_ for s_, _ in kept]})
    if st.list_caption:
        for f in listed:
            echo(f"sentences of {f['caption']}:")
            for s_ in f["sentences"]:
                echo("  " + s_)
        if not listed:
            echo(f"no caption to list: `cartoagent {st.command}` wrote no caption file")
        if isinstance(result, dict):
            result["caption_sentences"] = listed
    if st.caption_texts and isinstance(result, dict):
        result["caption_texts"] = rows
    missed = [e for e, row in zip(st.caption_texts, rows) if e["must"] and not row["n"]]
    if missed:
        names = ", ".join(f"'{e['match']}' ({e['source']})" for e in missed)
        if not files:
            raise UserFixableError(f"the caption rewording of {names} met no caption: `cartoagent {st.command}` "
                                   "wrote no caption file here")
        was = "; ".join(f"'{s_[:70]}{'...' if len(s_) > 70 else ''}'" for f in listed for s_ in f["sentences"])
        raise UserFixableError(
            f"the caption rewording of {names} matched no sentence of the caption (the other rewordings were "
            f"applied). Give the whole sentence, with * for a part, e.g. 'By those calls*'. The sentences: {was}. "
            "--list-caption prints them in full")


# ---------------------------------------------------------------- a caption template (--caption-file)

class _Unfit(Exception):
    """A field whose value cannot be written as text (a mapping, a list of mappings)."""


def field_value(v):
    """A value as the text a template gets: a number as written (89.0 -> 89), yes / no, nothing for None, a list
    of plain values joined with ', '. A mapping or a list of them raises _Unfit."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    if isinstance(v, (int, str)):
        return str(v)
    if isinstance(v, (list, tuple)):
        if any(isinstance(x, (dict, list, tuple)) for x in v):
            raise _Unfit
        return ", ".join(field_value(x) for x in v)
    if isinstance(v, dict):
        raise _Unfit
    return str(v)


def _leaves(prefix, v, out):
    """{name: value} of every field below `prefix`: a mapping by its keys, a list that holds lists or mappings by
    the place of each item (from 1)."""
    if isinstance(v, dict):
        for k, x in v.items():
            _leaves(f"{prefix}.{k}", x, out)
    elif isinstance(v, (list, tuple)) and any(isinstance(x, (dict, list, tuple)) for x in v):
        for i, x in enumerate(v, 1):
            _leaves(f"{prefix}.{i}", x, out)
    else:
        out[prefix] = v
    return out


_MISSING = object()


def _dig(root, parts):
    """The value at the dotted path `parts` below `root` (a key may itself hold dots; a list item is its place,
    from 1), or _MISSING."""
    v, i = root, 0
    while i < len(parts):
        if isinstance(v, dict):
            for j in range(len(parts), i, -1):
                k = ".".join(parts[i:j])
                if k in v:
                    v, i = v[k], j
                    break
            else:
                return _MISSING
        elif (isinstance(v, (list, tuple)) and parts[i].isascii() and parts[i].isdigit()
              and 1 <= int(parts[i]) <= len(v)):
            v, i = v[int(parts[i]) - 1], i + 1
        else:
            return _MISSING
    return v


def caption_fields(caption, params, result):
    """{field: value} of one caption: caption, sentence.N, params.* and result.* (as _leaves names them)."""
    out = {}
    if caption is not None:
        out["caption"] = caption
        for i, (s, _) in enumerate(caption_sentences(caption), 1):
            out[f"sentence.{i}"] = s
    _leaves("params", params or {}, out)
    _leaves("result", result or {}, out)
    return {k: v for k, v in out.items() if k not in ("params", "result")}


def _field_names(fields, limit=80):
    names = list(fields)
    sentences = [n for n in names if n.startswith("sentence.")]
    shown = [n for n in names if not n.startswith("sentence.")]
    if sentences:
        shown.insert(1 if "caption" in shown else 0,
                     sentences[0] if len(sentences) == 1 else f"sentence.1 to {sentences[-1]}")
    more = len(shown) - limit
    return ", ".join(shown[:limit]) + (f" ... and {more} more" if more > 0 else "")


def fill_template(parts, caption, params, result):
    """The template filled for one caption, or (None, [problems])."""
    out, problems = [], []
    sentences = caption_sentences(caption) if caption is not None else []
    for kind, s in parts:
        if kind == "text":
            out.append(s)
            continue
        first, _, rest = s.partition(".")
        if first == "caption":
            out.append(caption or "")
            continue
        if first == "sentence":
            n = int(rest)
            if n > len(sentences):
                problems.append(f"{{{s}}}: the caption has {len(sentences)} sentence(s)")
            else:
                out.append(sentences[n - 1][0])
            continue
        v = _dig(params if first == "params" else result, [p for p in rest.split(".")])
        if v is _MISSING:
            problems.append(f"{{{s}}} is not a field of this figure")
            continue
        try:
            out.append(field_value(v))
        except _Unfit:
            inner = list(_leaves(s, v, {}))[:6]
            problems.append(f"{{{s}}} holds several values; name one inside it"
                            + (f", e.g. {', '.join('{' + n + '}' for n in inner)}" if inner else ""))
    return ("".join(out), []) if not problems else (None, problems)


def _fill_captions(st, result, own):
    """--caption-file: each caption file the command wrote replaced by the template with its fields filled, and
    --list-caption-fields. The result gains `caption_file` and `caption_fields`."""
    from cartoagent import tools
    from cartoagent.cli import echo
    cf = st.caption_file
    if not (cf or st.list_caption_fields) or tools.is_dry_run():
        return
    files = _caption_files(st, result)
    captions = []
    for path in files:
        with open(path, encoding="utf-8") as fh:
            captions.append((path, fh.read().rstrip()))
    if st.list_caption_fields:
        listed = []
        for path, cap in captions or [(None, None)]:
            fields = caption_fields(cap, st.params, own)
            echo(f"caption fields of {path}:" if path else
                 f"fields (`cartoagent {st.command}` wrote no caption file, so there is no {{caption}} or "
                 "{sentence.N}):")
            for name, v in fields.items():
                try:
                    text = field_value(v)
                except _Unfit:           # an empty mapping: nothing inside it to name
                    continue
                text = " ".join(text.split())
                echo(f"  {{{name}}} = {text[:100]}{'...' if len(text) > 100 else ''}")
            listed.append({"caption": path, "fields": {k: v for k, v in fields.items()
                                                       if not isinstance(v, dict)}})
        if isinstance(result, dict):
            result["caption_fields"] = listed
    if not cf:
        return
    if not captions:
        coloc_none = getattr(st.args, "caption", None) == "none"
        if not cf["must"]:
            log.info("%s: `cartoagent %s` wrote no caption file; the caption template is not used here",
                     cf["source"], st.command)
            return
        opt = "--caption-file" if cf["source"] == "command line" else f"`{CAPTION_FILE_KEY}:` of {cf['source']}"
        if coloc_none:
            raise UserFixableError(f"{opt} fills the caption file, but --caption none writes none; drop --caption "
                                   "none (or give --caption full or figure), or drop the caption template")
        raise UserFixableError(f"{opt}: `cartoagent {st.command}` writes no caption file, so there is no caption "
                               "to fill; drop the caption template for this command (under `all:` in a spec it "
                               "is skipped where there is no caption)")
    filled, problems = [], []
    for path, cap in captions:
        text, bad = fill_template(cf["parts"], cap, st.params, own)
        if bad:
            fields = caption_fields(cap, st.params, own)
            problems.append(f"{'; '.join(bad)}. The fields of {path}: {_field_names(fields)}")
        filled.append((path, text))
    if problems:
        raise UserFixableError(
            f"the caption template {cf['given']} ({cf['source']}): " + " | ".join(problems)
            + ". The caption was left as the command wrote it; --list-caption-fields prints every field with its "
            "value")
    for path, text in filled:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.rstrip("\n") + "\n")
    if isinstance(result, dict):
        result["caption_file"] = cf["given"]


def _text_line(t):
    head = f"[{t['gid']}] " if t.get("gid") else ""
    tail = "" if t["rewordable"] else "  (cannot be reworded)"
    if t.get("kind") == "tick label":
        tail = "  (tick label: the text can be reworded, not its size or colour)"
    new = f"  -> {t['reworded_to']!r}" if t.get("reworded_to") else "  (hidden)" if t.get("hidden") else ""
    return f"{head}{t['pt']:g} pt  {t['text']!r}{new}{tail}"


def _caption_lines(st):
    """One line at the end of each caption file the command wrote beside a figure whose text was reworded."""
    for prefix, lines in st.captions.items():
        if not lines:
            continue
        stem = str(prefix)
        tries = [stem + ".caption.md"]
        if "." in os.path.basename(stem):
            tries.append(stem.rsplit(".", 1)[0] + ".caption.md")
        for cand in tries:
            try:
                if os.path.isfile(cand) and os.path.getmtime(cand) >= st.started - 1:
                    with open(cand) as fh:
                        ends = fh.read().endswith("\n")
                    with open(cand, "a") as fh:
                        fh.write(("\n" if ends else "\n\n") + "Text reworded on the figure after it was drawn: "
                                 + "; ".join(dict.fromkeys(lines)) + ".\n")
                    break
            except OSError as e:
                log.warning("the caption %s does not list the rewordings: %s", cand, e)


# ================================================================ rewording the text of a figure

def _pattern(match):
    return re.compile(".*".join(re.escape(part) for part in str(match).split("*")), re.S)


def _math(text):
    """The text as a plot draws it (log₂ as a subscript in the figure's own font, a literal \\n as a line break)."""
    try:
        from cartoagent.commands.plot import math_text
        return math_text(text)
    except Exception:   # noqa: BLE001 - the text as written
        return str(text)


_SMALL = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+−0123456789+−"))


def _bare(text):
    """A text as it reads: a math part without its markup (log$_\\mathregular{2}$ and log₂ are both log2)."""
    s = re.sub(r"\$([^$]*)\$", lambda m: re.sub(r"\\[A-Za-z]+|[{}_^]", "", m.group(1)), str(text))
    return "".join(_SMALL.get(ch, ch) for ch in s)


def _hits(entry, text, gid=None):
    cache = entry.get("_rx")
    if cache is None:
        forms = dict.fromkeys([entry["match"], _math(entry["match"]), _bare(entry["match"])])
        cache = entry["_rx"] = [_pattern(m) for m in forms]
    bare = _bare(text) if isinstance(text, str) else None
    return any(rx.fullmatch(c) for rx in cache for c in dict.fromkeys((gid, text, bare))
               if isinstance(c, str) and c)


def _figure_texts(fig):
    """[(Text artist, kind, axis)] of the texts a figure draws: kind 'text', 'tick label' or 'axis offset'."""
    import matplotlib.text as mtext
    ticks, off, hidden = {}, set(), set()
    for ax in fig.axes:
        shown = ax.get_visible() and ax.axison
        for axis in (getattr(ax, n) for n in ("xaxis", "yaxis", "zaxis") if hasattr(ax, n)):
            on = shown and axis.get_visible()
            try:
                drawn = axis._update_ticks()
            except Exception:   # noqa: BLE001 - an axis that cannot place its ticks draws none
                drawn = []
            for tick in axis.get_major_ticks() + axis.get_minor_ticks():
                for lab in (tick.label1, tick.label2):
                    if on and tick in drawn and tick.get_visible():
                        ticks[id(lab)] = axis
                    else:
                        hidden.add(id(lab))
            if on:
                off.add(id(axis.offsetText))
            else:
                hidden.update((id(axis.label), id(axis.offsetText)))
    out = []
    for t in fig.findobj(mtext.Text):
        if id(t) in hidden and id(t) not in ticks:
            continue
        if (not t.get_visible() or not str(t.get_text()).strip()) and not (
                getattr(t, "_figspec", None) or {}).get("hidden"):
            continue
        ax = getattr(t, "axes", None)
        if ax is not None and not ax.get_visible():
            continue
        kind = "tick label" if id(t) in ticks else "axis offset" if id(t) in off else "text"
        out.append((t, kind, ticks.get(id(t))))
    return out


def _tick_formatter():
    from matplotlib.ticker import Formatter

    class Reworded(Formatter):
        """A tick formatter that gives the labels of another one, some of them reworded."""

        def __init__(self, inner):
            self.inner = inner
            self.table = {}          # old text -> (new text, index of the rewording)
            self.last = []           # the labels the inner formatter gave last

        def _new(self, s):
            self.last.append(s)
            return self.table[s][0] if s in self.table else s

        def __call__(self, x, pos=None):
            return self._new(self.inner(x, pos))

        def format_ticks(self, values):
            self.last = []
            return [self._new(s) for s in self.inner.format_ticks(values)]

        def set_axis(self, axis):
            self.axis = axis
            self.inner.set_axis(axis)

        def set_locs(self, locs):
            self.locs = locs
            self.inner.set_locs(locs)

        def get_offset(self):
            return self.inner.get_offset()

        def format_data(self, value):
            return self.inner.format_data(value)

        def format_data_short(self, value):
            return self.inner.format_data_short(value)

    return Reworded


def _reword_ticks(st, axis):
    """Reword the tick labels of one axis through its formatters. Returns [(old, new or None, entry index)] of
    the labels it draws."""
    out = []
    Reworded = None
    for which in (axis.major, axis.minor):
        fmt = which.formatter
        wrapped = type(fmt).__name__ == "Reworded" and hasattr(fmt, "table")
        if wrapped:
            olds = list(dict.fromkeys(fmt.last))
        else:
            ticks = axis.get_major_ticks() if which is axis.major else axis.get_minor_ticks()
            olds = list(dict.fromkeys(str(t.label1.get_text()) or str(t.label2.get_text()) for t in ticks))
        table = dict(fmt.table) if wrapped else {}
        for old in olds:
            if not old.strip() or old in table:
                continue
            for i, e in enumerate(st.texts):
                if not _hits(e, old):
                    continue
                if set(e) & set(TEXT_FIELDS[1:]):     # a tick label takes a new text only: this entry passes it by
                    st.tick_only.add(i)
                    continue
                table[old] = ("" if e.get(HIDE) else _math(e["text"]), i)
                break
        if table and not wrapped:
            Reworded = Reworded or _tick_formatter()
            new = Reworded(fmt)
            new.set_axis(axis)
            which.formatter = new
            fmt = new
            wrapped = True
        if wrapped:
            fmt.table = table
            axis.stale = True
            try:
                axis._update_ticks()
            except Exception:   # noqa: BLE001
                pass
            out += [(old, *table.get(old, (None, None))) for old in dict.fromkeys(fmt.last or olds)]
        else:
            out += [(old, None, None) for old in olds if old.strip()]
    return out


def _width(t, fig):
    try:
        return float(t.get_window_extent(fig.canvas.get_renderer()).width)
    except Exception:   # noqa: BLE001 - a text that cannot be measured is not warned about
        return None


def _reword(st, t, fig):
    """Apply every matching rewording to one Text artist, once. Returns its mark ({old, entries, w0}) or None."""
    mark = getattr(t, "_figspec", None)
    if mark is not None:
        return mark
    old = str(t.get_text())
    gid = t.get_gid()
    idx = [i for i, e in enumerate(st.texts) if _hits(e, old, gid)]
    if not idx:
        return None
    mark = {"old": old, "entries": idx, "w0": _width(t, fig), "counted": False}
    dx = dy = 0.0
    for i in idx:
        e = st.texts[i]
        if e.get(HIDE):
            t.set_visible(False)
            mark["hidden"] = True
        if "text" in e:
            t.set_text(_math(e["text"]))
        if "pt" in e:
            t.set_fontsize(e["pt"])
        if "color" in e:
            t.set_color(e["color"])
        if "weight" in e:
            t.set_fontweight(e["weight"])
        dx, dy = dx + e.get("dx_mm", 0.0), dy + e.get("dy_mm", 0.0)
    if dx or dy:
        from matplotlib.transforms import ScaledTranslation
        t.set_transform(t.get_transform() + ScaledTranslation(dx / 25.4, dy / 25.4, fig.dpi_scale_trans))
    t._figspec = mark
    return mark


def apply(fig, final=False, prefix=None, clip=False, page=None):
    """Reword the texts of a figure as the active spec says (nothing without one). Called before every save
    (final=True, with the output prefix: the matches are then counted, listed for --list-texts and checked) and
    before every measuring of a figure that is laid out again, so that the layout is measured with the texts it
    will be saved with. A text is reworded once, however often this is called. clip: the figure is saved at its
    own size, so a text that reaches beyond it is cut (warned about); page: the box that is saved when it is not
    the figure's own (a matplotlib Bbox in inches, e.g. with the legends of `plot panel` below the figure)."""
    st = active()
    if st is None or not (st.texts or st.list_texts):
        return
    found = _figure_texts(fig)
    listed, lines = [], []
    done = set()
    for axis in dict.fromkeys(a for _, kind, a in found if kind == "tick label"):
        rows = _reword_ticks(st, axis)
        # the formatter also names the ticks beyond the ends of the axis, which are not drawn
        shown = {str(t.get_text()) for t, kind, a in found if kind == "tick label" and a is axis}
        for old, new, i in rows:
            if new != "" and (old if new is None else new) not in shown:     # (a hidden label is not shown)
                continue
            if final:
                listed.append({"gid": None, "text": old, "pt": None, "kind": "tick label", "rewordable": True,
                               "axis": axis, **({"reworded_to": new} if new is not None else {}),
                               **({"hidden": True} if new == "" else {})})
                if i is not None:
                    _count(st, i, old, new, lines)
    marks = []
    for t, kind, axis in found:
        if kind == "tick label":
            if final:
                for row in listed:
                    if row.get("axis") is axis and row["pt"] is None and str(t.get_text()) in (
                            row["text"], row.get("reworded_to")):
                        row["pt"] = round(float(t.get_fontsize()), 2)
            continue
        mark = _reword(st, t, fig) if kind == "text" and st.texts else None
        if mark is not None:
            marks.append((t, mark))
        if final and id(t) not in done:
            done.add(id(t))
            row = {"gid": t.get_gid() or None, "text": mark["old"] if mark else str(t.get_text()),
                   "pt": round(float(t.get_fontsize()), 2), "kind": kind, "rewordable": kind == "text"}
            if mark is not None and mark.get("hidden"):
                row["hidden"] = True
            elif mark is not None and str(t.get_text()) != mark["old"]:
                row["reworded_to"] = str(t.get_text())
            listed.append(row)
    if not final:
        return
    st.saved += 1
    for row in listed:
        row.pop("axis", None)
        if row["pt"] is None:
            row["pt"] = 0.0
        said = (f"[{row['gid']}] " if row["gid"] else "") + repr(row["text"])
        if said not in st.seen:
            st.seen.append(said)
    if marks:
        try:
            fig.canvas.draw()
        except Exception:   # noqa: BLE001 - the save draws it
            pass
    for t, mark in marks:
        if not mark["counted"]:
            mark["counted"] = True
            for i in mark["entries"]:
                _count(st, i, mark["old"], "" if mark.get("hidden") else str(t.get_text()), lines)
        if not mark.get("hidden"):
            _warn_size(st, t, mark, fig, clip, page)
    if st.list_texts:
        st.figures.append({"figure": str(prefix) if prefix is not None else None, "texts": listed})
    if lines and prefix is not None:
        st.captions.setdefault(str(prefix), []).extend(lines)


def _count(st, i, old, new, lines):
    st.total[i] += 1
    b = st.batch[i]
    b["n"] += 1
    if old not in b["old"]:
        b["old"].append(old)
    if new not in b["new"]:
        b["new"].append(new)
    if new == "" and st.texts[i].get(HIDE):
        lines.append(f"\"{old}\" taken off")
    elif old != new:
        lines.append(f"\"{old}\" -> \"{new}\"")


def _warn_size(st, t, mark, fig, clip, page=None):
    w1 = _width(t, fig)
    key = (mark["old"], tuple(mark["entries"]))
    if w1 is None or key in st.warned:
        return
    mm = 25.4 / fig.dpi
    if mark["w0"] is not None and w1 > mark["w0"] + 1.0:
        st.warned.add(key)
        log.warning("the text %r is %.1f mm wide where %r was %.1f mm: the figure was laid out for the old text; "
                    "look at what is beside it", str(t.get_text()), w1 * mm, mark["old"], mark["w0"] * mm)
    if clip:
        try:
            bb = t.get_window_extent(fig.canvas.get_renderer())
            if page is None:
                page = fig.bbox
            else:                       # inches -> the pixels the text is measured in
                from matplotlib.transforms import Bbox
                page = Bbox([[page.x0 * fig.dpi, page.y0 * fig.dpi], [page.x1 * fig.dpi, page.y1 * fig.dpi]])
            if bb.x0 < page.x0 - 1 or bb.x1 > page.x1 + 1 or bb.y0 < page.y0 - 1 or bb.y1 > page.y1 + 1:
                st.warned.add(key)
                log.warning("the text %r reaches beyond the edge of the figure and is cut there; shorten it, or "
                            "give the figure more room (a wider figure, --trim)", str(t.get_text()))
        except Exception:   # noqa: BLE001
            pass


# ================================================================ the Record

def _plain(v):
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    return str(v)


def for_record(inputs, params):
    """(inputs, params) of a Record with what the active spec gave: `params.spec` = {files, set, values:
    {option: {value, from}}, texts: [{match, old, new, n}]} and `inputs.spec` = [{file}] (the spec files, and
    every file an option value from a spec or --set names, also as a part of `LAYER:file`; tools hashes them).
    Unchanged without spec options. The params are also kept for the {params.NAME} fields of a caption template.
    A figure saved on a dark page (--page dark, cartoagent.page) gets `params.page: dark`; a light page adds nothing."""
    from cartoagent import page
    if page.active() == "dark" and isinstance(params, dict):
        params = dict(params, page="dark")
    st = active()
    if st is not None and isinstance(params, dict):
        from cartoagent import tools
        st.params.update(_plain(tools.json_safe(params)))
    if st is None or not st.recorded:
        return inputs, params
    texts = []
    for e, b in zip(st.texts, st.batch):
        row = {"match": e["match"], "old": b["old"][0] if len(b["old"]) == 1 else list(b["old"]),
               "new": b["new"][0] if len(b["new"]) == 1 else list(b["new"]), "n": b["n"], "from": e["source"]}
        row.update({f: e[f] for f in TEXT_FIELDS[1:] if f in e})
        if e.get(HIDE):
            row["hidden"] = True
        texts.append(row)
        b.update(n=0, old=[], new=[])
    cap = [{"match": e["match"], **({"hidden": True} if e.get(HIDE) else {"new": e["text"]}), "from": e["source"]}
           for e in st.caption_texts]
    spec = {"files": list(st.files), "set": list(st.sets),
            # what a spec or --set gave, and an option of the command line where it won over one of them
            "values": {e["key"]: {"value": _plain(e["value"]), "from": e["from"]} for e in st.values.values()
                       if e["from"] != "command line" or e.get("over")},
            "texts": texts}
    if cap:                                  # recorded only when given
        spec["caption_texts"] = cap
    if st.caption_file:
        spec["caption_file"] = st.caption_file["given"]
    files = [{"file": f} for f in st.files]
    if st.caption_file:                      # its checksum: an edited template makes the item out of date
        files.append({"file": st.caption_file["path"], "option": CAPTION_FILE_KEY})
    for e in st.values.values():
        if e["from"] == "command line":
            continue
        for v in (e["value"] if isinstance(e["value"], (list, tuple)) else [e["value"]]):
            if not isinstance(v, str) or not v or len(v) > 1024 or "\n" in v:
                continue
            # the value itself, or a part of `LAYER:file`, `name=file`, `a.tsv,b.tsv`
            for part in dict.fromkeys([v] + re.split(r"[,:=]", v)):
                if part and os.path.isfile(part) and {"file": part, "option": e["key"]} not in files:
                    files.append({"file": part, "option": e["key"]})
    params = dict(params or {}, spec=spec)
    if inputs is None or isinstance(inputs, dict):
        inputs = dict(inputs or {}, spec=files)
    return inputs, params


# ================================================================ --dump-spec

def _scalar(v):
    import json
    import yaml
    if isinstance(v, dict):
        return "{" + ", ".join(f"{_scalar(k)}: {_scalar(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_scalar(x) for x in v) + "]"
    if isinstance(v, str) and "\n" in v:      # a text of several lines stays on one line, in double quotes (\n)
        return json.dumps(v, ensure_ascii=False)
    return yaml.safe_dump(v, default_flow_style=True, width=10 ** 6, allow_unicode=True,
                          sort_keys=False).replace("\n...", "").strip()


def _number_or_text(s):
    """A typed text as the value a spec holds: a number when it reads back as the same text, else the text."""
    if not isinstance(s, str):
        return _plain(s)
    try:
        v = _yaml(s)
    except Exception:   # noqa: BLE001
        return s
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and str(v) == s else s


def spec_text(st, base=None):
    """The spec file that gives `st` again: one command section, a comment per value saying where it came from.
    base: the folder the spec file is written to (a caption template's path is written relative to it)."""
    some = st.values or st.texts or st.caption_texts or st.caption_file
    lines = [f"# figure spec of `cartoagent {st.command}`, written by --dump-spec: the options given on that",
             "# command line. The arguments, --out and the options that say which data is read are not kept.",
             f"{SPEC_KEY}: {VERSION}", f"{st.command}:" + ("" if some else " {}")]
    for e in st.values.values():
        raw = e["raw"]
        value = [_number_or_text(x) for x in raw] if isinstance(raw, (list, tuple)) else _number_or_text(raw)
        lines.append(f"  {e['key']}: {_scalar(value)}  # {e['from']}")
    if st.texts:
        lines.append("  texts:")
        for e in st.texts:
            entry = {k: e[k] for k in ("match", *TEXT_FIELDS, HIDE) if k in e}
            lines.append(f"    - {_scalar(entry)}  # {e['source']}")
    if st.caption_texts:
        lines.append(f"  {CAPTION_KEY}:")
        for e in st.caption_texts:
            entry = {k: e[k] for k in ("match", "text", HIDE) if k in e}
            lines.append(f"    - {_scalar(entry)}  # {e['source']}")
    if st.caption_file:
        path = st.caption_file["path"]
        if not os.path.isabs(os.path.expanduser(str(st.caption_file["given"]))):
            # given relative: written relative to the spec written here, as a spec file's paths are read
            path = os.path.relpath(os.path.abspath(path), os.path.abspath(base or os.getcwd()))
        lines.append(f"  {CAPTION_FILE_KEY}: {_scalar(path)}  # {st.caption_file['source']}")
    return "\n".join(lines) + "\n"


def _dump(st, target):
    from cartoagent.cli import echo
    if target == "-":
        text = spec_text(st)
        echo(text.rstrip("\n"))
        return {"spec": None, "spec_text": text, "command": st.command}
    p = Path(os.path.expanduser(str(target)))
    text = spec_text(st, base=str(p.parent))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    echo(str(p))
    return {"spec": str(p), "spec_text": text, "command": st.command}


# ================================================================ `cartoagent spec check | keys`

def keys_of(parser, command):
    """The options of a figure command that a spec may set: [{name, type, default, choices, help}]."""
    parsers = figure_parsers(parser)
    command = " ".join(str(command).split())
    if command.startswith("cartoagent "):
        command = command[len("cartoagent "):]
    if command not in parsers:
        close = difflib.get_close_matches(command, sorted(parsers), n=4, cutoff=0.4)
        raise UserFixableError(f"'{command}' is not a figure command"
                               + (f"; close: {', '.join(close)}" if close else "")
                               + f". The figure commands: {', '.join(sorted(parsers))}")
    leaf = parsers[command]
    rows = []
    for a in leaf._actions:
        if not a.option_strings or not _settable(a):
            continue
        if a.nargs == 0:
            kind = "count" if isinstance(a, argparse._CountAction) else "switch (true / false)"
        else:
            kind = getattr(a.type, "__name__", None) or "text"
            kind = {"float": "number", "int": "whole number", "stripped": "text"}.get(kind, kind)
            if isinstance(a, argparse._AppendAction) or a.nargs not in (None, "?"):
                kind = f"list of {kind}"
        try:
            text = " ".join(leaf._get_formatter()._expand_help(a).split()) if a.help else ""
        except Exception:   # noqa: BLE001 - the help as written
            text = " ".join(str(a.help or "").split())
        rows.append({"name": _name(a), "type": kind, "default": _plain(a.default),
                     "choices": [_plain(c) for c in a.choices] if a.choices else None, "help": text})
    return command, rows


def check_file(parser, path, command=None):
    """Problems of one spec file, as a list of sentences (empty: none). Every section is checked against its
    command; `all:` against `command` when given, else against every figure command that has the key (a key no
    figure command has is a problem)."""
    figs = figure_parsers(parser)
    chains = {}
    for words, leaf in leaves(parser):
        if is_figure_command(words):
            chain, p = [parser], parser
            for w in words:
                p = _subparsers(p)[w]
                chain.append(p)
            chains[" ".join(words)] = chain
    try:
        data = read_file(path, set(figs))
    except UserFixableError as e:
        return [str(e)], {}
    problems, sections = [], {}

    def one(cmd, key, raw, where, lenient):
        try:
            hit = _lookup(chains[cmd], cmd, key, where, lenient=lenient)
            if hit is not None and raw is not None:
                typed(chains[cmd][-1], hit[0], hit[1], raw, where.replace(": under", f": '{key}' under", 1))
            return hit is not None
        except UserFixableError as e:
            problems.append(str(e))
            return None

    for sec, section in data.items():
        keys = [k for k in section if k not in ("texts", CAPTION_KEY, CAPTION_FILE_KEY)]
        sections[sec] = {"options": len(keys), "texts": len(section.get("texts") or [])}
        where = f"{path}: under '{sec}'"
        if section.get(CAPTION_FILE_KEY) is not None:
            sections[sec]["caption_file"] = section[CAPTION_FILE_KEY]
            try:
                read_template(_spec_relative(path, section[CAPTION_FILE_KEY]),
                              f"the caption template ('{CAPTION_FILE_KEY}' under '{sec}')")
            except UserFixableError as e:
                problems.append(f"{path}: {e}")
        for key in keys:
            raw = section[key]
            if sec != "all":
                one(sec, key, raw, where, False)
                continue
            n = len(problems)
            has = [c for c in chains if _key(key) in _options(chains[c][-1])]
            if has and command:
                if one(command, key, raw, where, True) is False:
                    sections[sec].setdefault("skipped", []).append(key)
            else:
                if not has:
                    names = sorted({n_ for c in chains for n_, (a, _) in _options(chains[c][-1]).items()
                                    if _settable(a)})
                    close = difflib.get_close_matches(_key(key), names, n=4, cutoff=0.5)
                    problems.append(f"{where}: '{key}' is not an option of any figure command"
                                    + (f"; close: {', '.join(close)}" if close else ""))
                    continue
                ok = False
                first = None
                for c in has:
                    before = len(problems)
                    if one(c, key, raw, where, True):
                        ok = True
                    first = first or (problems[before] if len(problems) > before else None)
                    del problems[before:]
                if not ok and first:
                    problems.insert(n, first)
    return problems, sections
