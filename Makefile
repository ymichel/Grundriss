# Kurzbefehle für die Entwicklung. Rohdaten und Python-Umgebung liegen außerhalb des Repositorys.
DATA_DIR ?= $(HOME)/grundriss-data
export GRUNDRISS_DATA_DIR := $(DATA_DIR)
COMPOSE := docker compose -f docker-compose.yml -f docker-compose.build.yml
export UV_PROJECT_ENVIRONMENT := $(DATA_DIR)/venv
UV := uv run --project importer

.PHONY: up down logs psql web migrate flurstuecke-be flurstuecke-bb brw-be brw-bb adressen-be adressen-bb gebaeude-be gebaeude-bb bplaene-be bplaene-bb hessen test

up:            ## Images lokal bauen und starten (Datenbank und Martin auch auf 127.0.0.1)
	$(COMPOSE) up -d --build

down:          ## Container stoppen (Daten bleiben im Volume)
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f

psql:          ## SQL-Konsole in der Datenbank
	$(COMPOSE) exec db psql -U grundriss -d grundriss

web:           ## Karte starten: http://127.0.0.1:3000 (vorher make up)
	cd web && npm install --no-fund --no-audit && npm run dev

migrate:       ## Schema anlegen/aktualisieren
	$(UV) grundriss migrate

flurstuecke-be: ## Berliner ALKIS-Flurstücke laden und abgleichen
	$(UV) grundriss flurstuecke --land BE

flurstuecke-bb: ## Brandenburger ALKIS-Flurstücke laden (18 Pakete, ~1,4 GB) und abgleichen
	$(UV) grundriss flurstuecke --land BB

brw-be:        ## Berliner Bodenrichtwerte, alle Jahrgänge seit 2002
	$(UV) grundriss bodenrichtwerte --land BE

brw-bb:        ## Brandenburger Bodenrichtwerte, alle Stichtage seit 2010 (~0,85 GB GML)
	$(UV) grundriss bodenrichtwerte --land BB

adressen-be:   ## Berliner Adressen (WFS adressen_berlin)
	$(UV) grundriss adressen --land BE

adressen-bb:   ## Brandenburger Adressen aus den ALKIS-Paketen (vorher flurstuecke-bb)
	$(UV) grundriss adressen --land BB

gebaeude-be:   ## Berliner 3D-Gebäude (LoD2, ~1.100 Kacheln) mit Ist-GRZ
	$(UV) grundriss gebaeude --land BE

gebaeude-bb:   ## Brandenburger 3D-Gebäude (LoD2, ~19.300 Kacheln, ~30 min)
	$(UV) grundriss gebaeude --land BB

bplaene-be:    ## Berliner B-Pläne (festgesetzt, im Verfahren, außer Kraft)
	$(UV) grundriss bplaene --land BE

bplaene-bb:    ## Brandenburger B-Pläne (rechtswirksam, PLIS)
	$(UV) grundriss bplaene --land BB

hessen:        ## Hessen: Flurstücke, Adressen, Bodenrichtwerte
	$(UV) grundriss flurstuecke --land HE && $(UV) grundriss adressen --land HE && $(UV) grundriss bodenrichtwerte --land HE

test:          ## Tests gegen die laufende Datenbank
	$(UV) pytest importer/tests -q
