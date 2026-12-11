// A block of soil cut out of a field, standing in a storm.
//
// The block shows four horizons in section, with furrows on top and a crop
// growing from the ridges. Above it, low clouds drive rain across the scene;
// gusts bend the crop, leaves blow past, and now and then lightning strikes
// behind the field. Everything is built from primitives, so there are no model
// or texture files to download.
//
// This module is loaded on demand (it pulls in three.js) and only draws while
// it is on screen, the tab is visible and the visitor has not paused it.

import {
  BoxGeometry,
  BufferAttribute,
  BufferGeometry,
  Color,
  ConeGeometry,
  CylinderGeometry,
  DirectionalLight,
  DoubleSide,
  ExtrudeGeometry,
  Group,
  HemisphereLight,
  IcosahedronGeometry,
  Line,
  LineBasicMaterial,
  LineSegments,
  Mesh,
  MeshStandardMaterial,
  PCFSoftShadowMap,
  PerspectiveCamera,
  PlaneGeometry,
  PointLight,
  Scene,
  ShadowMaterial,
  Shape,
  SphereGeometry,
  WebGLRenderer,
} from "three";

const SIZE = 2.4; // width and depth of the block
const ROWS = 6; // ridges across the top
const PER_ROW = 7; // plants along each ridge
const RIDGE = 0.035; // half the ridge height
const BLOCK_BASE = -0.62; // world height of the underside of the block

// Horizons from the bottom up: weathered parent material, two subsoil bands,
// and dark, humus-rich topsoil (the top layer carries the furrows).
const HORIZONS = [
  { height: 0.26, color: 0x9a866c },
  { height: 0.34, color: 0xb0742f },
  { height: 0.3, color: 0x74482a },
];
const TOPSOIL = { height: 0.2, color: 0x34241a };

const CROPS = ["rice", "maize", "cotton"];

// The storm blows from the viewer's left to right and slightly towards them.
const WIND = { x: 0.93, z: 0.37 };
const RAIN_DROPS = 720;
const RAIN_FALL = 8.2; // units per second
const RAIN_DRIFT = 3.4; // sideways speed at full gust
const RAIN_STREAK = 0.3;
const RAIN_TOP = 3.4;
const RAIN_BOTTOM = BLOCK_BASE - 0.4;
const RAIN_DEPTH = 5.6; // front-to-back extent of the rain, starting at z = -3.2
const LEAVES = 16;
const BOLT_POINTS = 11;
const FOV = 30;

