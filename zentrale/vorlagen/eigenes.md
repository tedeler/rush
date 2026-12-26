# Eigene Skripte für RUSH

Dieses Repository enthält nur Eigenes. Das Programm kommt aus https://github.com/tedeler/rush, dort stehen in der `CLAUDE.md`
auch die Regeln für Skripte, Tests und Topics.

- `skripte/regeln/`: die Skripte, auch in Ordnern
- `skripte/tests/`: zu jedem Skript ein Test `test_<name>.py`
- `skripte/tabellen/`: Szenen, Datenpunkte, Topics und Überwachung. Gepflegt werden sie in der Oberfläche.

Nur `skripte/` ändern und direkt auf `main` übertragen. RUSH holt jeden Commit, testet ihn und schaltet ihn erst dann live.
Bei roten Tests läuft der bisherige Stand weiter.

## Vorher selbst testen

```
git clone https://github.com/tedeler/rush ../rush
pip install -r ../rush/requirements.txt
rm -r ../rush/skripte && cp -r skripte ../rush/skripte
cd ../rush && python -m pytest tests/skripte skripte/tests
```

Diese Datei legt RUSH einmal an und ändert sie danach nicht mehr.
