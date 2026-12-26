"""Steckdosen nach InfluxDB

Schreibt Zählerstand, Spannung und Leistung von Tasmota- und Shelly-Steckdosen nach InfluxDB."""
from haus.regel import Regel, Wert

MESSUNG = "SmartSteckdosen"


class SteckdosenInfluxdb(Regel):
    def start(self) -> None:
        self.bei_allen("tele/+/SENSOR", self.tasmota)
        self.bei_allen("shelly/+/status/switch:0", self.shelly)

    def tasmota(self, topic: str, wert: Wert) -> None:
        if isinstance(wert, dict) and isinstance(e := wert.get("ENERGY"), dict):     # andere Sensoren haben kein ENERGY
            self.schreibe(topic, e.get("Total"), e.get("Voltage"), e.get("Power"))

    def shelly(self, topic: str, wert: Wert) -> None:
        if isinstance(wert, dict) and isinstance(e := wert.get("aenergy"), dict):
            wh = e.get("total")
            self.schreibe(topic, None if wh is None else wh / 1000, wert.get("voltage"), wert.get("apower"))

    def schreibe(self, topic: str, kwh: float | None, volt: float | None, watt: float | None) -> None:
        self.influx(MESSUNG, {"geraet": topic.split("/")[1]},
                    {"TotalEnergie": kwh, "Spannung": volt, "Leistung": watt})


SteckdosenInfluxdb()
