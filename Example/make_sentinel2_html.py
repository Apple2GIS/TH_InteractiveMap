# -*- coding: utf-8 -*-
"""
make_sentinel2_html.py
----------------------
สร้าง Sentinel2.html : ภาพ Sentinel-2 ปลอดเมฆ (Mean composite) บริเวณประเทศไทย
บนพื้นหลัง Google Map (Leaflet) โดยขอ tile URL จาก Google Earth Engine
แล้วฝังลงใน HTML สำเร็จรูป

หมายเหตุ: tile URL ที่ได้จาก getMapId มีอายุจำกัด (ราวไม่กี่ชั่วโมงถึง 2-3 วัน)
เมื่อภาพในหน้าเว็บหายไป ให้รันสคริปต์นี้ซ้ำเพื่อสร้างไฟล์ใหม่

การใช้งาน:
    env\\Scripts\\python Example\\make_sentinel2_html.py --project <GCP_PROJECT_ID>

ต้อง `earthengine authenticate` ในเครื่องก่อน (ทำครั้งเดียว)
"""

import argparse
import datetime
import sys
from pathlib import Path

import ee

HERE = Path(__file__).resolve().parent

# ---------------------------------------------------------------- arguments
parser = argparse.ArgumentParser(description='Generate Sentinel2.html from GEE')
parser.add_argument('--project', required=True,
                    help='Google Cloud project ID ที่เปิดใช้ Earth Engine API')
parser.add_argument('--year', type=int, default=2026, help='ปี ค.ศ. ของ composite')
parser.add_argument('--out', default=str(HERE / 'Sentinel2.html'), help='ไฟล์ HTML ปลายทาง')
parser.add_argument('--geojson', default=str(HERE / 'Thailand.geojson'),
                    help='ไฟล์ขอบเขตประเทศไทยที่จะฝังใน HTML')
args = parser.parse_args()

START = f'{args.year}-01-01'
END = f'{args.year + 1}-01-01'

# ---------------------------------------------------------------- Earth Engine
print(f'Initializing Earth Engine (project: {args.project}) ...')
ee.Initialize(project=args.project)

# ขอบเขตประเทศไทยฝั่ง EE (ใช้ dataset บน EE แทนการอัปโหลด GeoJSON 7.8 MB)
thailand = (ee.FeatureCollection('USDOS/LSIB_SIMPLE/2017')
            .filter(ee.Filter.eq('country_na', 'Thailand'))
            .geometry())

# Sentinel-2 Surface Reflectance + mask เมฆรายพิกเซลด้วย Cloud Score+
CS_THRESHOLD = 0.65  # cs_cdf >= ค่านี้ถือว่าพิกเซลใสพอ

s2 = (ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
      .filterDate(START, END)
      .filterBounds(thailand)
      .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 60)))

csp = ee.ImageCollection('GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED')
s2_masked = (s2.linkCollection(csp, ['cs_cdf'])
             .map(lambda img: img.updateMask(img.select('cs_cdf').gte(CS_THRESHOLD))))

# Reducer แบบ Mean ตามโจทย์
composite = s2_masked.mean().clip(thailand)

print('Counting scenes ...')
scene_count = s2.size().getInfo()
print(f'  scenes in composite: {scene_count}')
if scene_count == 0:
    sys.exit(f'ERROR: ไม่พบภาพ Sentinel-2 ในช่วง {START} ถึง {END}')

# ---------------------------------------------------------------- tile URLs
VIS = {
    'natural': {'bands': ['B4', 'B3', 'B2'], 'min': 0, 'max': 3000, 'gamma': 1.2},
    'falsecolor': {'bands': ['B8', 'B4', 'B3'], 'min': 0, 'max': 4000, 'gamma': 1.2},
    'swir': {'bands': ['B12', 'B8', 'B4'], 'min': 0, 'max': 4000, 'gamma': 1.2},
}

tile_urls = {}
for name, vis in VIS.items():
    print(f'Requesting map tiles: {name} {vis["bands"]} ...')
    tile_urls[name] = composite.getMapId(vis)['tile_fetcher'].url_format

# ---------------------------------------------------------------- HTML
geojson_text = Path(args.geojson).read_text(encoding='utf-8').strip()
generated_at = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')

