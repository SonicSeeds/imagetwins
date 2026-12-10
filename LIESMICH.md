# ImageTwins

Findet Bilder und Video-Startbilder, die **gleich aussehen** – egal wie sie heißen, wie groß die Datei ist oder welches Format sie hat. Läuft komplett lokal. Oben rechts zwischen **EN** und **DE** umschalten.

## Starten

- **Mac:** Doppelklick auf `ImageTwins.app`. Beim ersten Mal ggf. Rechtsklick → *Öffnen*.
  Voraussetzung: `pip3 install pillow numpy`, für Videos zusätzlich `brew install ffmpeg`.
- **Windows:** Python von python.org installieren (Häkchen „Add python.exe to PATH“), dann Doppelklick auf `ImageTwins.bat`. Für Videos `winget install ffmpeg`, für HEIC-Fotos `py -m pip install pillow-heif`.

Es öffnet sich ein Fenster im Browser.

## Ein bestimmtes Bild suchen

Ordner hinzufügen (wird gemerkt), dann das Suchbild oder -video **einfach ins Fenster ziehen** → die Suche nach Zwillingen startet sofort. Alternativ „Bild wählen“. „× entfernen“ wechselt zurück zu „Alle Doppelten suchen“.

## Alle Doppelten finden

1. „+ Ordner hinzufügen“ (mehrere möglich)
2. „Alle Doppelten suchen“
3. Gruppen ansehen: Finder/Explorer · Öffnen · Papierkorb (verschiebt nur, nichts wird endgültig gelöscht)
4. Mehrere Suchbilder: Einfach 5, 10 oder mehr Bilder gleichzeitig ins Fenster ziehen oder auswählen. Jedes bekommt seine eigene Trefferliste; mit „+ weitere“ kommen noch Bilder dazu.
5. Aufräumen: Treffer ankreuzen, dann unten **Alle löschen** (in den Papierkorb) oder **Alle verschieben …** (Zielordner wählen). Bei „Alle Doppelten suchen“ bleibt die Datei mit der größten Auflösung jeder Gruppe automatisch abgewählt.

## Gut zu wissen

- **Identisch** (Standard): gleiches Bild, auch in anderer Auflösung, als JPG/PNG/HEIC oder als Startbild eines Videos.
- **Ähnlich** (Häkchen): findet zusätzlich retuschierte oder farbkorrigierte Versionen. Regler streng ↔ locker.
- Übersprungen werden versteckte Ordner, `Library`, `AppData`, Systemordner, App-Pakete und die Fotos-Mediathek.
- Der zweite Durchlauf ist schnell, weil schon angeschaute Bilder gespeichert bleiben.
- Beendet sich selbst 10 Minuten nach dem Schließen des Browserfensters, oder über den Link unten auf der Seite.
