# Mapa offline (PMTiles) — NÃO instalado nesta entrega

O painel já funciona 100% local: MapLibre GL empacotado em `frontend/vendor/` e camadas GeoJSON próprias (corredor, locais,
trilha GPS). O que falta é o **mapa-base de ruas** da Bahia. Neste ambiente de desenvolvimento o download do OSM estava
bloqueado, então o arquivo **não foi gerado nem testado**.

Quando houver internet (uma vez, numa máquina qualquer):
```bash
# 1. extrato OSM do Nordeste (Geofabrik) e recorte da Bahia
wget https://download.geofabrik.de/south-america/brazil/nordeste-latest.osm.pbf
# 2. gerar PMTiles com Protomaps (ou planetiler) — recorte aproximado da Bahia
pmtiles extract https://build.protomaps.com/<data>.pmtiles data/tiles/bahia.pmtiles --bbox=-46.7,-18.4,-37.3,-8.5
```
Copie `bahia.pmtiles` para `data/tiles/`. A API já serve `/tiles/bahia.pmtiles` (com suporte a Range) e `/api/v1/mapa/base`
devolve `pmtiles: true` quando o arquivo existe. **Pendente:** registrar o protocolo `pmtiles://` e as camadas do estilo
Protomaps no `desenharMapa()` do `frontend/index.html` e validar visualmente com o arquivo real.
