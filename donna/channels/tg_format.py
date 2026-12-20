"""Donna's Markdown → the HTML Telegram shows formatted (`parse_mode: "HTML"`), and the reply style she is asked for.

Telegram's HTML allows only a few tags (b, i, u, s, code, pre, a, blockquote, tg-spoiler) and refuses a message whose
tags don't nest, so everything else is escaped, and the adapter sends the plain text again when Telegram still says no.
"""
from __future__ import annotations

import html
import re

# What the model is told on Telegram (TurnContext.style; the owner, teammates and groups).
STYLE = (
    "FORMAT FOR TELEGRAM (this replaces any earlier rule about plain text or emojis; stay as brief as the content allows):\n"
    "- Write Markdown; it is shown formatted. **bold** for the key words: names, dates, numbers, the answer itself. `code` "
    "for IDs and commands. \"- \" bullets for a list (one idea per bullet, six at most). \"> \" to quote someone's words.\n"
    "- An answer with several parts starts with a title line: one fitting emoji and a few words in bold, like "
    "\"📋 **Grace Plastofab**\". Then short paragraphs or bullets, with an empty line between parts. A one-line answer "
    "stays one line with no title.\n"
    "- Emojis help people scan: ✅ done, ⏳ waiting, 📅 dates and meetings, 👤 people, ⚠️ problems, 💡 suggestions. One at the "
    "start of a line at most; never several in a row, never in the middle of a sentence.\n"
    "- No tables, no \"#\" headings, no long paragraphs, no closing line like \"Let me know\".\n"
    "- CHOICES ARE BUTTONS: whenever you offer what to do next, or ask something that has a few possible answers, do NOT "
    "list them as bullets. End the message with each choice on its own line in double square brackets, like\n"
    "[[Add a task]]\n[[Move to next stage]]\n"
    "Two to six choices, four words each at most. They are shown as buttons under your message, and a tap sends you "
    "exactly those words. Leave them out when there is nothing to pick."
)


def _inline(text: str) -> str:
    out = []
    for i, part in enumerate(re.split(r"(`[^`\n]+`)", text)):
        if i % 2:                                   # `code`: shown as written
            out.append(f"<code>{html.escape(part[1:-1], quote=False)}</code>")
            continue
        s = html.escape(part, quote=True)
        s = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", r'<a href="\2">\1</a>', s)
        s = re.sub(r"\*\*(?!\s)(.+?)(?<!\s)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<![\w_])__(?!\s)(.+?)(?<!\s)__(?![\w_])", r"<b>\1</b>", s)
        s = re.sub(r"(?<![\w*])\*(?![\s*])([^*\n]+?)(?<![\s*])\*(?![\w*])", r"<i>\1</i>", s)
        s = re.sub(r"(?<![\w_])_(?![\s_])([^_\n]+?)(?<![\s_])_(?![\w_])", r"<i>\1</i>", s)
        s = re.sub(r"~~(?!\s)(.+?)(?<!\s)~~", r"<s>\1</s>", s)
        s = re.sub(r"\|\|(?!\s)(.+?)(?<!\s)\|\|", r"<tg-spoiler>\1</tg-spoiler>", s)
        out.append(s)
    return "".join(out)


def to_html(markdown: str) -> str:
    """Headings become bold lines, "- " bullets become "•", "> " lines a quote block, ``` a code block."""
    out: list[str] = []
    code: list[str] | None = None
    quote: list[str] = []

    def end_quote() -> None:
        if quote:
            out.append("<blockquote>" + "\n".join(quote) + "</blockquote>")
            quote.clear()

    for line in (markdown or "").replace("\r\n", "\n").split("\n"):
        if line.strip().startswith("```"):
            if code is None:
                end_quote()
                code = []
            else:
                out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
                code = None
            continue
        if code is not None:
            code.append(line)
            continue
        if m := re.match(r"^\s*>\s?(.*)$", line):
            quote.append(_inline(m.group(1)))
            continue
        end_quote()
        if m := re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line):
            out.append("<b>" + _inline(m.group(1).replace("**", "")) + "</b>")
        elif re.match(r"^\s*([-*_])(?:\s*\1){2,}\s*$", line):
            out.append("———")
        elif m := re.match(r"^(\s*)[-*•]\s+(.*)$", line):
            out.append(("    ◦ " if len(m.group(1)) >= 2 else "• ") + _inline(m.group(2)))
        else:
            out.append(_inline(line))
    if code is not None:   # a code block that was never closed (the message was split there)
        out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
    end_quote()
    return "\n".join(out).strip()


def to_plain(markdown: str) -> str:
    """The same text without any marks: what is kept in Donna's own records, and sent when Telegram refuses the HTML."""
    text = re.sub(r"```\w*\n?", "", markdown or "")
    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", r"\1 (\2)", text)
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__|~~(.+?)~~|\|\|(.+?)\|\|", lambda m: next(g for g in m.groups() if g is not None), text)
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    text = re.sub(r"^[ \t]{0,3}#{1,6}[ \t]+", "", text, flags=re.M)
    text = re.sub(r"^([ \t]*)[-*][ \t]+", lambda m: ("    ◦ " if len(m.group(1)) >= 2 else "• "), text, flags=re.M)
    text = re.sub(r"(?<![\w*])\*(?![\s*])([^*\n]+?)(?<![\s*])\*(?![\w*])", r"\1", text)
    return text.strip()


def keyboard(options: list[str]) -> dict:
    """Reply buttons under a message: two in a row when they are short, else one per row. A tap sends the label back."""
    per_row = 2 if all(len(o) <= 18 for o in options) and len(options) > 2 else 1
    cells = [{"text": o[:60], "callback_data": f"r:{i}"} for i, o in enumerate(options)]
    return {"inline_keyboard": [cells[i:i + per_row] for i in range(0, len(cells), per_row)]}
