import React, { useEffect, useMemo, useRef, useState } from 'react';
import maplibregl from 'maplibre-gl';
import { Layers, Maximize2, Moon, Shield, Sun } from 'lucide-react';
import type {
  AnalyzeRoutesResponse,
  Checkpoint,
  HeatmapMetric,
  RouteOption,
} from '../../types/routing';
import {
  buildCorridorHeatmapEngine,
  type CorridorHeatmapEngine,
} from '../../utils/corridorHeatmap';
import { formatEtaShort } from '../../utils/formatters';
import { RISK_META, ROUTE_SERIES_COLORS } from '../../utils/riskColors';
import {
  interpolatePointOnRoute,
  sliceRouteRiskSegments,
} from '../../utils/routeGeometry';

interface RouteMapProps {
  analysis: AnalyzeRoutesResponse | null;
  selectedRouteId: string | null;
  focusedCheckpoint: { routeId: string; checkpoint: Checkpoint; nonce: number } | null;
  sliderHour: number;
  heatmapMetric: HeatmapMetric;
  heatmapVisible: boolean;
  heatmapOpacity: number;
  onSelectRoute: (routeId: string) => void;
}

const BASEMAP_STYLES = {
  light: 'https://tiles.openfreemap.org/styles/positron',
  dark: 'https://tiles.openfreemap.org/styles/dark',
} as const;

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function buildCheckpointPopupHtml(route: RouteOption, cp: Checkpoint): string {
  const meta = RISK_META[cp.risk_level];
  const loadBadge = cp.load_rule_applied
    ? `<div style="margin-top:8px;padding:6px 8px;border-radius:6px;background:#fff1f2;border:1px solid #fecdd3;color:#9f1239;font-size:11px;line-height:1.35;">
        <strong>Load Rule Applied:</strong> ${escapeHtml(cp.load_rule_reason || 'Escalated due to cargo weight')}
       </div>`
    : '';

  return `
    <div style="min-width:235px;font-family:Inter,system-ui,sans-serif;color:#0f172a;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px;">
        <span style="font-weight:700;font-size:13px;">${escapeHtml(route.name)} · Mile ${cp.mile.toFixed(0)}</span>
        <span style="padding:2px 8px;border-radius:4px;font-size:11px;font-weight:600;background:${meta.color}1a;color:${meta.color};border:1px solid ${meta.color}55;">
          ${escapeHtml(cp.risk_label)}
        </span>
      </div>
      <div style="font-size:11px;color:#475569;margin-bottom:8px;">
        ETA: <strong style="color:#0f172a;">${escapeHtml(formatEtaShort(cp.eta_utc))}</strong> (+${(cp.elapsed_seconds / 3600).toFixed(1)} hrs)
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;font-size:11px;background:#f8fafc;border:1px solid #e2e8f0;padding:8px;border-radius:6px;">
        <div><span style="color:#64748b;">Wind:</span> <strong>${cp.wind_mph} mph</strong></div>
        <div><span style="color:#64748b;">Gusts:</span> <strong>${cp.gust_mph} mph</strong></div>
        <div><span style="color:#64748b;">Rain:</span> <strong>${cp.rain_in_hr.toFixed(2)} in/hr</strong></div>
        <div><span style="color:#64748b;">Snow:</span> <strong>${cp.snow_in_hr.toFixed(2)} in/hr</strong></div>
        <div><span style="color:#64748b;">Temp:</span> <strong>${cp.temp_f.toFixed(0)}°F</strong></div>
        <div><span style="color:#64748b;">Segment:</span> <strong>${cp.segment_miles.toFixed(1)} mi</strong></div>
      </div>
      ${loadBadge}
    </div>
  `;
}

