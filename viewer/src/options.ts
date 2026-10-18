// Option defaults and key lists for three-cad-viewer's render(shapes, renderOptions, viewerOptions).
//
// Adapted from ocp-viewer-core's options.js (ocp_viewer 1.1.3), Copyright 2026 Bernhard Walter,
// licensed under the Apache License, Version 2.0 (http://www.apache.org/licenses/LICENSE-2.0).
// Changes: TypeScript, cadview's own defaults (orbit, Z up, XY grid, axes at origin, mesh measure backend).

export const VIEWS = ["iso", "front", "rear", "left", "right", "top", "bottom"] as const;
export type ViewName = (typeof VIEWS)[number];

export const RENDER_DEFAULTS: Record<string, unknown> = {
  ambientIntensity: 1.0,
  directIntensity: 1.1,
  metalness: 0.3,
  roughness: 0.65,
  edgeColor: 0x707070,
  defaultOpacity: 0.5,
  normalLen: 0,
};

export const VIEWER_DEFAULTS: Record<string, unknown> = {
  timeit: false,
  zoom: 1.0,
  centerGrid: false,
  gridFontSize: 12,
  newTreeBehavior: true,
  control: "orbit",
  up: "Z",
  grid: [true, false, false],
  axes: false,
  axes0: true,
  ortho: true,
  transparent: false,
  blackEdges: false,
  collapse: 1,
  studioEnvironment: "studio", // procedural RoomEnvironment: works offline (HDR presets need the internet)
  studioEnvIntensity: 1.0,
  studioEnvRotation: 0,
  studioBackground: "environment",
  studioToneMapping: "neutral",
  studioExposure: 1.0,
  studioShadowIntensity: 0.5,
  studioShadowSoftness: 0.2,
  studioAOIntensity: 0.5,
  studioTextureMapping: "parametric",
  studio4kEnvMaps: false,
};

export const RENDER_OPTION_KEYS = Object.keys(RENDER_DEFAULTS);

export const VIEWER_OPTION_KEYS = [
  "axes", "axes0", "newTreeBehavior", "blackEdges", "grid", "collapse", "ortho", "ticks", "centerGrid",
  "gridFontSize", "timeit", "tools", "glass", "up", "transparent", "control", "panSpeed", "zoomSpeed",
  "rotateSpeed", "clipSlider0", "clipSlider1", "clipSlider2", "clipNormal0", "clipNormal1", "clipNormal2",
  "clipIntersection", "clipPlaneHelpers", "clipObjectColors", "zebraCount", "zebraOpacity", "zebraDirection",
  "zebraColorScheme", "zebraMappingMode", "studioEnvironment", "studioEnvIntensity", "studioEnvRotation",
  "studioBackground", "studioToneMapping", "studioExposure", "studioShadowIntensity", "studioShadowSoftness",
  "studioAOIntensity", "studioTextureMapping", "studio4kEnvMaps", "position", "quaternion", "target", "zoom",
];

function pick(keys: string[], config: Record<string, unknown>, defaults: Record<string, unknown>) {
  const out: Record<string, unknown> = {};
  for (const k of keys) {
    const v = config[k] ?? defaults[k];
    if (v !== undefined && v !== null) out[k] = v;
  }
  return out;
}

/** CSS colour "#rrggbb" -> number (render options take numbers). */
function colourNumber(v: unknown): unknown {
  return typeof v === "string" && /^#[0-9a-f]{6}$/i.test(v) ? parseInt(v.slice(1), 16) : v;
}

export function renderOptions(config: Record<string, unknown>) {
  const o = pick(RENDER_OPTION_KEYS, config, RENDER_DEFAULTS);
  o.edgeColor = colourNumber(o.edgeColor);
  return o;
}

export function viewerOptions(config: Record<string, unknown>) {
  return pick(VIEWER_OPTION_KEYS, config, VIEWER_DEFAULTS);
}
