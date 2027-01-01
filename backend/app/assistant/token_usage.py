"""Exercise estimate: ceil(word length / 4), punctuation 1, plus message overhead."""

import unicodedata


def text_tokens(text: str) -> int:
    total = 0
    word_length = 0
    for char in text:
        category = unicodedata.category(char)
        if category[0] in {"L", "M", "N"} or char in {"_", "\u200c", "\u200d"}:
            word_length += 1
        else:
            total += (word_length + 3) // 4
            word_length = 0
            if not char.isspace():
                total += 1
    return total + (word_length + 3) // 4


def conversation_tokens(messages: list[str]) -> int:
    return 3 + sum(4 + text_tokens(message) for message in messages)
