"""Schreibt das Protokoll als JSON-Zeilen, damit RUSH es auswerten kann."""
import json
import logging


class JsonZeilen(logging.Formatter):
    def format(self, eintrag: logging.LogRecord) -> str:
        text = eintrag.getMessage()
        if eintrag.exc_info:
            text += "\n" + self.formatException(eintrag.exc_info)
        return "\n".join(json.dumps({"zeit": eintrag.created, "stufe": eintrag.levelname, "quelle": eintrag.name,
                                     "text": zeile}, ensure_ascii=False) for zeile in text.splitlines() or [""])
