import re
import unicodedata

class TextNormalizer:
    CHAR_MAP = {
        # Latin-1 Supplement block
        'À': 'A', 'Á': 'A', 'Â': 'A', 'Ã': 'A', 'Ä': 'A', 'Å': 'A', 'Æ': 'AE',
        'Ç': 'C', 'È': 'E', 'É': 'E', 'Ê': 'E', 'Ë': 'E', 'Ì': 'I', 'Í': 'I',
        'Î': 'I', 'Ï': 'I', 'Ð': 'D', 'Ñ': 'N', 'Ò': 'O', 'Ó': 'O', 'Ô': 'O',
        'Õ': 'O', 'Ö': 'O', 'Ø': 'O', 'Ù': 'U', 'Ú': 'U', 'Û': 'U', 'Ü': 'U',
        'Ý': 'Y', 'ß': 'ss', 'à': 'a', 'á': 'a', 'â': 'a', 'ã': 'a', 'ä': 'a',
        'å': 'a', 'æ': 'ae', 'ç': 'c', 'è': 'e', 'é': 'e', 'ê': 'e', 'ë': 'e',
        'ì': 'i', 'í': 'i', 'î': 'i', 'ï': 'i', 'ñ': 'n', 'ò': 'o', 'ó': 'o',
        'ô': 'o', 'õ': 'o', 'ö': 'o', 'ø': 'o', 'ù': 'u', 'ú': 'u', 'û': 'u',
        'ü': 'u', 'ý': 'y', 'ÿ': 'y',

        # Latin Extended-A block
        'Ā': 'A', 'ā': 'a', 'Ă': 'A', 'ă': 'a', 'Ą': 'A', 'ą': 'a',
        'Ć': 'C', 'ć': 'c', 'Ĉ': 'C', 'ĉ': 'c', 'Ċ': 'C', 'ċ': 'c', 'Č': 'C', 'č': 'c',
        'Ď': 'D', 'ď': 'd', 'Đ': 'D', 'đ': 'd',
        'Ē': 'E', 'ē': 'e', 'Ĕ': 'E', 'ĕ': 'e', 'Ė': 'E', 'ė': 'e',
        'Ę': 'E', 'ę': 'e', 'Ě': 'E', 'ě': 'e',
        'Ĝ': 'G', 'ĝ': 'g', 'Ğ': 'G', 'ğ': 'g', 'Ġ': 'G', 'ġ': 'g', 'Ģ': 'G', 'ģ': 'g',
        'Ĥ': 'H', 'ĥ': 'h', 'Ħ': 'H', 'ħ': 'h',
        'Ĩ': 'I', 'ĩ': 'i', 'Ī': 'I', 'ī': 'i', 'Ĭ': 'I', 'ĭ': 'i',
        'Į': 'I', 'į': 'i', 'İ': 'I', 'ı': 'i',
        'Ĵ': 'J', 'ĵ': 'j',
        'Ķ': 'K', 'ķ': 'k', 'ĸ': 'k',
        'Ĺ': 'L', 'ĺ': 'l', 'Ļ': 'L', 'ļ': 'l', 'Ľ': 'L', 'ľ': 'l', 'Ŀ': 'L', 'ŀ': 'l',
        'Ł': 'L', 'ł': 'l',

        # Currency symbols
        '€': 'EUR', '£': 'GBP', '¥': 'JPY',

        # Other symbols and quotes
        '©': '(c)', '®': '(r)', '™': 'TM',
        '‘': "'", '’': "'", '‚': "'", '‛': "'", '“': '"', '”': '"', '„': '"', '‟': '"',
        '†': '+', '‡': '+', '‰': '/1000', '‱': '/10000', '′': "'", '″': '"',
        '¡': '!', '¿': '?', '·': '.', '…': '...', '¦': '|', '¬': '-', '¯': '-',
        '´': "'", '¸': ',', '¶': 'P', '‑': '-', '‒': '-', '–': '-', '—': '-', '―': '-'
    }

    @classmethod
    def to_ascii(cls, text: str) -> str:
        if not text:
            return ""
        result = unicodedata.normalize('NFD', text)
        result = ''.join(cls.CHAR_MAP.get(c, c) for c in result)
        result = ''.join(c for c in result if unicodedata.category(c) != 'Mn')
        result = ''.join(c for c in result if 32 <= ord(c) <= 126)
        return result

    @classmethod
    def is_latin_only(cls, s: str) -> bool:
        normalized = cls.to_ascii(s)
        return not bool(re.search(r'[^A-Za-z0-9.,\'"\-:{}\[\]()\/&@#%;:!?_ ·]', normalized))

    @classmethod
    def has_non_latin_content(cls, profile: dict) -> bool:
        fields_to_check = []
        address = profile.get("miniprofile", {}).get("location", {}).get("address", "")
        if address:
            fields_to_check.append(cls.to_ascii(address))

        for exp in profile.get("experience", []):
            date1 = exp.get("date1")
            if date1:
                fields_to_check.append(cls.to_ascii(date1))

        return any(field and not cls.is_latin_only(field) for field in fields_to_check)

