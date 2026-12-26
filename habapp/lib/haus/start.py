"""Startet HABApp. Von Haus aus prüft HABApp immer das Zertifikat des Brokers, hier lässt sich das abschalten.

Reagiert HABApp nicht mehr, schickt RUSH zwei Signale: USR1 zeigt, wo jeder Faden steht. USR2 legt Messwerte für InfluxDB
auf die Platte und beendet HABApp.
"""
import faulthandler
import functools
import importlib
import os
import runpy
import signal
import ssl
import threading

from haus import influx


def notausgang() -> None:
    """Braucht einen eigenen Faden. Den gewohnten Weg über einen Handler ginge Python erst, wenn der Hauptfaden weitermacht."""
    signal.sigwait({signal.SIGUSR2})
    try:
        influx.rette()
    finally:
        os._exit(1)


if __name__ == "__main__":
    faulthandler.register(signal.SIGUSR1)
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGUSR2})       # erben alle Fäden, damit nur sigwait es bekommt
    threading.Thread(target=notausgang, name="notausgang", daemon=True).start()
    if os.environ.get("MQTT_UNGEPRUEFT") == "true":
        from HABApp.mqtt.connection import handler
        handler.TLSParameters = functools.partial(handler.TLSParameters, cert_reqs=ssl.CERT_NONE)      # type: ignore[assignment, misc]
    importlib.import_module("haus.regel")      # merkt sich Werte, die der Broker gleich nach dem Verbinden schickt, vor den Skripten
    runpy.run_module("HABApp", run_name="__main__", alter_sys=True)
