"""Prüft haus.influx gegen eine echte InfluxDB."""
import time

from haus import influx

ziel = {"url": "http://127.0.0.1:8086", "org": "ci", "bucket": "roh", "token": "ci-token"}
assert influx.teste(ziel) is None, influx.teste(ziel)
assert "Schlüssel" in influx.teste({**ziel, "token": "falsch"})
assert "Bucket" in influx.teste({**ziel, "bucket": "fehlt"})
s = influx.Schreiber(ziel, "/tmp/puffer")
jetzt = int(time.time() * 1000)
s.dazu(influx.zeile("SmartSteckdosen", {"geraet": "test"}, {"Spannung": 230}, jetzt - 5))
s.dazu(influx.zeile("SmartSteckdosen", {"geraet": "test"}, {"Spannung": 231.5}, jetzt))
time.sleep(3)
assert s.geschrieben == 2 and s.fehler is None, s.fehler
print("InfluxDB: alles in Ordnung")
