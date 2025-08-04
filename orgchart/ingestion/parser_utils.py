from datetime import datetime, timezone
import pycountry


class ParserUtils:

    @staticmethod
    def convert_to_valid_int_string(s: str) -> str:
        if s.isdigit():
            return s
        try:
            value = float(s)
            if value.is_integer():
                return str(int(value))
        except:
            pass
        return ""
    
    @staticmethod
    def is_valid_int(value: str) -> tuple[str, bool]:
        cleaned = ParserUtils.convert_to_valid_int_string(value)
        return cleaned, cleaned.isdigit() if cleaned else False

    @staticmethod
    def find_mapped_values(input_column_c: str, input_column_d: str) -> tuple[str, str]:
        c_cleaned, c_valid = ParserUtils.is_valid_int(input_column_c)
        if c_valid:
            return c_cleaned, input_column_d

        d_cleaned, d_valid = ParserUtils.is_valid_int(input_column_d)
        if d_valid:
            return d_cleaned, input_column_c

        return "", ""


    @staticmethod
    def get_uid(linkedin_url: str) -> str:
        # check if it is a valid linkedin url
        if 'linkedin.com/in/' in linkedin_url:
            part_after_in = linkedin_url.split('/in/')[1]
            uid = part_after_in.split('/')[0]
            return uid
        return ""

    @staticmethod
    def safe_date(year, month) -> str:
        try:
            year = int(year)
            month = int(month) if month else 1
            return f"{year:04d}-{month:02d}-01T00:00:00.000Z"
        except:
            return ""

    @staticmethod
    def convert_scraping_date(ms_timestamp):
        try:
            seconds = int(ms_timestamp) / 1000
            dt = datetime.fromtimestamp(seconds, tz=timezone.utc)
            return dt.isoformat().replace('+00:00', 'Z')
        except:
            return ""

    @staticmethod
    def get_country_code(country_name: str) -> str:
        if not country_name:
            return ""
        try:
            country = pycountry.countries.lookup(country_name)
            return country.alpha_2.lower()
        except LookupError:
            return ""

    @staticmethod
    def get_state_code(state_name: str, country_code: str = "US") -> str:
        if not state_name:
            return ""
        try:
            subdivisions = pycountry.subdivisions.get(country_code=country_code.upper())
            for subdiv in subdivisions:
                if subdiv.name.lower() == state_name.lower():
                    return subdiv.code.split("-")[1].lower()
        except:
            pass
        return ""