/** Small deterministic generator so the block looks the same on every visit. */
function seeded(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const easeOutBack = (x) => {
  const c1 = 1.70158;
  const c3 = c1 + 1;
  return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2;
};
const clamp01 = (x) => Math.min(1, Math.max(0, x));

function matte(color) {
  return new MeshStandardMaterial({ color, roughness: 0.95, metalness: 0, flatShading: true });
}

function cloudMaterial(color) {
  // The emissive colour is switched on only while lightning lights the cloud.
  return new MeshStandardMaterial({ color, roughness: 1, flatShading: true, emissive: 0xa9c1e6, emissiveIntensity: 0 });
}

function debrisMaterial(color) {
  return new MeshStandardMaterial({ color, roughness: 1, flatShading: true, side: DoubleSide });
}

/** Geometry and materials are shared by every plant and disposed together. */
function createKit() {
  const disposables = [];
  const keep = (item) => {
    disposables.push(item);
    return item;
  };
  // Each geometry is shifted so its base sits on the ground at the origin.
  const blade = keep(new ConeGeometry(0.014, 0.3, 4)).translate(0, 0.15, 0);
  const stalk = keep(new CylinderGeometry(0.011, 0.018, 0.5, 5)).translate(0, 0.25, 0);
  const maizeLeaf = keep(new ConeGeometry(0.034, 0.3, 4))
    .translate(0, 0.15, 0)
    .scale(1, 1, 0.22);
  const tassel = keep(new ConeGeometry(0.022, 0.11, 5)).translate(0, 0.055, 0);
  const twig = keep(new CylinderGeometry(0.008, 0.012, 0.16, 4)).translate(0, 0.08, 0);
  const leafClump = keep(new IcosahedronGeometry(0.085, 0));
  const boll = keep(new SphereGeometry(0.034, 7, 5));
  const stone = keep(new IcosahedronGeometry(1, 0));
  const puff = keep(new IcosahedronGeometry(0.5, 1));
  const debris = keep(new ConeGeometry(0.035, 0.09, 3)).scale(1, 1, 0.15);

  const materials = {
    riceLight: keep(matte(0xa3d95f)),
    riceDark: keep(matte(0x77b83f)),
    maizeStalk: keep(matte(0x8cc24e)),
    maizeLeaf: keep(matte(0x5ea637)),
    tassel: keep(matte(0xe0ae3a)),
    cottonLeaf: keep(matte(0x3f8c3b)),
    cottonLeafDark: keep(matte(0x2f7333)),
    boll: keep(matte(0xfbf8ef)),
    twig: keep(matte(0x6b4a2c)),
    stoneLight: keep(matte(0xcdbfa8)),
    stoneDark: keep(matte(0x7d6a55)),
    cloud: keep(cloudMaterial(0x566575)),
    cloudDark: keep(cloudMaterial(0x39444f)),
    debrisGreen: keep(debrisMaterial(0x7fae4a)),
    debrisBrown: keep(debrisMaterial(0x9a7440)),
  };
  return {
    geometry: { blade, stalk, maizeLeaf, tassel, twig, leafClump, boll, stone, puff, debris },
    materials,
    keep,
    dispose: () => disposables.forEach((item) => item.dispose()),
  };
}

function shadowed(mesh) {
  mesh.castShadow = true;
  return mesh;
}

const PLANTS = {
  rice(kit, random) {
    const plant = new Group();
    for (let i = 0; i < 7; i += 1) {
      const blade = shadowed(new Mesh(kit.geometry.blade, i % 2 ? kit.materials.riceDark : kit.materials.riceLight));
      blade.rotation.set((random() - 0.5) * 0.9, random() * Math.PI, (random() - 0.5) * 0.9);
      blade.scale.y = 0.75 + random() * 0.55;
      plant.add(blade);
    }
    return plant;
  },

  maize(kit, random) {
    const plant = new Group();
    const height = 0.9 + random() * 0.25;
    const stalk = shadowed(new Mesh(kit.geometry.stalk, kit.materials.maizeStalk));
    stalk.scale.y = height;
    plant.add(stalk);
    const turn = random() * Math.PI;
    for (let i = 0; i < 5; i += 1) {
      const leaf = shadowed(new Mesh(kit.geometry.maizeLeaf, kit.materials.maizeLeaf));
      leaf.position.y = (0.1 + i * 0.075) * height;
      leaf.rotation.set(0, turn + i * 2.4, 0.95 + random() * 0.4);
      leaf.scale.setScalar(0.8 + random() * 0.4);
      plant.add(leaf);
    }
    const tassel = shadowed(new Mesh(kit.geometry.tassel, kit.materials.tassel));
    tassel.position.y = 0.5 * height;
    plant.add(tassel);
    return plant;
  },

  cotton(kit, random) {
    const plant = new Group();
    const twig = shadowed(new Mesh(kit.geometry.twig, kit.materials.twig));
    plant.add(twig);
    for (let i = 0; i < 4; i += 1) {
      const clump = shadowed(
        new Mesh(kit.geometry.leafClump, i % 2 ? kit.materials.cottonLeafDark : kit.materials.cottonLeaf),
      );
      const angle = (i / 4) * Math.PI * 2 + random();
      clump.position.set(Math.cos(angle) * 0.05, 0.13 + random() * 0.09, Math.sin(angle) * 0.05);
      clump.rotation.set(random() * 3, random() * 3, random() * 3);
      clump.scale.set(0.8 + random() * 0.4, 0.7 + random() * 0.3, 0.8 + random() * 0.4);
      plant.add(clump);
    }
    for (let i = 0; i < 4; i += 1) {
      const boll = shadowed(new Mesh(kit.geometry.boll, kit.materials.boll));
      const angle = (i / 4) * Math.PI * 2 + random() * 0.8;
      boll.position.set(Math.cos(angle) * 0.085, 0.2 + random() * 0.08, Math.sin(angle) * 0.085);
      plant.add(boll);
    }
    return plant;
  },
};

/** The block itself: three flat horizons, furrowed topsoil, a scatter of stones. */
function buildBlock(kit) {
  const block = new Group();
  let y = 0;

  for (const horizon of HORIZONS) {
    const geometry = kit.keep(new BoxGeometry(SIZE, horizon.height, SIZE));
    const layer = shadowed(new Mesh(geometry, kit.keep(matte(horizon.color))));
    layer.position.y = y + horizon.height / 2;
    layer.receiveShadow = true;
    block.add(layer);
    y += horizon.height;
  }

  // Topsoil in cross-section: a flat base with a row of ridges, pushed
  // through the depth of the block so the furrows show on the cut faces.
  const profile = new Shape();
  profile.moveTo(-SIZE / 2, 0);
  profile.lineTo(SIZE / 2, 0);
  profile.lineTo(SIZE / 2, TOPSOIL.height);
  const steps = ROWS * 12;
  for (let i = steps; i >= 0; i -= 1) {
    const u = i / steps;
    profile.lineTo(-SIZE / 2 + u * SIZE, TOPSOIL.height + RIDGE * (1 - Math.cos(u * ROWS * Math.PI * 2)));
  }
  profile.closePath();
  const topGeometry = kit.keep(new ExtrudeGeometry(profile, { depth: SIZE, bevelEnabled: false, steps: 1 }));
  topGeometry.translate(0, 0, -SIZE / 2);
  const top = shadowed(new Mesh(topGeometry, kit.keep(matte(TOPSOIL.color))));
  top.position.y = y;
  top.receiveShadow = true;
  block.add(top);

  // Stones set into the cut faces of the lower horizons.
  const random = seeded(11);
  const lowerHeight = HORIZONS[0].height + HORIZONS[1].height;
  for (let i = 0; i < 46; i += 1) {
    const mesh = new Mesh(kit.geometry.stone, i % 3 ? kit.materials.stoneLight : kit.materials.stoneDark);
    const along = (random() - 0.5) * SIZE * 0.92;
    const face = Math.floor(random() * 4);
    const out = SIZE / 2;
    if (face === 0) mesh.position.set(along, 0, out);
    else if (face === 1) mesh.position.set(along, 0, -out);
    else if (face === 2) mesh.position.set(out, 0, along);
    else mesh.position.set(-out, 0, along);
    mesh.position.y = 0.04 + random() ** 1.6 * lowerHeight * 0.95;
    const size = 0.018 + random() * 0.04;
    mesh.scale.set(size * (0.8 + random() * 0.6), size * (0.6 + random() * 0.5), size * (0.8 + random() * 0.6));
    mesh.rotation.set(random() * 3, random() * 3, random() * 3);
    block.add(mesh);
  }

  return { block, surface: y + TOPSOIL.height + RIDGE * 2 };
}

/** Low storm clouds: clusters of faceted puffs, darker underneath. */
function buildClouds(kit) {
  const random = seeded(23);
  // x is measured from the block; the outer ones cover wide screens.
  const layout = [
    [-1.5, 1.7, -0.7, 1.0],
    [0.1, 1.95, -1.2, 1.3],
    [1.6, 1.65, -0.3, 0.9],
    [-0.5, 1.6, 0.8, 0.75],
    [3.2, 2.0, -1.4, 1.15],
    [-3.6, 2.05, -1.6, 1.2],
    [-5.8, 1.75, -1.0, 0.95],
    [5.6, 1.8, -0.9, 0.9],
    [-8.2, 2.1, -1.8, 1.25],
  ];
  return layout.map(([x, y, z, scale]) => {
    const cloud = new Group();
    const puffs = 5 + Math.floor(random() * 3);
    for (let i = 0; i < puffs; i += 1) {
      const lower = i % 2 === 1;
      const puff = new Mesh(kit.geometry.puff, lower ? kit.materials.cloudDark : kit.materials.cloud);
      puff.position.set(
        (i - (puffs - 1) / 2) * 0.42 + (random() - 0.5) * 0.2,
        (lower ? -0.12 : 0.1) + random() * 0.12,
        (random() - 0.5) * 0.5,
      );
      const size = 0.7 + random() * 0.6;
      puff.scale.set(size * 1.15, size * 0.72, size);
      puff.rotation.set(random() * 3, random() * 3, random() * 3);
      cloud.add(puff);
    }
    cloud.scale.setScalar(scale);
    cloud.userData = { x, y, z, bob: random() * Math.PI * 2, speed: 0.1 + random() * 0.08 };
    return cloud;
  });
}

/**
 * Mount the scene into ``host`` and start drawing.
 *
 * ``layout`` is "hero" (on a wide stage the block stands to the right, leaving
 * room for the page's text) or "panel" (centred).
 * ``onFlash(active)`` is called when lightning starts and stops, so the page
 * can light the sky behind the canvas.
 *
 * Returns ``{ setCrop(name), setPaused(flag), dispose() }``.
 */
export function createSoilBlock(host, { crop = "rice", reducedMotion = false, layout = "panel", onFlash } = {}) {
  // The canvas is created here rather than by three.js, which would otherwise
  // put an inline style on it; the page's stylesheet sizes it instead.
  const canvas = document.createElement("canvas");
  const renderer = new WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(new Color(0x000000), 0);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFSoftShadowMap;
  canvas.className = "soil-scene__canvas";
  canvas.setAttribute("aria-hidden", "true");
  host.appendChild(canvas);

  const scene = new Scene();
  const camera = new PerspectiveCamera(FOV, 1, 0.1, 60);

  // Overcast light: cool and flat from the sky, a weak sun breaking through.
  scene.add(new HemisphereLight(0xb9cbe0, 0x3a2e26, 1.15));
  const sun = new DirectionalLight(0xe8eefc, 1.9);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.camera.left = -3;
  sun.shadow.camera.right = 3;
  sun.shadow.camera.top = 3;
  sun.shadow.camera.bottom = -3;
  sun.shadow.camera.near = 1;
  sun.shadow.camera.far = 14;
  sun.shadow.bias = -0.0008;
  sun.shadow.normalBias = 0.02;
  scene.add(sun);
  scene.add(sun.target);

  const flashLight = new PointLight(0xcfe0ff, 0, 16, 1.6);
  scene.add(flashLight);

  const kit = createKit();
  const { block, surface } = buildBlock(kit);
  const turntable = new Group(); // spins about the vertical axis
  const tilt = new Group(); // leans towards the pointer; also places the block on the stage
  turntable.add(block);
  tilt.add(turntable);
  tilt.position.y = BLOCK_BASE;
  scene.add(tilt);

  // The ground is invisible apart from the shadow the block throws on it.
  const ground = new Mesh(kit.keep(new PlaneGeometry(9, 9)), kit.keep(new ShadowMaterial({ opacity: 0.38 })));
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = BLOCK_BASE - 0.002;
  ground.receiveShadow = true;
  scene.add(ground);

  const field = new Group();
  block.add(field);

  // -------------------------------------------------------------- weather
  const clouds = buildClouds(kit);
  clouds.forEach((cloud) => scene.add(cloud));

  const weatherRandom = seeded(41);
  const rain = {
    u: new Float32Array(RAIN_DROPS), // position across the stage, 0..1
    y: new Float32Array(RAIN_DROPS),
    z: new Float32Array(RAIN_DROPS),
    speed: new Float32Array(RAIN_DROPS),
    positions: new Float32Array(RAIN_DROPS * 6),
  };
  for (let i = 0; i < RAIN_DROPS; i += 1) {
    rain.u[i] = weatherRandom();
    rain.y[i] = RAIN_BOTTOM + weatherRandom() * (RAIN_TOP - RAIN_BOTTOM);
    rain.z[i] = -3.2 + weatherRandom() * RAIN_DEPTH;
    rain.speed[i] = 0.75 + weatherRandom() * 0.5;
  }
  const rainGeometry = kit.keep(new BufferGeometry());
  rainGeometry.setAttribute("position", new BufferAttribute(rain.positions, 3));
  const rainMaterial = kit.keep(
    new LineBasicMaterial({ color: 0xc4d8ea, transparent: true, opacity: 0.5, depthWrite: false }),
  );
  const rainLines = new LineSegments(rainGeometry, rainMaterial);
  rainLines.frustumCulled = false;
  scene.add(rainLines);

  const leaves = [];
  for (let i = 0; i < LEAVES; i += 1) {
    const leaf = new Mesh(kit.geometry.debris, i % 3 ? kit.materials.debrisGreen : kit.materials.debrisBrown);
    leaf.userData = {
      u: weatherRandom(),
      y: -0.3 + weatherRandom() * 2.3,
      z: -1.8 + weatherRandom() * 3.4,
      speed: 2.4 + weatherRandom() * 2.2,
      wobble: weatherRandom() * Math.PI * 2,
      tumble: 3 + weatherRandom() * 5,
    };
    leaf.scale.setScalar(0.7 + weatherRandom() * 0.8);
    leaves.push(leaf);
    scene.add(leaf);
  }

  const boltPositions = new Float32Array(BOLT_POINTS * 3);
  const boltGeometry = kit.keep(new BufferGeometry());
  boltGeometry.setAttribute("position", new BufferAttribute(boltPositions, 3));
  const boltMaterial = kit.keep(
    new LineBasicMaterial({ color: 0xfff4c9, transparent: true, opacity: 0, depthWrite: false }),
  );
  const bolt = new Line(boltGeometry, boltMaterial);
  bolt.frustumCulled = false;
  bolt.visible = false;
  scene.add(bolt);

  // Stage geometry, recomputed on resize.
  const stage = { halfWidth: 4, blockX: 0 };
  let strikeAt = 3.5 + weatherRandom() * 3; // the first strike comes once the crop is up
  let strikeStart = -10;
  let flashing = false;

  /** Strength of the storm as a whole, 0..1: a slow swell. */
  const swell = (time) => 0.5 + 0.5 * Math.sin(time * 0.33);

  /** How hard the wind blows at a point, 0..1: the swell, with faster gusts rolling through. */
  function gustAt(along, time) {
    const wave = 0.55 + 0.45 * Math.sin(time * 1.15 - along * 1.7);
    return clamp01((0.62 + 0.38 * Math.sin(time * 0.33)) * wave + 0.12);
  }

  function writeRain(time, delta) {
    const drift = RAIN_DRIFT * (0.6 + 0.6 * swell(time));
    const span = stage.halfWidth * 2 + 3;
    const left = -stage.halfWidth - 1.5;
    // Each streak points along its direction of travel.
    const length = Math.hypot(drift, RAIN_FALL);
    const dx = (drift / length) * RAIN_STREAK * WIND.x;
    const dy = (RAIN_FALL / length) * RAIN_STREAK;
    const dz = (drift / length) * RAIN_STREAK * WIND.z;
    for (let i = 0; i < RAIN_DROPS; i += 1) {
      const speed = rain.speed[i];
      rain.u[i] += (drift * WIND.x * speed * delta) / span;
      if (rain.u[i] > 1) rain.u[i] -= 1;
      rain.y[i] -= RAIN_FALL * speed * delta;
      rain.z[i] += drift * WIND.z * speed * delta * 0.5;
      if (rain.y[i] < RAIN_BOTTOM) {
        rain.y[i] = RAIN_TOP;
        rain.z[i] = -3.2 + ((rain.z[i] + 3.2) % RAIN_DEPTH);
      }
      const x = left + rain.u[i] * span;
      const o = i * 6;
      rain.positions[o] = x;
      rain.positions[o + 1] = rain.y[i];
      rain.positions[o + 2] = rain.z[i];
      rain.positions[o + 3] = x - dx;
      rain.positions[o + 4] = rain.y[i] + dy;
      rain.positions[o + 5] = rain.z[i] - dz;
    }
    rainGeometry.attributes.position.needsUpdate = true;
  }

  function moveLeaves(time, delta) {
    const span = stage.halfWidth * 2 + 2;
    const left = -stage.halfWidth - 1;
    const push = 0.5 + swell(time);
    leaves.forEach((leaf) => {
      const data = leaf.userData;
      data.u += (data.speed * push * delta) / span;
      if (data.u > 1) {
        data.u -= 1;
        data.y = -0.3 + weatherRandom() * 2.3;
      }
      leaf.position.set(left + data.u * span, data.y + Math.sin(time * 2.1 + data.wobble) * 0.18, data.z);
      leaf.rotation.set(time * data.tumble, time * data.tumble * 0.7 + data.wobble, time * data.tumble * 1.3);
    });
  }

  function moveClouds(time, delta) {
    const reach = Math.max(stage.halfWidth + 2.5, 6);
    clouds.forEach((cloud) => {
      const data = cloud.userData;
      data.x += data.speed * delta;
      if (data.x > reach) data.x = -reach;
      cloud.position.set(stage.blockX + data.x, data.y + Math.sin(time * 0.5 + data.bob) * 0.05, data.z);
    });
  }

  function startStrike(time) {
    strikeStart = time;
    strikeAt = time + 7 + weatherRandom() * 7;
    // From the cloud base down to the ground, behind the block.
    const topX = stage.blockX + (weatherRandom() - 0.5) * 4.4;
    const z = -1.9 + weatherRandom() * 0.9;
    let x = topX;
    for (let i = 0; i < BOLT_POINTS; i += 1) {
      const k = i / (BOLT_POINTS - 1);
      if (i > 0) x += (weatherRandom() - 0.5) * 0.42;
      boltPositions[i * 3] = x;
      boltPositions[i * 3 + 1] = 1.55 + (BLOCK_BASE - 1.55) * k;
      boltPositions[i * 3 + 2] = z;
    }
    boltGeometry.attributes.position.needsUpdate = true;
    flashLight.position.set(topX, 1.2, z + 0.4);
  }

  /** Brightness of the current strike, 0..1: one sharp flash, a dimmer second, then a fade. */
  function strikeLevel(time) {
    const t = time - strikeStart;
    if (t < 0 || t > 0.6) return 0;
    if (t < 0.07) return 1;
    if (t < 0.15) return 0.12;
    if (t < 0.24) return 0.65;
    return 0.65 * (1 - (t - 0.24) / 0.36);
  }

  function updateLightning(time) {
    if (time >= strikeAt) startStrike(time);
    const level = strikeLevel(time);
    flashLight.intensity = level * 46;
    kit.materials.cloud.emissiveIntensity = level * 0.38;
    kit.materials.cloudDark.emissiveIntensity = level * 0.5;
    boltMaterial.opacity = Math.min(1, level * 1.3);
    bolt.visible = level > 0.02;
    const active = level > 0.3;
    if (active !== flashing) {
      flashing = active;
      onFlash?.(active);
    }
  }

  // ------------------------------------------------------------- planting
  let plants = [];
  let currentCrop = null;
  let queuedCrop = null;
  let phase = "idle"; // "growing" | "leaving" | "idle"
  let phaseStart = 0;
  const LEAVE = 0.4;
  const GROW = 0.9;
  const STAGGER = 0.9;

  // Declared before the functions below, which read them.
  let clock = 0;
  let last = 0;
  let frame = 0;
  let running = false;
  let visible = true;
  let paused = false;
  let disposed = false;
  const pointer = { x: 0, y: 0, tx: 0, ty: 0 };

  function plant(name) {
    const random = seeded(CROPS.indexOf(name) * 97 + 5);
    const build = PLANTS[name];
    const thin = name === "rice" ? 1 : 2; // maize and cotton are spaced wider
    for (let row = 0; row < ROWS; row += 1) {
      for (let slot = 0; slot < PER_ROW; slot += 1) {
        if (thin === 2 && (row + slot) % 2) continue;
        // The outer group leans with the wind; the inner one keeps the plant's own facing.
        const group = new Group();
        const body = build(kit, random);
        body.rotation.y = random() * Math.PI * 2;
        group.add(body);
        const x = -SIZE / 2 + ((row + 0.5) / ROWS) * SIZE;
        const z = -SIZE / 2 + ((slot + 0.5) / PER_ROW) * SIZE + (random() - 0.5) * 0.06;
        group.position.set(x, surface - 0.012, z);
        const size = (name === "rice" ? 0.95 : 1.05) * (0.85 + random() * 0.3);
        group.userData = {
          size,
          // The crop comes up in a wave from one corner of the field.
          delay: ((x + z) / SIZE / 2 + 0.5) * STAGGER + random() * 0.08,
          flutter: random() * Math.PI * 2,
          // Tall, thin plants bend further than bushy ones.
          give: name === "cotton" ? 0.55 : name === "maize" ? 0.8 : 1,
        };
        group.scale.setScalar(reducedMotion ? size : 0.0001);
        field.add(group);
        plants.push(group);
      }
    }
    currentCrop = name;
  }

  function clearField() {
    plants.forEach((group) => field.remove(group));
    plants = [];
  }

  /** Lean every plant downwind by the strength of the gust passing over it. */
  function bendCrop(time) {
    // The field turns with the turntable, so the wind is rotated into its frame.
    const turn = turntable.rotation.y;
    const windX = WIND.x * Math.cos(turn) - WIND.z * Math.sin(turn);
    const windZ = WIND.x * Math.sin(turn) + WIND.z * Math.cos(turn);
    plants.forEach((group) => {
      const data = group.userData;
      const along = group.position.x * windX + group.position.z * windZ;
      const gust = gustAt(along, time);
      const lean = (0.1 + gust * 0.34 + Math.sin(time * 6.5 + data.flutter) * 0.035 * gust) * data.give;
      group.rotation.set(windZ * lean, 0, -windX * lean);
    });
  }

  function draw() {
    renderer.render(scene, camera);
  }

  function setCrop(name) {
    if (!CROPS.includes(name) || name === (queuedCrop || currentCrop)) return;
    if (reducedMotion || paused) {
      // Nothing is animating, so swap the crop in one step.
      queuedCrop = null;
      phase = "idle";
      clearField();
      plant(name);
      plants.forEach((group) => group.scale.setScalar(group.userData.size));
      bendCrop(clock);
      draw();
      return;
    }
    queuedCrop = name;
    if (phase !== "leaving") {
      phase = "leaving";
      phaseStart = clock;
    }
    wake();
  }

  // ---------------------------------------------------------------- frame
  function update(delta) {
    if (phase === "leaving") {
      const k = clamp01((clock - phaseStart) / LEAVE);
      plants.forEach((group) => group.scale.setScalar(Math.max(0.0001, group.userData.size * (1 - k) ** 2)));
      if (k >= 1) {
        clearField();
        plant(queuedCrop);
        queuedCrop = null;
        phase = "growing";
        phaseStart = clock;
      }
    } else if (phase === "growing") {
      let done = true;
      plants.forEach((group) => {
        const k = clamp01((clock - phaseStart - group.userData.delay) / GROW);
        if (k < 1) done = false;
        group.scale.setScalar(Math.max(0.0001, group.userData.size * easeOutBack(k)));
      });
      if (done) phase = "idle";
    }

    pointer.x += (pointer.tx - pointer.x) * 0.06;
    pointer.y += (pointer.ty - pointer.y) * 0.06;
    turntable.rotation.y = 0.62 + clock * 0.09 + pointer.x * 0.35;
    tilt.rotation.x = pointer.y * 0.07;

    bendCrop(clock);
    writeRain(clock, delta);
    moveLeaves(clock, delta);
    moveClouds(clock, delta);
    updateLightning(clock);
  }

  function tick(now) {
    if (!running) return;
    const delta = Math.min(0.05, (now - last) / 1000 || 0);
    last = now;
    clock += delta;
    update(delta);
    draw();
    frame = window.requestAnimationFrame(tick);
  }

  function wake() {
    if (running || disposed || reducedMotion || paused || !visible || document.hidden) return;
    running = true;
    last = performance.now();
    frame = window.requestAnimationFrame(tick);
  }

  function sleep() {
    running = false;
    window.cancelAnimationFrame(frame);
  }

  /** Put everything in a sensible still position (used when nothing is animating). */
  function settle() {
    bendCrop(clock);
    writeRain(clock, 0);
    moveLeaves(clock, 0);
    moveClouds(clock, 0);
  }

  function setPaused(flag) {
    paused = Boolean(flag);
    if (paused) {
      sleep();
      // Never freeze on a lightning flash, or with a half-grown crop.
      strikeStart = -10;
      updateLightning(clock);
      if (queuedCrop) {
        clearField();
        plant(queuedCrop);
        queuedCrop = null;
      }
      phase = "idle";
      plants.forEach((group) => group.scale.setScalar(group.userData.size));
      settle();
      draw();
    } else {
      wake();
    }
  }

  // --------------------------------------------------------------- sizing
  function resize() {
    const width = host.clientWidth;
    const height = host.clientHeight;
    if (!width || !height) return;
    renderer.setSize(width, height, false); // false: never write inline styles
    const aspect = width / height;
    camera.aspect = aspect;

    // On a wide hero the block stands to the right and low, under the cloud
    // base, leaving the left for the headline. Otherwise it is centred.
    const wide = layout === "hero" && aspect > 1.7;
    const distance = (wide ? 9.2 : 7.6) * Math.max(1, 1.2 / aspect);
    const focusY = wide ? -0.5 : 0.5;
    camera.position.set(0, focusY + distance * 0.36, distance);
    camera.lookAt(0, focusY, 0);
    camera.updateProjectionMatrix();

    const reach = Math.hypot(distance, distance * 0.36);
    stage.halfWidth = Math.tan((FOV * Math.PI) / 360) * reach * aspect;
    stage.blockX = wide ? stage.halfWidth * 0.44 : 0;
    tilt.position.x = stage.blockX;
    ground.position.x = stage.blockX;
    sun.position.set(stage.blockX + 3.2, 5, 2.6);
    sun.target.position.set(stage.blockX, 0, 0);
    sun.target.updateMatrixWorld();

    if (!running) {
      settle();
      draw();
    }
  }

  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(host);

  const visibilityObserver = new IntersectionObserver(
    ([entry]) => {
      visible = entry.isIntersecting;
      if (visible) wake();
      else sleep();
    },
    { threshold: 0.01 },
  );
  visibilityObserver.observe(host);

  const onVisibility = () => (document.hidden ? sleep() : wake());
  // The stage may sit behind the page's text, so the pointer is followed on
  // the window and measured against the stage's box.
  const onPointerMove = (event) => {
    const box = host.getBoundingClientRect();
    if (!box.width || !box.height || event.clientY < box.top || event.clientY > box.bottom) {
      pointer.tx = 0;
      pointer.ty = 0;
      return;
    }
    pointer.tx = clamp01((event.clientX - box.left) / box.width) * 2 - 1;
    pointer.ty = clamp01((event.clientY - box.top) / box.height) * 2 - 1;
  };
  const onContextLost = (event) => {
    event.preventDefault();
    sleep();
  };
  document.addEventListener("visibilitychange", onVisibility);
  if (!reducedMotion) window.addEventListener("pointermove", onPointerMove, { passive: true });
  canvas.addEventListener("webglcontextlost", onContextLost);

  plant(crop);
  phase = reducedMotion ? "idle" : "growing";
  turntable.rotation.y = 0.62;
  resize();
  wake();

  return {
    setCrop,
    setPaused,
    dispose() {
      disposed = true;
      sleep();
      if (flashing) onFlash?.(false);
      resizeObserver.disconnect();
      visibilityObserver.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pointermove", onPointerMove);
      canvas.removeEventListener("webglcontextlost", onContextLost);
      kit.dispose();
      renderer.dispose();
      canvas.remove();
    },
  };
}
