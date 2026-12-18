# web

Next.js 16 mit MapLibre: Karte mit Flurstücken und Bodenrichtwertzonen, Klick auf ein Flurstück zeigt den Steckbrief.

```bash
make up    # Datenbank und Martin (lokal gebaut, siehe ../README.md)
make web   # http://127.0.0.1:3000 mit Hot Reload
```

- `proxy.mjs` startet Next.js intern auf Port 3002 und lauscht davor auf einem Port (Entwicklung 3000, im Container 8380). Kacheln von Martin laufen unter `/tiles` über denselben Port.
- Grundkarte: basemap.de (BKG, CC BY 4.0), Flurstücke und BRW-Zonen als Vektorkacheln von Martin.
- API: `GET /api/flurstueck/<version_id>` liefert Flurstück, Bodenwert, Zonen und Quellenangaben.
- Adresssuche oben links: `GET /api/suche?q=<text>` liefert bis zu 8 Treffer mit dem Flurstück unter dem Adresspunkt, Klick öffnet den Steckbrief.
- Links: `#zoom/breite/länge` für die Kartenposition, `?flurstueck=<version_id>` öffnet einen Steckbrief.
- Datenbank-Zugang aus Umgebungsvariablen, in der Entwicklung aus `../.env` und `../config/secrets.env`.
- Druckansicht: Browser-Drucken blendet die Karte aus und druckt nur den Steckbrief.