TEMPLATE = r"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Sentinel-2 __YEAR__ - Thailand Cloud-free Composite</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<style>
  html, body { height: 100%; margin: 0; }
  #map { height: 100%; width: 100%; }
  .info-box {
    padding: 8px 12px; font: 14px/1.5 'Segoe UI', Tahoma, sans-serif;
    background: rgba(255,255,255,0.9); border-radius: 6px;
    box-shadow: 0 1px 5px rgba(0,0,0,0.3); max-width: 280px;
  }
  .info-box h4 { margin: 0 0 4px; color: #d63333; }
  .info-box small { color: #555; }
</style>
</head>
<body>
<div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
var GEOJSON = __GEOJSON__;

var map = L.map('map', { center: [13.7, 100.5], zoom: 6 });

// --- Google Map tile layers (background) ---
function googleLayer(lyrs) {
  return L.tileLayer('https://{s}.google.com/vt/lyrs=' + lyrs + '&x={x}&y={y}&z={z}', {
    maxZoom: 20,
    subdomains: ['mt0','mt1','mt2','mt3'],
    attribution: '&copy; Google Maps'
  });
}
var gStreets   = googleLayer('m');
var gSatellite = googleLayer('s');
var gHybrid    = googleLayer('y');
var gTerrain   = googleLayer('p');
gStreets.addTo(map);

var baseLayers = {
  'Google Streets':   gStreets,
  'Google Satellite': gSatellite,
  'Google Hybrid':    gHybrid,
  'Google Terrain':   gTerrain
};

// --- Sentinel-2 composite tiles from Google Earth Engine ---
// pane ระหว่าง basemap (200) กับ vector overlay (400) เพื่อให้ภาพดาวเทียม
// อยู่เหนือพื้นหลังเสมอแต่ไม่ทับเส้นขอบเขต
map.createPane('eePane');
map.getPane('eePane').style.zIndex = 250;

function eeLayer(url) {
  return L.tileLayer(url, {
    maxZoom: 20,
    pane: 'eePane',
    attribution: 'Sentinel-2 &copy; Copernicus / Google Earth Engine'
  });
}
var s2Natural    = eeLayer('__TILE_NATURAL__');
var s2FalseColor = eeLayer('__TILE_FALSECOLOR__');
var s2Swir       = eeLayer('__TILE_SWIR__');
s2Natural.addTo(map);   // ภาพเริ่มต้น: สีธรรมชาติ B4/B3/B2

// --- Thailand boundary (outline only) ---
var thaiLayer = L.geoJSON(GEOJSON, {
  style: { color: '#d63333', weight: 2, opacity: 0.9, fill: false }
}).addTo(map);

map.fitBounds(thaiLayer.getBounds());

var overlays = {
  'Sentinel-2 __YEAR__ สีธรรมชาติ (B4/B3/B2)': s2Natural,
  'Sentinel-2 __YEAR__ False Color (B8/B4/B3)': s2FalseColor,
  'Sentinel-2 __YEAR__ SWIR (B12/B8/B4)': s2Swir,
  'ขอบเขตประเทศไทย': thaiLayer
};
L.control.layers(baseLayers, overlays).addTo(map);
L.control.scale({ imperial: false }).addTo(map);

// --- Title / info box ---
var info = L.control({ position: 'topright' });
info.onAdd = function () {
  var div = L.DomUtil.create('div', 'info-box');
  div.innerHTML = '<h4>Sentinel-2 ปี __YEAR__ — ประเทศไทย</h4>' +
                  'Cloud-free composite (Mean reducer)<br>' +
                  '<small>ช่วงข้อมูล: __START__ ถึง __END__<br>' +
                  'Mask เมฆ: Cloud Score+ (cs_cdf ≥ __CS__)<br>' +
                  'จำนวนภาพ: __COUNT__ scenes<br>' +
                  'สร้างเมื่อ: __GENERATED__<br>' +
                  '⚠ tile URL หมดอายุในไม่กี่วัน —<br>' +
                  'รัน make_sentinel2_html.py ซ้ำเพื่อ refresh</small>';
  return div;
};
info.addTo(map);
</script>
</body>
</html>
"""

html = (TEMPLATE
        .replace('__GEOJSON__', geojson_text)
        .replace('__TILE_NATURAL__', tile_urls['natural'])
        .replace('__TILE_FALSECOLOR__', tile_urls['falsecolor'])
        .replace('__TILE_SWIR__', tile_urls['swir'])
        .replace('__YEAR__', str(args.year))
        .replace('__START__', START)
        .replace('__END__', END)
        .replace('__CS__', str(CS_THRESHOLD))
        .replace('__COUNT__', str(scene_count))
        .replace('__GENERATED__', generated_at))

out_path = Path(args.out)
out_path.write_text(html, encoding='utf-8')
print(f'Done: {out_path} ({out_path.stat().st_size / 1e6:.1f} MB)')