export const RouteMap: React.FC<RouteMapProps> = ({
  analysis,
  selectedRouteId,
  focusedCheckpoint,
  sliderHour,
  heatmapMetric,
  heatmapVisible,
  heatmapOpacity,
  onSelectRoute,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const popupRef = useRef<maplibregl.Popup | null>(null);
  const styleReadyRef = useRef(false);
  const lastFittedAnalysisRef = useRef<AnalyzeRoutesResponse | null>(null);
  const pendingFitRef = useRef(false);
  const pendingFocusRef = useRef<{ lon: number; lat: number } | null>(null);
  const heatmapRafRef = useRef<number | null>(null);

  const [basemapTheme, setBasemapTheme] = useState<'light' | 'dark'>('light');
  const prevThemeRef = useRef(basemapTheme);
  const [colorByRiskSegments, setColorByRiskSegments] = useState(true);
  const [showRulesCard, setShowRulesCard] = useState(false);

  const fitCorridorSafe = (map: maplibregl.Map, curAnalysis: AnalyzeRoutesResponse, duration = 700) => {
    const el = containerRef.current;
    if (!el || el.clientWidth < 40 || el.clientHeight < 40) {
      pendingFitRef.current = true;
      return;
    }
    const bounds = new maplibregl.LngLatBounds();
    for (const r of curAnalysis.routes) {
      for (const coord of r.geometry.coordinates) bounds.extend(coord);
    }
    if (bounds.isEmpty()) return;

    const padV = Math.min(64, Math.floor(el.clientHeight * 0.14));
    const padBottom = Math.min(165, Math.floor(el.clientHeight * 0.32));
    const padH = Math.min(48, Math.floor(el.clientWidth * 0.1));
    map.fitBounds(bounds, {
      padding: { top: padV, bottom: padBottom, left: padH, right: padH },
      duration,
    });
    pendingFitRef.current = false;
  };

  const heatmapEngine: CorridorHeatmapEngine | null = useMemo(() => {
    if (!analysis || analysis.corridor_heatmap.points.length === 0) return null;
    return buildCorridorHeatmapEngine(analysis.routes, analysis.corridor_heatmap);
  }, [analysis]);

  const latestPropsRef = useRef({
    analysis,
    selectedRouteId,
    sliderHour,
    heatmapMetric,
    heatmapVisible,
    heatmapOpacity,
    colorByRiskSegments,
    heatmapEngine,
    basemapTheme,
    onSelectRoute,
  });
  latestPropsRef.current = {
    analysis,
    selectedRouteId,
    sliderHour,
    heatmapMetric,
    heatmapVisible,
    heatmapOpacity,
    colorByRiskSegments,
    heatmapEngine,
    basemapTheme,
    onSelectRoute,
  };

  const syncAllLayersToMap = (map: maplibregl.Map) => {
    const {
      analysis: curAnalysis,
      selectedRouteId: curSelId,
      sliderHour: curHour,
      heatmapMetric: curMetric,
      heatmapVisible: curVis,
      heatmapOpacity: curOpacity,
      colorByRiskSegments: curRiskSegs,
      heatmapEngine: curEngine,
      basemapTheme: curTheme,
    } = latestPropsRef.current;

    if (!curAnalysis || !styleReadyRef.current) return;

    const customLayerIds = [
      'truck-sim-circle',
      'truck-sim-label',
      'hos-stops-circle',
      'hos-stops-label',
      'endpoints-circle',
      'endpoints-label',
      'checkpoints-circle',
      'checkpoints-load-ring',
      'routes-risk-segments',
      'routes-line',
      'routes-casing',
      'routes-hit',
      'corridor-heatmap-layer',
    ];
    for (const lid of customLayerIds) {
      if (map.getLayer(lid)) map.removeLayer(lid);
    }
    const customSourceIds = [
      'truck-sim-source',
      'hos-stops-source',
      'endpoints-source',
      'checkpoints-source',
      'routes-risk-segments-source',
      'routes-source',
      'corridor-heatmap-source',
    ];
    for (const sid of customSourceIds) {
      if (map.getSource(sid)) map.removeSource(sid);
    }

    // 1. Corridor Weather Heatmap CanvasSource
    if (curEngine) {
      curEngine.renderFrame(curHour, curMetric, curAnalysis.load_weight_lbs);
      map.addSource('corridor-heatmap-source', {
        type: 'canvas',
        canvas: curEngine.canvas,
        coordinates: curEngine.coordinates,
        animate: false,
      } as maplibregl.CanvasSourceSpecification);

      map.addLayer({
        id: 'corridor-heatmap-layer',
        type: 'raster',
        source: 'corridor-heatmap-source',
        layout: {
          visibility: curVis ? 'visible' : 'none',
        },
        paint: {
          'raster-opacity': curOpacity,
          'raster-fade-duration': 0,
        },
      });
    }

    // 2. Routes GeoJSON (all 3 routes)
    const routeFeatures: GeoJSON.Feature<GeoJSON.LineString>[] = curAnalysis.routes.map(
      (r, idx) => ({
        type: 'Feature',
        properties: {
          id: r.id,
          name: r.name,
          isSelected: r.id === curSelId ? 1 : 0,
          color: ROUTE_SERIES_COLORS[idx % ROUTE_SERIES_COLORS.length],
        },
        geometry: r.geometry,
      })
    );

    map.addSource('routes-source', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: routeFeatures },
    });

    const casingColor = curTheme === 'light' ? '#ffffff' : '#020617';
    map.addLayer({
      id: 'routes-casing',
      type: 'line',
      source: 'routes-source',
      layout: {
        'line-join': 'round',
        'line-cap': 'round',
        'line-sort-key': ['get', 'isSelected'],
      },
      paint: {
        'line-color': casingColor,
        'line-width': ['case', ['==', ['get', 'isSelected'], 1], 8.5, 5],
        'line-opacity': ['case', ['==', ['get', 'isSelected'], 1], 0.95, 0.7],
      },
    });

    map.addLayer({
      id: 'routes-line',
      type: 'line',
      source: 'routes-source',
      layout: {
        'line-join': 'round',
        'line-cap': 'round',
        'line-sort-key': ['get', 'isSelected'],
      },
      paint: {
        'line-color': ['get', 'color'],
        'line-width': ['case', ['==', ['get', 'isSelected'], 1], 4.8, 3.0],
        'line-opacity': ['case', ['==', ['get', 'isSelected'], 1], 0.95, 0.55],
      },
    });

    map.addLayer({
      id: 'routes-hit',
      type: 'line',
      source: 'routes-source',
      layout: { 'line-join': 'round', 'line-cap': 'round' },
      paint: {
        'line-color': '#000000',
        'line-width': 16,
        'line-opacity': 0,
      },
    });

    // 3. Risk-Colored Curved Segments for Selected Route
    const selectedRoute =
      curAnalysis.routes.find((r) => r.id === curSelId) ?? curAnalysis.routes[0];
    const riskSegFeatures: GeoJSON.Feature<GeoJSON.LineString>[] =
      curRiskSegs && selectedRoute ? sliceRouteRiskSegments(selectedRoute) : [];

    map.addSource('routes-risk-segments-source', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: riskSegFeatures },
    });

    map.addLayer({
      id: 'routes-risk-segments',
      type: 'line',
      source: 'routes-risk-segments-source',
      layout: {
        'line-join': 'round',
        'line-cap': 'round',
        visibility: curRiskSegs ? 'visible' : 'none',
      },
      paint: {
        'line-color': ['get', 'color'],
        'line-width': 5.0,
        'line-opacity': 0.95,
      },
    });

    // 4. Checkpoint Markers
    const cpFeatures: GeoJSON.Feature<GeoJSON.Point>[] = [];
    for (const r of curAnalysis.routes) {
      const isSel = r.id === selectedRoute?.id;
      for (const cp of r.checkpoints) {
        cpFeatures.push({
          type: 'Feature',
          properties: {
            routeId: r.id,
            cpIndex: cp.index,
            isSelected: isSel ? 1 : 0,
            color: RISK_META[cp.risk_level].color,
            loadEscalated: cp.load_rule_applied ? 1 : 0,
          },
          geometry: {
            type: 'Point',
            coordinates: [cp.lon, cp.lat],
          },
        });
      }
    }

    map.addSource('checkpoints-source', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: cpFeatures },
    });

    map.addLayer({
      id: 'checkpoints-load-ring',
      type: 'circle',
      source: 'checkpoints-source',
      filter: ['all', ['==', ['get', 'isSelected'], 1], ['==', ['get', 'loadEscalated'], 1]],
      paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, 7, 8, 11],
        'circle-color': 'transparent',
        'circle-stroke-color': '#9f1239',
        'circle-stroke-width': 2.2,
      },
    });

    map.addLayer({
      id: 'checkpoints-circle',
      type: 'circle',
      source: 'checkpoints-source',
      paint: {
        'circle-radius': [
          'case',
          ['==', ['get', 'isSelected'], 1],
          ['interpolate', ['linear'], ['zoom'], 3, 4.0, 7, 5.8, 10, 7.5],
          2.8,
        ],
        'circle-color': ['get', 'color'],
        'circle-opacity': ['case', ['==', ['get', 'isSelected'], 1], 0.98, 0.35],
        'circle-stroke-color': '#ffffff',
        'circle-stroke-width': ['case', ['==', ['get', 'isSelected'], 1], 1.6, 0.7],
      },
    });

    // 5. Origin & Destination Endpoints
    map.addSource('endpoints-source', {
      type: 'geojson',
      data: {
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            properties: { tag: 'A', color: '#0a3642' },
            geometry: {
              type: 'Point',
              coordinates: [curAnalysis.origin.lon, curAnalysis.origin.lat],
            },
          },
          {
            type: 'Feature',
            properties: { tag: 'B', color: '#dc2626' },
            geometry: {
              type: 'Point',
              coordinates: [curAnalysis.destination.lon, curAnalysis.destination.lat],
            },
          },
        ],
      },
    });

    map.addLayer({
      id: 'endpoints-circle',
      type: 'circle',
      source: 'endpoints-source',
      paint: {
        'circle-radius': 11,
        'circle-color': ['get', 'color'],
        'circle-stroke-color': '#ffffff',
        'circle-stroke-width': 2.5,
      },
    });

    map.addLayer({
      id: 'endpoints-label',
      type: 'symbol',
      source: 'endpoints-source',
      layout: {
        'text-field': ['get', 'tag'],
        'text-size': 11,
        'text-font': ['Noto Sans Regular'],
        'text-allow-overlap': true,
      },
      paint: {
        'text-color': '#ffffff',
      },
    });

    // 5b. FMCSA HOS Rest Stops for Selected Route (when HOS enabled)
    const hosStops = selectedRoute?.hos_stops ?? [];
    map.addSource('hos-stops-source', {
      type: 'geojson',
      data: {
        type: 'FeatureCollection',
        features: hosStops.map((stop, idx) => ({
          type: 'Feature',
          properties: {
            idx,
            label: stop.duration_minutes >= 600 ? '10h' : '30m',
            title: stop.label,
            mile: stop.mile,
            arrival: stop.arrival_utc,
            departure: stop.departure_utc,
          },
          geometry: { type: 'Point', coordinates: [stop.lon, stop.lat] },
        })),
      },
    });

    map.addLayer({
      id: 'hos-stops-circle',
      type: 'circle',
      source: 'hos-stops-source',
      paint: {
        'circle-radius': 9,
        'circle-color': '#1d4ed8',
        'circle-stroke-color': '#ffffff',
        'circle-stroke-width': 2,
      },
    });

    map.addLayer({
      id: 'hos-stops-label',
      type: 'symbol',
      source: 'hos-stops-source',
      layout: {
        'text-field': ['get', 'label'],
        'text-size': 8.5,
        'text-font': ['Noto Sans Regular'],
        'text-allow-overlap': true,
      },
      paint: {
        'text-color': '#ffffff',
      },
    });

    // 6. Truck Position Marker at +h hours
    const truckSnapshot = selectedRoute
      ? interpolatePointOnRoute(selectedRoute, curHour)
      : null;

    map.addSource('truck-sim-source', {
      type: 'geojson',
      data: {
        type: 'FeatureCollection',
        features: truckSnapshot
          ? [
              {
                type: 'Feature',
                properties: { label: `+${curHour}h` },
                geometry: { type: 'Point', coordinates: truckSnapshot.coords },
              },
            ]
          : [],
      },
    });

    map.addLayer({
      id: 'truck-sim-circle',
      type: 'circle',
      source: 'truck-sim-source',
      paint: {
        'circle-radius': 8.5,
        'circle-color': '#f59e0b',
        'circle-stroke-color': '#0f172a',
        'circle-stroke-width': 2.4,
      },
    });

    map.addLayer({
      id: 'truck-sim-label',
      type: 'symbol',
      source: 'truck-sim-source',
      layout: {
        'text-field': ['get', 'label'],
        'text-size': 10,
        'text-font': ['Noto Sans Regular'],
        'text-offset': [0, -1.6],
        'text-allow-overlap': true,
      },
      paint: {
        'text-color': curTheme === 'light' ? '#0f172a' : '#fef3c7',
        'text-halo-color': curTheme === 'light' ? '#ffffff' : '#020617',
        'text-halo-width': 1.8,
      },
    });

    if (lastFittedAnalysisRef.current !== curAnalysis) {
      lastFittedAnalysisRef.current = curAnalysis;
      popupRef.current?.remove();
      fitCorridorSafe(map, curAnalysis, 700);
    }
  };

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: BASEMAP_STYLES[basemapTheme],
      center: [-96.0, 39.5],
      zoom: 3.8,
      attributionControl: false,
    });

    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-left');
    map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right');

    const handleStyleLoad = () => {
      styleReadyRef.current = true;
      syncAllLayersToMap(map);
    };

    map.on('style.load', handleStyleLoad);

    map.on('click', 'routes-hit', (e) => {
      const feat = e.features?.[0];
      const rid = feat?.properties?.id;
      if (typeof rid === 'string') {
        latestPropsRef.current.onSelectRoute(rid);
      }
    });

    map.on('click', 'checkpoints-circle', (e) => {
      const feat = e.features?.[0];
      const rid = feat?.properties?.routeId as string | undefined;
      const cpIdx = Number(feat?.properties?.cpIndex);
      const curAnalysis = latestPropsRef.current.analysis;
      if (!rid || !curAnalysis) return;
      const route = curAnalysis.routes.find((r) => r.id === rid);
      const cp = route?.checkpoints.find((c) => c.index === cpIdx);
      if (!route || !cp) return;

      if (rid !== latestPropsRef.current.selectedRouteId) {
        latestPropsRef.current.onSelectRoute(rid);
      }

      popupRef.current?.remove();
      popupRef.current = new maplibregl.Popup({ offset: 12, maxWidth: '300px' })
        .setLngLat([cp.lon, cp.lat])
        .setHTML(buildCheckpointPopupHtml(route, cp))
        .addTo(map);
    });

    map.on('click', 'hos-stops-circle', (e) => {
      const feat = e.features?.[0];
      const props = feat?.properties;
      const coords = (feat?.geometry as GeoJSON.Point | undefined)?.coordinates;
      if (!props || !coords) return;

      popupRef.current?.remove();
      popupRef.current = new maplibregl.Popup({ offset: 12, maxWidth: '280px' })
        .setLngLat([coords[0], coords[1]])
        .setHTML(`
          <div style="font-family:Inter,system-ui,sans-serif;color:#0f172a;font-size:12px;">
            <div style="font-weight:700;margin-bottom:4px;">${escapeHtml(String(props.title))}</div>
            <div style="color:#475569;font-size:11px;">Mile ${Number(props.mile).toFixed(0)}</div>
            <div style="margin-top:6px;font-size:11px;">
              <div><strong>Arrive:</strong> ${escapeHtml(formatEtaShort(String(props.arrival)))}</div>
              <div><strong>Resume:</strong> ${escapeHtml(formatEtaShort(String(props.departure)))}</div>
            </div>
          </div>
        `)
        .addTo(map);
    });

    for (const layer of ['routes-hit', 'checkpoints-circle', 'hos-stops-circle']) {
      map.on('mouseenter', layer, () => {
        map.getCanvas().style.cursor = 'pointer';
      });
      map.on('mouseleave', layer, () => {
        map.getCanvas().style.cursor = '';
      });
    }

    mapRef.current = map;

    const resizeObserver = new ResizeObserver(() => {
      const el = containerRef.current;
      if (!el || el.clientWidth < 40 || el.clientHeight < 40) return;
      map.resize();
      const curAnalysis = latestPropsRef.current.analysis;
      if (pendingFocusRef.current) {
        const { lon, lat } = pendingFocusRef.current;
        pendingFocusRef.current = null;
        pendingFitRef.current = false;
        map.easeTo({ center: [lon, lat], zoom: Math.max(map.getZoom(), 7), duration: 450 });
      } else if (pendingFitRef.current && curAnalysis) {
        fitCorridorSafe(map, curAnalysis, 0);
      }
    });
    resizeObserver.observe(containerRef.current);

    return () => {
      resizeObserver.disconnect();
      if (heatmapRafRef.current !== null) {
        cancelAnimationFrame(heatmapRafRef.current);
      }
      popupRef.current?.remove();
      map.remove();
      mapRef.current = null;
      styleReadyRef.current = false;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || prevThemeRef.current === basemapTheme) return;
    prevThemeRef.current = basemapTheme;
    styleReadyRef.current = false;
    map.setStyle(BASEMAP_STYLES[basemapTheme]);
  }, [basemapTheme]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) return;
    syncAllLayersToMap(map);
  }, [analysis, selectedRouteId, colorByRiskSegments, heatmapEngine]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current || !analysis) return;

    if (heatmapEngine && map.getLayer('corridor-heatmap-layer')) {
      map.setLayoutProperty(
        'corridor-heatmap-layer',
        'visibility',
        heatmapVisible ? 'visible' : 'none'
      );
      map.setPaintProperty('corridor-heatmap-layer', 'raster-opacity', heatmapOpacity);

      if (heatmapVisible) {
        heatmapEngine.renderFrame(sliderHour, heatmapMetric, analysis.load_weight_lbs);
        const canvasSrc = map.getSource('corridor-heatmap-source') as
          | maplibregl.CanvasSource
          | undefined;
        if (canvasSrc) {
          if (heatmapRafRef.current !== null) {
            cancelAnimationFrame(heatmapRafRef.current);
          }
          canvasSrc.play();
          heatmapRafRef.current = requestAnimationFrame(() => {
            heatmapRafRef.current = null;
            canvasSrc.pause();
          });
        }
      }
    }

    const truckSrc = map.getSource('truck-sim-source') as
      | maplibregl.GeoJSONSource
      | undefined;
    const selectedRoute =
      analysis.routes.find((r) => r.id === selectedRouteId) ?? analysis.routes[0];
    if (truckSrc && selectedRoute) {
      const snapshot = interpolatePointOnRoute(selectedRoute, sliderHour);
      truckSrc.setData({
        type: 'FeatureCollection',
        features: snapshot
          ? [
              {
                type: 'Feature',
                properties: { label: `+${sliderHour}h` },
                geometry: { type: 'Point', coordinates: snapshot.coords },
              },
            ]
          : [],
      });
    }
  }, [sliderHour, heatmapMetric, heatmapVisible, heatmapOpacity, selectedRouteId, analysis, heatmapEngine]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focusedCheckpoint || !analysis) return;
    const route = analysis.routes.find((r) => r.id === focusedCheckpoint.routeId);
    if (!route) return;
    const cp = focusedCheckpoint.checkpoint;
    const el = containerRef.current;
    if (!el || el.clientWidth < 40 || el.clientHeight < 40) {
      pendingFocusRef.current = { lon: cp.lon, lat: cp.lat };
    } else {
      pendingFocusRef.current = null;
      map.easeTo({ center: [cp.lon, cp.lat], zoom: Math.max(map.getZoom(), 7), duration: 550 });
    }
    popupRef.current?.remove();
    popupRef.current = new maplibregl.Popup({ offset: 12, maxWidth: '300px' })
      .setLngLat([cp.lon, cp.lat])
      .setHTML(buildCheckpointPopupHtml(route, cp))
      .addTo(map);
  }, [focusedCheckpoint, analysis]);

  const handleFitCorridor = () => {
    const map = mapRef.current;
    if (!map || !analysis) return;
    fitCorridorSafe(map, analysis, 600);
  };

  return (
    <div className="relative h-full w-full overflow-hidden bg-slate-100">
      <div ref={containerRef} className="h-full w-full" />

      {/* Top-Right Clean Map Toolbar */}
      <div className="absolute top-3 right-3 z-20 flex flex-wrap items-center gap-1.5 rounded-lg border border-slate-200 bg-white/95 p-1 shadow-md">
        <button
          type="button"
          onClick={() => setColorByRiskSegments((v) => !v)}
          className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
            colorByRiskSegments
              ? 'bg-[#0a3642] text-white'
              : 'text-slate-700 hover:bg-slate-100'
          }`}
        >
          <Layers className="h-3.5 w-3.5" />
          Risk Overlay
        </button>

        {analysis && (
          <button
            type="button"
            onClick={handleFitCorridor}
            title="Fit all routes into view"
            className="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-slate-100"
          >
            <Maximize2 className="h-3.5 w-3.5" />
            Fit
          </button>
        )}

        <button
          type="button"
          onClick={() => setBasemapTheme((t) => (t === 'light' ? 'dark' : 'light'))}
          title="Switch Day/Night cab map"
          className="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-slate-100"
        >
          {basemapTheme === 'light' ? (
            <>
              <Moon className="h-3.5 w-3.5 text-slate-600" />
              Night
            </>
          ) : (
            <>
              <Sun className="h-3.5 w-3.5 text-amber-500" />
              Day
            </>
          )}
        </button>

        <button
          type="button"
          onClick={() => setShowRulesCard((v) => !v)}
          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium transition ${
            showRulesCard
              ? 'bg-slate-900 text-white'
              : 'text-slate-700 hover:bg-slate-100'
          }`}
        >
          <Shield className="h-3.5 w-3.5 text-emerald-600" />
          Rules
        </button>
      </div>

      {/* Collapsible Safety & Load Rules Reference Card */}
      {showRulesCard && (
        <div className="absolute top-14 right-3 z-30 w-80 rounded-xl border border-slate-200 bg-white p-3.5 text-xs text-slate-800 shadow-xl">
          <div className="mb-2 flex items-center justify-between">
            <span className="font-semibold text-slate-900">Safety & Load Weight Rules</span>
            <button
              type="button"
              onClick={() => setShowRulesCard(false)}
              className="text-slate-400 hover:text-slate-700"
            >
              ✕
            </button>
          </div>
          <table className="font-mono-tabular w-full text-[10px]">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-1 text-left">Metric</th>
                <th className="py-1">Low</th>
                <th className="py-1">Mod</th>
                <th className="py-1">High</th>
                <th className="py-1">Sev</th>
                <th className="py-1">NoTrv</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-center text-slate-700">
              <tr>
                <td className="py-1 text-left font-medium text-slate-900">Wind (mph)</td>
                <td>&lt;25</td>
                <td>25–34</td>
                <td>35–44</td>
                <td>45–54</td>
                <td>≥55</td>
              </tr>
              <tr>
                <td className="py-1 text-left font-medium text-slate-900">Rain (in/h)</td>
                <td>&lt;.10</td>
                <td>.1–.25</td>
                <td>.25–.5</td>
                <td>.5–1.0</td>
                <td>&gt;1.0</td>
              </tr>
              <tr>
                <td className="py-1 text-left font-medium text-slate-900">Snow (in/h)</td>
                <td>&lt;.5</td>
                <td>.5–1.0</td>
                <td>1–2</td>
                <td>2–3</td>
                <td>&gt;3.0</td>
              </tr>
            </tbody>
          </table>
          <div className="mt-2.5 space-y-1 border-t border-slate-200 pt-2 text-[11px] text-slate-600">
            <div>• ≥55 mph → No Travel (any load)</div>
            <div>• 45–54 mph + &gt;30,000 lb → No Travel</div>
            <div>• 35–44 mph + &gt;40,000 lb → Severe</div>
          </div>
        </div>
      )}
    </div>
  );
};
