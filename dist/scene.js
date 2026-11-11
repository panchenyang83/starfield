import * as THREE from './vendor/three.module.js';
import { OrbitControls } from './vendor/OrbitControls.js';
import { DIVE_DISTANCE, constellationExtent, divePlan, easeInOutCubic, easeOutCubic, frameSystem, panelBias, systemFraming } from './view-state.js';

const TAU = Math.PI * 2;
const VOID = 0x050810;
const clamp = THREE.MathUtils.clamp;

function seededRandom(seed) {
  let state = seed >>> 0;
  return () => {
    state += 0x6D2B79F5;
    let n = state;
    n = Math.imul(n ^ (n >>> 15), n | 1);
    n ^= n + Math.imul(n ^ (n >>> 7), n | 61);
    return ((n ^ (n >>> 14)) >>> 0) / 4294967296;
  };
}

function hash(value) {
  let h = 2166136261;
  for (const character of String(value)) h = Math.imul(h ^ character.charCodeAt(0), 16777619);
  return h >>> 0;
}

function vector(value, fallback = [0, 0, 0]) {
  return new THREE.Vector3(...(Array.isArray(value) && value.length === 3 ? value : fallback));
}

function texture(kind) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 256;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('无法创建星图纹理。');
  const center = 128;
  if (kind === 'spike') {
    for (const rotation of [0, Math.PI / 2]) {
      ctx.save();
      ctx.translate(center, center);
      ctx.rotate(rotation);
      const gradient = ctx.createLinearGradient(-125, 0, 125, 0);
      gradient.addColorStop(0, 'rgba(255,255,255,0)');
      gradient.addColorStop(0.42, 'rgba(225,239,255,.12)');
      gradient.addColorStop(0.5, 'rgba(255,255,255,.95)');
      gradient.addColorStop(0.58, 'rgba(225,239,255,.12)');
      gradient.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.moveTo(-125, 0);
      ctx.lineTo(-4, -1.2);
      ctx.lineTo(0, -4);
      ctx.lineTo(4, -1.2);
      ctx.lineTo(125, 0);
      ctx.lineTo(4, 1.2);
      ctx.lineTo(0, 4);
      ctx.lineTo(-4, 1.2);
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    }
  } else if (kind === 'mist') {
    const image = ctx.createImageData(256, 256);
    for (let y = 0; y < 256; y++) {
      for (let x = 0; x < 256; x++) {
        const nx = (x - center) / center;
        const ny = (y - center) / center;
        const envelope = Math.max(0, 1 - Math.sqrt(nx * nx + ny * ny));
        const grain = 0.6 + 0.12 * Math.sin(nx * 19 + Math.sin(ny * 13))
          + 0.11 * Math.sin(nx * 41 - ny * 23) + 0.06 * Math.cos(ny * 68 + nx * 31);
        const offset = (y * 256 + x) * 4;
        image.data[offset] = image.data[offset + 1] = image.data[offset + 2] = 255;
        image.data[offset + 3] = Math.pow(envelope, 2.8) * grain * 210;
      }
    }
    ctx.putImageData(image, 0, 0);
  } else {
    const gradient = ctx.createRadialGradient(center, center, 0, center, center, center);
    const stops = kind === 'core'
      ? [[0, 1], [0.18, 1], [0.32, 0.8], [0.58, 0.16], [1, 0]]
      : [[0, 1], [0.025, 0.9], [0.07, 0.5], [0.2, 0.16], [0.48, 0.045], [1, 0]];
    for (const [stop, alpha] of stops) gradient.addColorStop(stop, `rgba(255,255,255,${alpha})`);
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, 256, 256);
  }
  const result = new THREE.CanvasTexture(canvas);
  result.colorSpace = THREE.SRGBColorSpace;
  return result;
}

function sprite(map, color, size, opacity = 1) {
  const material = new THREE.SpriteMaterial({
    map, color, transparent: true, opacity,
    blending: THREE.AdditiveBlending, depthWrite: false, depthTest: true,
  });
  const item = new THREE.Sprite(material);
  item.scale.set(size, size, 1);
  return item;
}

function pointCloud(positions, colors, sizes, alphas, phases, perspective, pixelRatio) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('aColor', new THREE.Float32BufferAttribute(colors, 3));
  geometry.setAttribute('aSize', new THREE.Float32BufferAttribute(sizes, 1));
  geometry.setAttribute('aAlpha', new THREE.Float32BufferAttribute(alphas, 1));
  geometry.setAttribute('aPhase', new THREE.Float32BufferAttribute(phases, 1));
  const material = new THREE.ShaderMaterial({
    uniforms: { uPixelRatio: { value: pixelRatio }, uPerspective: { value: perspective }, uTime: { value: 0 }, uOpacity: { value: 1 } },
    vertexShader: `
      attribute vec3 aColor;
      attribute float aSize;
      attribute float aAlpha;
      attribute float aPhase;
      uniform float uPixelRatio;
      uniform float uPerspective;
      uniform float uTime;
      varying vec3 vColor;
      varying float vAlpha;
      void main() {
        vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
        gl_Position = projectionMatrix * mvPosition;
        gl_PointSize = clamp(aSize * uPixelRatio * uPerspective / max(5.0, -mvPosition.z), 0.85 * uPixelRatio, 4.5 * uPixelRatio);
        vColor = aColor;
        vAlpha = aAlpha * (0.9 + 0.1 * sin(aPhase + uTime * 0.45));
      }`,
    fragmentShader: `
      uniform float uOpacity;
      varying vec3 vColor;
      varying float vAlpha;
      void main() {
        float radius = length(gl_PointCoord - vec2(0.5));
        if (radius > 0.5) discard;
        float soft = pow(1.0 - radius * 2.0, 1.5);
        gl_FragColor = vec4(vColor, soft * vAlpha * uOpacity);
        #include <colorspace_fragment>
      }`,
    blending: THREE.AdditiveBlending, transparent: true, depthWrite: false,
  });
  return new THREE.Points(geometry, material);
}

