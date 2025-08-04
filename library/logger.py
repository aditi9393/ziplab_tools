import logging
import sys
import json
from typing import Any, Dict


class Logger:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(Logger, cls).__new__(cls)
            cls._instance._initialize()
        return cls._instance

    def _initialize(self):
        self.logger = logging.getLogger("CustomLogger")
        self.logger.setLevel(logging.DEBUG)

        handler = logging.StreamHandler(sys.stdout)
        formatter = logging.Formatter(
            fmt="%(asctime)s.%(msecs)03d <%(levelname)s> %(message)s (in %(filename)s:%(lineno)d)",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        handler.setFormatter(formatter)
        self.logger.addHandler(handler)

    def log(self, *args: Any):
        self.logger.info(" ".join(map(str, args)))

    def info(self, *args: Any):
        self.logger.info(" ".join(map(str, args)))

    def debug(self, *args: Any):
        self.logger.debug(" ".join(map(str, args)))

    def warn(self, *args: Any):
        self.logger.warning(" ".join(map(str, args)))

    def error(self, *args: Any):
        self.logger.error(" ".join(map(str, args)))

    def trace(self, *args: Any):
        self.logger.debug("[TRACE] " + " ".join(map(str, args)))

    def json(self, obj: Dict):
        self.logger.info(json.dumps(obj, indent=2, ensure_ascii=False))


# Exported singleton instance
logger = Logger()
