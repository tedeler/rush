"""Startet HABApp. Von Haus aus prüft HABApp immer das Zertifikat des Brokers, hier lässt sich das abschalten."""
import functools
import os
import runpy
import ssl

if __name__ == "__main__":
    if os.environ.get("MQTT_UNGEPRUEFT") == "true":
        from HABApp.mqtt.connection import handler
        handler.TLSParameters = functools.partial(handler.TLSParameters, cert_reqs=ssl.CERT_NONE)
    runpy.run_module("HABApp", run_name="__main__", alter_sys=True)
