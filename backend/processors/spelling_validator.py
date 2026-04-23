import unicodedata


class SpellingValidator:
    @staticmethod
    def validate(user_attempt: str, correct_word: str) -> bool:
        def normalize(s: str) -> str:
            s = s.lower().strip()
            s = unicodedata.normalize("NFKD", s)
            s = "".join(c for c in s if not unicodedata.combining(c))
            s = s.replace("-", "").replace(" ", "")
            return s

        return normalize(user_attempt) == normalize(correct_word)