function disposeGroup(group) {
  const objects = [];
  group.traverse((object) => objects.push(object));
  for (const object of objects) {
    object.geometry?.dispose();
    if (Array.isArray(object.material)) object.material.forEach((material) => material.dispose());
    else object.material?.dispose();
  }
  for (const object of objects.reverse()) object.clear();
}

/** An intentionally buildless, self-contained perspective star map. */
export function createUniverse(container, { nodes = [], clusters = [], onSelect = () => {}, onHover = () => {}, veil = null } = {}) {
  const scene = new THREE.Scene();
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'high-performance' });
  renderer.setClearColor(VOID, 1);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.6));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.setSize(Math.max(container.clientWidth, 1), Math.max(container.clientHeight, 1));
  renderer.domElement.setAttribute('aria-label', '三维社区星图。拖动旋转，滚动缩放，点击星星查看成员。');
  renderer.domElement.setAttribute('role', 'img');
  renderer.domElement.style.cssText = 'display:block;width:100%;height:100%;touch-action:none;outline:none;';
  container.append(renderer.domElement);

  const camera = new THREE.PerspectiveCamera(43, Math.max(container.clientWidth, 1) / Math.max(container.clientHeight, 1), 0.1, 1100);
  const compactOverview = container.clientWidth <= 650;
  const overviewPosition = compactOverview ? new THREE.Vector3(3, 47, 194) : new THREE.Vector3(3, 29, 111);
  const overviewTarget = compactOverview ? new THREE.Vector3(0, -5, 0) : new THREE.Vector3(0, 0, 0);
  camera.position.copy(overviewPosition);
  // A galaxy is framed for its own extent rather than the world overview, and
  // its labels have to survive the longer camera distance that implies.
  let systemMode = false;
  let systemExtent = 0;
  const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  let reducedMotion = motionQuery.matches;
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(overviewTarget);
  controls.enableDamping = !reducedMotion;
  controls.dampingFactor = 0.055;
  controls.rotateSpeed = 0.38;
  controls.panSpeed = 0.6;
  controls.zoomSpeed = 0.7;
  controls.minDistance = 14;
  controls.maxDistance = 230;
  controls.minPolarAngle = 0.14;
  controls.maxPolarAngle = Math.PI - 0.14;
  controls.autoRotateSpeed = 0.12;
  controls.enablePan = true;
  controls.update();

  // The light wash that hides the frame where one constellation is replaced by
  // another. It lives outside the canvas so it never gets picked or blurred.
  function setVeil(value) {
    if (veil && veil.style) veil.style.opacity = String(clamp(value, 0, 1));
  }

  const maps = { halo: texture('halo'), core: texture('core'), spike: texture('spike'), mist: texture('mist') };
  const environment = new THREE.Group();
  const content = new THREE.Group();
  const bridgeGroup = new THREE.Group();
  // The constellation group carries a temporary offset while one map replaces
  // another, so the bridges have to travel with it.
  scene.add(environment, content);
  content.add(bridgeGroup);
  const clusterMap = new Map(clusters.map((cluster) => [cluster.id, cluster]));
  const pointMaterials = [];
  const dustByCluster = new Map();
  const rng = seededRandom(271828);
  const gaussian = () => Math.sqrt(-2 * Math.log(Math.max(rng(), 0.000001))) * Math.cos(TAU * rng());
  const background = { p: [], c: [], s: [], a: [], f: [] };
  for (let index = 0; index < 4400; index++) {
    const azimuth = rng() * TAU;
    const inclination = Math.acos(rng() * 2 - 1);
    const radius = 260 + rng() * 420;
    background.p.push(Math.sin(inclination) * Math.cos(azimuth) * radius, Math.cos(inclination) * radius, Math.sin(inclination) * Math.sin(azimuth) * radius);
    const shade = new THREE.Color().setHSL(0.54 + rng() * 0.13, 0.12 + rng() * 0.19, 0.54 + rng() * 0.37);
    background.c.push(shade.r, shade.g, shade.b);
    background.s.push(rng() > 0.985 ? 4.2 : 1.05 + rng() * 1.9);
    background.a.push(0.3 + rng() * 0.65);
    background.f.push(rng() * TAU);
  }
  const backgroundStars = pointCloud(background.p, background.c, background.s, background.a, background.f, 290, renderer.getPixelRatio());
  environment.add(backgroundStars);
  pointMaterials.push(backgroundStars.material);

  for (const cluster of clusters) {
    const center = vector(cluster.position);
    const tint = new THREE.Color(cluster.color || '#9ebdf5');
    const data = { p: [], c: [], s: [], a: [], f: [] };
    const angle = (hash(cluster.id) % 100) / 100 * TAU;
    for (let index = 0; index < 1150; index++) {
      const radius = Math.pow(rng(), 0.64) * 14;
      const swirl = radius * 0.19 + (index % 3) * TAU / 3;
      const theta = swirl + gaussian() * 0.55;
      const x = Math.cos(theta) * radius + gaussian() * 0.85;
      const y = Math.sin(theta) * radius * 0.42 + gaussian() * 0.6;
      const z = gaussian() * (1.8 + radius * 0.13);
      data.p.push(center.x + x * Math.cos(angle) - y * Math.sin(angle), center.y + x * Math.sin(angle) * 0.55 + y * Math.cos(angle), center.z + z);
      const color = tint.clone().lerp(new THREE.Color('#c5d8e8'), rng() * 0.5).multiplyScalar(0.6 + rng() * 0.5);
      data.c.push(color.r, color.g, color.b);
      data.s.push(0.7 + rng() * 1.35);
      data.a.push(0.13 + rng() * 0.45);
      data.f.push(rng() * TAU);
    }
    const dust = pointCloud(data.p, data.c, data.s, data.a, data.f, 100, renderer.getPixelRatio());
    environment.add(dust);
    pointMaterials.push(dust.material);
    dustByCluster.set(cluster.id, dust);
    for (let index = 0; index < 4; index++) {
      const mist = sprite(maps.mist, tint, 1, 0.1 + rng() * 0.05);
      mist.position.copy(center).add(new THREE.Vector3(gaussian() * 4, gaussian() * 2, -3 - rng() * 7));
      mist.scale.set(28 + rng() * 12, 9 + rng() * 9, 1);
      mist.material.rotation = angle + gaussian() * 0.2;
      environment.add(mist);
    }
  }

  const labelLayer = document.createElement('div');
  labelLayer.className = 'universe-label-layer';
  labelLayer.setAttribute('aria-hidden', 'true');
  labelLayer.style.cssText = 'position:absolute;inset:0;overflow:hidden;pointer-events:none;z-index:1;';
  container.append(labelLayer);
  const clusterLabels = clusters.map((cluster) => {
    const label = document.createElement('div');
    label.className = 'scene-label cluster-label';
    label.style.cssText = 'position:absolute;left:0;top:0;white-space:nowrap;pointer-events:none;will-change:transform;line-height:1.6;text-align:left;';
    const english = document.createElement('span');
    english.textContent = String(cluster.en || '').toUpperCase();
    english.style.cssText = 'display:block;font:9px ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:2.7px;color:#8494ac;margin-bottom:5px;';
    const chinese = document.createElement('span');
    chinese.textContent = cluster.name;
    chinese.style.cssText = 'font:12px -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;letter-spacing:4px;color:#c2cddd;';
    label.append(english, chinese);
    labelLayer.append(label);
    return { label, cluster, position: vector(cluster.position).add(new THREE.Vector3(-4, -10, 1)) };
  });

  let records = [];
  let recordMap = new Map();
  let pickTargets = [];
  let bridges = [];
  let filterIds = null;
  let selectedId = null;
  let hovered = null;
  let width = Math.max(container.clientWidth, 1);
  let height = Math.max(container.clientHeight, 1);
  let disposed = false;
  let animation = null;
  let frame = 0;
  let lastTime = 0;
  let elapsed = 0;
  let autoRotateRequested = false;
  const pointer = new THREE.Vector2();
  const raycaster = new THREE.Raycaster();
  const projected = new THREE.Vector3();
  const scratch = new THREE.Vector3();
  const worldScratch = new THREE.Vector3();

  const selection = new THREE.Group();
  const ringPositions = [];
  for (let index = 0; index < 96; index++) {
    const theta = index / 96 * TAU;
    ringPositions.push(new THREE.Vector3(Math.cos(theta) * 1.4, Math.sin(theta) * 1.4, 0));
  }
  const ring = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(ringPositions), new THREE.LineBasicMaterial({ color: '#accbef', transparent: true, opacity: 0.3, depthWrite: false }));
  selection.add(ring);
  selection.visible = false;
  scene.add(selection);

  function refreshFilter() {
    for (const record of records) {
      record.active = filterIds === null || filterIds.has(record.node.id);
      record.halo.material.opacity = record.active ? record.haloOpacity : 0.055;
      record.core.material.opacity = record.active ? 1 : 0.12;
      if (record.spike) record.spike.material.opacity = record.active ? 0.6 : 0.015;
      record.children.forEach((child) => {
        child.core.material.opacity = record.active ? 0.75 : 0.06;
        child.halo.material.opacity = record.active ? 0.42 : 0.02;
      });
      record.orbit.material.opacity = record.active ? 0.075 : 0.012;
    }
    for (const bridge of bridges) bridge.line.material.opacity = bridge.a.active && bridge.b.active ? bridge.opacity : 0.014;
    for (const [id, dust] of dustByCluster) {
      const active = filterIds === null || records.some((record) => record.node.cluster === id && record.active);
      dust.material.uniforms.uOpacity.value = active ? 1 : 0.22;
    }
  }

  function buildBridges() {
    disposeGroup(bridgeGroup);
    bridges = [];
    const used = new Set();
    for (const record of records) {
      const neighbours = records.filter((candidate) => candidate !== record).map((candidate) => {
        const shared = (record.node.tags || []).filter((tag) => (candidate.node.tags || []).includes(tag)).length;
        const sameCluster = candidate.node.cluster === record.node.cluster;
        return { candidate, shared, distance: record.position.distanceTo(candidate.position), sameCluster };
      }).filter((item) => item.sameCluster || item.shared > 0)
        .sort((a, b) => (a.distance - a.shared * 3) - (b.distance - b.shared * 3));
      const count = records.length < 8 ? 1 : (hash(record.node.id) % 4 === 0 ? 2 : 1);
      for (const neighbour of neighbours.slice(0, count)) {
        const pair = [String(record.node.id), String(neighbour.candidate.node.id)].sort().join('|');
        if (used.has(pair) || neighbour.distance > 48) continue;
        used.add(pair);
        const middle = record.position.clone().add(neighbour.candidate.position).multiplyScalar(0.5);
        middle.z -= Math.min(neighbour.distance * 0.08, 3);
        middle.y += 0.45;
        const curve = new THREE.QuadraticBezierCurve3(record.position, middle, neighbour.candidate.position);
        const color = new THREE.Color(record.node.color || clusterMap.get(record.node.cluster)?.color || '#9fbde9');
        color.lerp(new THREE.Color('#adc0d5'), 0.5);
        const opacity = neighbour.sameCluster ? 0.16 : 0.09;
        const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(24)), new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthWrite: false }));
        bridgeGroup.add(line);
        bridges.push({ line, a: record, b: neighbour.candidate, opacity });
      }
    }
  }

  function setNodes(nextNodes) {
    if (hovered) setHovered(null);
    for (const record of records) record.label.remove();
    disposeGroup(content);
    records = [];
    recordMap = new Map();
    pickTargets = [];
    const clusterCounts = new Map();
    for (const node of nextNodes) {
      const random = seededRandom(hash(node.id));
      const position = vector(node.position);
      const color = node.color || clusterMap.get(node.cluster)?.color || '#a4c7ff';
      const group = new THREE.Group();
      group.position.copy(position);
      const size = 0.36 + random() * 0.23 + (node.featured ? 0.1 : 0);
      const haloOpacity = 0.85 + random() * 0.2;
      const halo = sprite(maps.halo, color, 4.2 + random() * 2.1, haloOpacity);
      const core = sprite(maps.core, '#f6faff', size, 1);
      group.add(halo, core);
      let spike = null;
      if (random() > 0.54 || node.featured) {
        spike = sprite(maps.spike, '#dcecff', 2.2 + random() * 1.4, 0.72);
        spike.material.rotation = 0.2 + random() * 0.5;
        group.add(spike);
      }
      const orbitRadius = 1.1 + random() * 0.7;
      const orbitPoints = [];
      for (let index = 0; index < 80; index++) {
        const theta = index / 80 * TAU;
        orbitPoints.push(new THREE.Vector3(Math.cos(theta) * orbitRadius, Math.sin(theta) * orbitRadius * 0.45, Math.sin(theta) * orbitRadius * 0.38));
      }
      const orbit = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(orbitPoints), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.075, depthWrite: false }));
      orbit.rotation.z = random() * Math.PI;
      group.add(orbit);
      const children = (node.children || []).map((child, index) => {
        const childGroup = new THREE.Group();
        const childCore = sprite(maps.core, '#e5efff', 0.11 + random() * 0.06, 0.75);
        const childHalo = sprite(maps.halo, color, 0.85, 0.42);
        childGroup.add(childHalo, childCore);
        group.add(childGroup);
        return { group: childGroup, core: childCore, halo: childHalo, phase: index * TAU / Math.max(node.children.length, 1) + random() * 0.4, radius: orbitRadius, tilt: orbit.rotation.z, speed: 0.035 + random() * 0.035 };
      });
      const label = document.createElement('div');
      label.className = 'scene-label node-label';
      label.textContent = node.name;
      label.style.cssText = 'position:absolute;left:0;top:0;white-space:nowrap;pointer-events:none;color:#acbbcf;font:11px -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;letter-spacing:1px;text-shadow:0 1px 9px #050810,0 0 12px #050810;will-change:transform;transition:color .2s,opacity .22s;';
      labelLayer.append(label);
      const clusterIndex = clusterCounts.get(node.cluster) || 0;
      clusterCounts.set(node.cluster, clusterIndex + 1);
      const record = { node, position, group, core, halo, spike, coreSize: size, haloOpacity, children, orbit, label, phase: random() * TAU, active: true, clusterIndex, screen: { x: 0, y: 0, visible: false } };
      halo.userData.record = record;
      content.add(group);
      records.push(record);
      recordMap.set(node.id, record);
      pickTargets.push(halo);
    }
    buildBridges();
    refreshFilter();
    systemExtent = constellationExtent(records.map((record) => record.position.toArray()));
    if (selectedId !== null && recordMap.has(selectedId)) selection.position.copy(recordMap.get(selectedId).position).add(content.position);
    else selection.visible = false;
  }

  // A camera move can also carry a lens change (the dive narrows the field of
  // view) and the veil. Callers pass a duration in ms or an options object.
  function animateCamera(target, position, options = {}) {
    const config = typeof options === 'number' ? { duration: options } : options;
    const duration = config.duration ?? 1250;
    const ease = config.ease || ((t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2));
    const toFov = config.fov ?? camera.fov;
    const fromVeil = config.fromVeil ?? null;
    const toVeil = config.toVeil ?? null;
    const fromContent = config.fromContent ? config.fromContent.clone() : null;
    const toContent = config.toContent ? config.toContent.clone() : null;
    controls.update();
    if (reducedMotion) {
      controls.target.copy(target);
      camera.position.copy(position);
      camera.fov = 43;
      camera.updateProjectionMatrix();
      if (toContent) content.position.copy(toContent);
      if (toVeil !== null) setVeil(toVeil);
      animation = null;
      config.onDone?.();
      return;
    }
    animation = {
      start: performance.now(),
      duration,
      ease,
      fromTarget: controls.target.clone(),
      target: target.clone(),
      fromPosition: camera.position.clone(),
      position: position.clone(),
      fromFov: camera.fov,
      toFov,
      fromVeil,
      toVeil,
      fromContent,
      toContent,
      onDone: config.onDone || null,
    };
  }

  // The constellation is pinned to the clicked star only while the camera flies
  // out of it. If anything interrupts that flight, shifting the camera by the
  // same vector restores the world origin without moving a pixel, so later
  // camera moves (reset, focusNode, a stored view) stay in world coordinates.
  function settleContent() {
    if (content.position.lengthSq() === 0) return;
    camera.position.sub(content.position);
    controls.target.sub(content.position);
    content.position.set(0, 0, 0);
    controls.update();
  }

  function markSelected(id) {
    selectedId = id;
    const record = recordMap.get(id);
    selection.visible = !!record;
    if (record) {
      selection.position.copy(record.position).add(content.position);
      ring.material.color.set(record.node.color || clusterMap.get(record.node.cluster)?.color || '#accbef');
    }
  }

  function focusNode(id) {
    const record = recordMap.get(id);
    if (!record) return;
    markSelected(id);
    const direction = camera.position.clone().sub(controls.target).normalize();
    const target = record.position.clone().add(content.position);
    // Stay inside the frame the system already has: pulling back to the world
    // distance made a tap on a small galaxy throw it away from the reader.
    const framed = systemFraming({ extent: systemExtent, fov: camera.fov, aspect: width / Math.max(height, 1) });
    const reach = systemMode
      ? Math.min(width < 700 ? 48 : 43, Math.max(18, framed * 0.72))
      : width < 700 ? 48 : 43;
    animateCamera(target, target.clone().add(direction.multiplyScalar(reach)));
  }

  function focusCluster(id) {
    const cluster = clusterMap.get(id);
    if (!cluster) return;
    const target = vector(cluster.position);
    const direction = camera.position.clone().sub(controls.target).normalize();
    animateCamera(target, target.clone().add(direction.multiplyScalar(width < 700 ? 73 : 62)), 1400);
  }

  function reset() {
    markSelected(null);
    settleContent();
    animateCamera(overviewTarget, overviewPosition, 1500);
  }

  // World map <-> one constellation. The camera falls into the clicked star
  // along the line it is already looking down, the scene is swapped at the
  // closest frame behind the veil, and the new constellation is then framed for
  // its own extent. That last step matters: the emerge used to fly back out to
  // the world overview, so a galaxy twenty units wide ended up a speck in a
  // viewport framed for a hundred and ten.
  // swap() must be synchronous: setNodes rebuilds the whole constellation.
  function transition({ dive = null, swap, destination = null, plan = null, frame = false } = {}) {
    const hasOrigin = Array.isArray(dive) && dive.length === 3;
    const config = plan || divePlan({ hasOrigin, reducedMotion });
    systemMode = Boolean(frame);
    animation = null;
    settleContent();
    const applyDestination = () => {
      if (destination) {
        controls.target.fromArray(destination.target);
        camera.position.fromArray(destination.position);
      } else {
        controls.target.copy(overviewTarget);
        camera.position.copy(overviewPosition);
      }
      controls.update();
    };
    // Approach the star from the side the reader is looking from, so it grows in
    // the middle of the screen. The old line ran from the world centre to the
    // camera, which slid the star in from the edge.
    const centre = hasOrigin ? vector(dive) : new THREE.Vector3();
    const approach = new THREE.Vector3(0, 0, 1);
    if (hasOrigin) {
      approach.copy(centre).sub(camera.position);
      if (approach.lengthSq() < 1e-6) approach.copy(camera.position).sub(controls.target);
      if (approach.lengthSq() < 1e-6) approach.set(0, 0, 1);
      approach.normalize();
    }
    // Where the new system comes to rest and the closer shot it blooms out of,
    // both in the coordinates the new scene is built in.
    const framedView = () => {
      const extent = constellationExtent(records.map((record) => record.position.toArray()));
      const aspect = width / Math.max(height, 1);
      const panel = frame && typeof frame === 'object' ? frame.panel : 0;
      const view = frameSystem({ extent, aspect, bias: panelBias({ width, panel }) });
      const back = approach.clone().negate();
      back.y += 0.18;
      if (back.lengthSq() < 1e-6) back.set(0, 0, 1);
      back.normalize();
      const right = new THREE.Vector3().crossVectors(new THREE.Vector3(0, 1, 0), back);
      if (right.lengthSq() < 1e-6) right.set(1, 0, 0);
      right.normalize().multiplyScalar(view.offset);
      const target = centre.clone().add(right);
      // When the reader fell in, the reveal simply continues the fall: it
      // starts where the dive stopped, so the new constellation fills the view
      // and settles into its frame with no jump in scale. A route-led entry has
      // no fall to continue, so it starts just outside the resting frame.
      const bloom = hasOrigin ? DIVE_DISTANCE : view.distance * 1.06;
      return {
        target,
        position: target.clone().add(back.clone().multiplyScalar(view.distance)),
        bloom: target.clone().add(back.clone().multiplyScalar(bloom)),
      };
    };
    // The group is pinned onto the clicked star for the swap. Moving the camera
    // and the target by the same vector afterwards puts the group back at the
    // origin without a frame of drift.
    const settleFrame = () => {
      camera.position.sub(centre);
      controls.target.sub(centre);
      content.position.set(0, 0, 0);
      controls.update();
    };
    if (config.instant) {
      if (hasOrigin) content.position.copy(centre);
      swap();
      if (frame) {
        const view = framedView();
        controls.target.copy(view.target);
        camera.position.copy(view.position);
        controls.update();
        settleFrame();
      } else {
        applyDestination();
      }
      camera.fov = 43;
      camera.updateProjectionMatrix();
      setVeil(0);
      return;
    }
    const position = hasOrigin
      ? centre.clone().sub(approach.clone().multiplyScalar(DIVE_DISTANCE))
      : camera.position.clone();
    animateCamera(centre, position, {
      duration: config.diveMs,
      ease: easeInOutCubic,
      fov: config.fov,
      fromVeil: 0,
      toVeil: config.veil,
      onDone: () => {
        // The new map is built around the origin of its own coordinate space.
        // Pinning the whole group onto the star that was just clicked is what
        // makes the galaxy open in place instead of at the middle of the world.
        if (hasOrigin) content.position.copy(centre);
        swap();
        if (!frame) {
          animateCamera(
            destination ? vector(destination.target) : overviewTarget.clone(),
            destination ? vector(destination.position) : overviewPosition.clone(),
            { duration: config.emergeMs, ease: easeOutCubic, fov: 43, fromVeil: config.veil, toVeil: 0 },
          );
          return;
        }
        const view = framedView();
        // The reveal picks up exactly where the fall stopped, so the new
        // constellation is seen from inside and then drawn back to its frame.
        // Easing both ends keeps the pull-out from starting at full speed.
        controls.target.copy(view.target);
        camera.position.copy(view.bloom);
        controls.update();
        animateCamera(view.target, view.position, {
          duration: config.emergeMs,
          ease: easeInOutCubic,
          fov: 43,
          fromVeil: config.veil,
          toVeil: 0,
          onDone: settleFrame,
        });
      },
    });
  }

  // A stored map view (returning to the world map) deserves the same courtesy.
  function flyTo(view, duration = 900) {
    if (!view) { reset(); return; }
    animateCamera(vector(view.target), vector(view.position), { duration, ease: easeOutCubic });
  }

  function project(position, offset = null) {
    projected.copy(position);
    if (offset) projected.add(offset);
    projected.project(camera);
    return { x: (projected.x * 0.5 + 0.5) * width, y: (-projected.y * 0.5 + 0.5) * height, visible: projected.z > -1 && projected.z < 1 && projected.x > -1.1 && projected.x < 1.1 && projected.y > -1.1 && projected.y < 1.1 };
  }

  // Labels that are snapped to whole pixels step one pixel at a time while a
  // galaxy turns slowly, and the eye reads that as a stutter. Sub-pixel values
  // let the compositor interpolate it away.
  const subpixel = (value) => Math.round(value * 100) / 100;

  function updateLabels() {
    const cameraDistance = camera.position.distanceTo(controls.target);
    // A framed galaxy rests further out than the world does, so its labels get
    // the distance the frame actually needs instead of a fixed 78 units.
    const framed = systemFraming({ extent: systemExtent, fov: camera.fov, aspect: width / Math.max(height, 1) });
    const labelReach = systemMode ? Math.max(78, framed * 1.15) : 78;
    const occupied = [];
    const clusterOpacity = clamp((cameraDistance - 37) / 36, 0, 0.82);
    for (const { label, position, cluster } of clusterLabels) {
      const point = project(position);
      const active = filterIds === null || records.some((record) => record.node.cluster === cluster.id && record.active);
      label.style.transform = `translate3d(${subpixel(point.x)}px,${subpixel(point.y)}px,0)`;
      label.style.opacity = point.visible ? String(clusterOpacity * (active ? 1 : 0.2)) : '0';
    }
    const ordered = [...records].sort((a, b) => {
      const priority = (record) => record.node.id === selectedId ? 3 : record === hovered ? 2 : record.active ? 1 : 0;
      return priority(b) - priority(a);
    });
    for (const record of ordered) {
      const point = project(record.position, content.position);
      record.screen = point;
      const important = record.node.id === selectedId || record === hovered;
      worldScratch.copy(record.position).add(content.position);
      // Hysteresis. A label that is already drawn only gives way once something
      // overlaps it properly, and a hidden one needs extra clearance before it
      // is shown, so labels stop blinking on and off while the camera turns.
      const shown = record.labelShown === true;
      const slack = shown ? -6 : 6;
      const reach = shown ? labelReach + 8 : labelReach;
      const near = cameraDistance < reach && camera.position.distanceTo(worldScratch) < reach + 22;
      const showAtOverview = width > 800 && (record.clusterIndex === 0 || record.clusterIndex === 3);
      let visible = point.visible && record.active && (important || near || showAtOverview);
      const labelWidth = Math.max(String(record.node.name).length * 12, 48);
      const x = point.x + 12;
      const y = point.y + 10;
      if (visible && !important) {
        if (x < 8 + slack || x + labelWidth > width - 12 - slack || y < 90 + slack || y > height - (systemMode && width <= 700 ? 96 : 65) - slack) visible = false;
        if (occupied.some((box) => x + slack < box.x + box.w && x + labelWidth - slack > box.x && y + slack < box.y + 27 && y + 20 - slack > box.y)) visible = false;
      }
      if (visible) occupied.push({ x: x - 10, y: y - 6, w: labelWidth + 24 });
      record.labelShown = visible;
      record.label.style.transform = `translate3d(${subpixel(x)}px,${subpixel(y)}px,0)`;
      record.label.style.opacity = visible ? String(important ? 1 : near ? 0.64 : 0.48) : '0';
      record.label.style.color = important ? '#eef5ff' : '#acbbcf';
    }
  }

  function setHovered(record, local) {
    if (hovered !== record) {
      hovered = record;
      renderer.domElement.style.cursor = record ? 'pointer' : 'grab';
      onHover(record?.node || null, local || { x: 0, y: 0 });
    } else if (record && local) onHover(record.node, local);
  }

  function pick(event) {
    const bounds = renderer.domElement.getBoundingClientRect();
    const x = event.clientX - bounds.left;
    const y = event.clientY - bounds.top;
    pointer.set(x / bounds.width * 2 - 1, -(y / bounds.height) * 2 + 1);
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects(pickTargets, false);
    const candidates = hits.map((hit) => hit.object.userData.record).filter((record) => record.active);
    candidates.sort((a, b) => Math.hypot(a.screen.x - x, a.screen.y - y) - Math.hypot(b.screen.x - x, b.screen.y - y));
    const record = candidates.find((item) => Math.hypot(item.screen.x - x, item.screen.y - y) < 29) || null;
    return { record, local: { x, y } };
  }

  let pointerStart = null;
  let dragged = false;
  const onPointerDown = (event) => {
    pointerStart = { x: event.clientX, y: event.clientY, id: event.pointerId };
    dragged = false;
    animation = null;
    settleContent();
    renderer.domElement.style.cursor = 'grabbing';
  };
  const onPointerMove = (event) => {
    if (pointerStart && Math.hypot(event.clientX - pointerStart.x, event.clientY - pointerStart.y) > 5) dragged = true;
    if (pointerStart || event.pointerType === 'touch') return;
    const { record, local } = pick(event);
    setHovered(record, local);
  };
  const onPointerUp = (event) => {
    if (pointerStart?.id !== event.pointerId) return;
    const wasDragged = dragged;
    pointerStart = null;
    renderer.domElement.style.cursor = hovered ? 'pointer' : 'grab';
    if (wasDragged || event.button !== 0) return;
    const { record } = pick(event);
    if (record) {
      focusNode(record.node.id);
      onSelect(record.node);
    }
  };
  const onPointerCancel = () => { pointerStart = null; dragged = false; };
  const onPointerLeave = () => setHovered(null);
  const onWheel = () => { animation = null; settleContent(); };
  const canvas = renderer.domElement;
  canvas.style.cursor = 'grab';
  canvas.addEventListener('pointerdown', onPointerDown);
  canvas.addEventListener('pointermove', onPointerMove);
  canvas.addEventListener('pointerleave', onPointerLeave);
  canvas.addEventListener('wheel', onWheel, { passive: true });
  window.addEventListener('pointerup', onPointerUp);
  window.addEventListener('pointercancel', onPointerCancel);

  function resize() {
    const previousCompact = width <= 650;
    width = Math.max(container.clientWidth, 1);
    height = Math.max(container.clientHeight, 1);
    const compact = width <= 650;
    if (compact !== previousCompact) {
      const wasOverview = controls.target.distanceTo(overviewTarget) < 1;
      overviewPosition.set(3, compact ? 47 : 29, compact ? 194 : 111);
      overviewTarget.set(0, compact ? -5 : 0, 0);
      if (wasOverview) {
        controls.target.copy(overviewTarget);
        camera.position.copy(overviewPosition);
        animation = null;
      }
    }
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.6));
    renderer.setSize(width, height, false);
    pointMaterials.forEach((material) => { material.uniforms.uPixelRatio.value = renderer.getPixelRatio(); });
  }
  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(container);

  function render(now) {
    if (disposed || document.hidden) return;
    frame = requestAnimationFrame(render);
    const delta = lastTime ? Math.min((now - lastTime) / 1000, 0.06) : 0;
    lastTime = now;
    if (!reducedMotion) elapsed += delta;
    if (animation) {
      const t = clamp((now - animation.start) / Math.max(animation.duration, 1), 0, 1);
      const eased = animation.ease(t);
      controls.target.lerpVectors(animation.fromTarget, animation.target, eased);
      camera.position.lerpVectors(animation.fromPosition, animation.position, eased);
      if (animation.fromContent && animation.toContent) content.position.lerpVectors(animation.fromContent, animation.toContent, eased);
      if (animation.toFov !== animation.fromFov) {
        camera.fov = animation.fromFov + (animation.toFov - animation.fromFov) * eased;
        camera.updateProjectionMatrix();
      }
      if (animation.fromVeil !== null) {
        setVeil(animation.fromVeil + (animation.toVeil - animation.fromVeil) * eased);
      }
      if (t === 1) {
        const done = animation.onDone;
        animation = null;
        if (done) done();
      }
    }
    controls.autoRotate = autoRotateRequested && !reducedMotion && !animation;
    controls.update(delta);
    for (const material of pointMaterials) material.uniforms.uTime.value = elapsed;
    for (const record of records) {
      const coreScale = width <= 650 ? 1.5 : 1;
      record.core.scale.setScalar(record.coreSize * coreScale);
      if (record.active) {
        record.halo.material.opacity = record.haloOpacity * (0.95 + Math.sin(elapsed * 0.45 + record.phase) * 0.05);
        record.core.material.opacity = 0.94 + Math.sin(elapsed * 0.6 + record.phase) * 0.06;
      }
      for (const child of record.children) {
        const theta = child.phase + elapsed * child.speed;
        const x = Math.cos(theta) * child.radius;
        const y = Math.sin(theta) * child.radius * 0.45;
        child.group.position.set(x * Math.cos(child.tilt) - y * Math.sin(child.tilt), x * Math.sin(child.tilt) + y * Math.cos(child.tilt), Math.sin(theta) * child.radius * 0.38);
      }
    }
    selection.quaternion.copy(camera.quaternion);
    ring.rotation.z = reducedMotion ? 0 : elapsed * 0.025;
    updateLabels();
    renderer.render(scene, camera);
  }

  function visibilityChanged() {
    cancelAnimationFrame(frame);
    lastTime = 0;
    if (!document.hidden && !disposed) frame = requestAnimationFrame(render);
  }
  function motionChanged(event) {
    reducedMotion = event.matches;
    controls.enableDamping = !reducedMotion;
    if (reducedMotion && animation) {
      controls.target.copy(animation.target);
      camera.position.copy(animation.position);
      camera.fov = 43;
      camera.updateProjectionMatrix();
      setVeil(0);
      animation = null;
      settleContent();
    }
  }
  document.addEventListener('visibilitychange', visibilityChanged);
  motionQuery.addEventListener('change', motionChanged);
  setNodes(nodes);
  resize();
  frame = requestAnimationFrame(render);

  return {
    getView(){animation=null;settleContent();return {position:camera.position.toArray(),target:controls.target.toArray()};},
    setView(view){if(!view)return;animation=null;settleContent();camera.position.fromArray(view.position);controls.target.fromArray(view.target);controls.update();},
    setNodes,
    setFilter(ids) {
      filterIds = ids == null ? null : new Set(ids);
      refreshFilter();
      if (hovered && !hovered.active) setHovered(null);
    },
    focusNode,
    focusCluster,
    transition,
    flyTo,
    reset,
    setAutoRotate(value) { autoRotateRequested = Boolean(value); },
    zoom(delta) {
      animation = null;
      settleContent();
      scratch.copy(camera.position).sub(controls.target);
      const distance = clamp(scratch.length() * Math.exp(-Number(delta) * 0.16), controls.minDistance, controls.maxDistance);
      camera.position.copy(controls.target).add(scratch.normalize().multiplyScalar(distance));
      controls.update();
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      cancelAnimationFrame(frame);
      resizeObserver.disconnect();
      document.removeEventListener('visibilitychange', visibilityChanged);
      motionQuery.removeEventListener('change', motionChanged);
      canvas.removeEventListener('pointerdown', onPointerDown);
      canvas.removeEventListener('pointermove', onPointerMove);
      canvas.removeEventListener('pointerleave', onPointerLeave);
      canvas.removeEventListener('wheel', onWheel);
      window.removeEventListener('pointerup', onPointerUp);
      window.removeEventListener('pointercancel', onPointerCancel);
      controls.dispose();
      disposeGroup(scene);
      records = [];
      bridges = [];
      pickTargets = [];
      recordMap.clear();
      dustByCluster.clear();
      pointMaterials.length = 0;
      Object.values(maps).forEach((map) => map.dispose());
      renderer.dispose();
      canvas.remove();
      labelLayer.remove();
    },
  };
}
