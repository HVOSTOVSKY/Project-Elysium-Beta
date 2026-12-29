/* VRM renderer for Eliza with Three.js and three-vrm */
import * as THREE from "three";
const Iris = await import("./iris.js" + new URL(import.meta.url).search);
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";
import {VRMLoaderPlugin, VRMUtils, VRMSpringBoneCollider, VRMSpringBoneColliderShapeCapsule,
  VRMSpringBoneColliderShapeSphere} from "@pixiv/three-vrm";

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const approach = (cur, goal, k) => cur + (goal - cur) * k;
const ROSE = 0xf4b8ca;

export async function create(stage, opts) {
  const body = new Body3D(stage, opts);
  // Load uncached motion files from $ELY_HOME/avatar via /avatar/moves.js. Noncommercial mocap clips must stay out of Git.
  let moves = null;
  try { moves = (await import("/avatar/moves.js")).default; }
  catch (e) { console.warn("движения не загрузились — стоит без мокапа:", e); }
  await body.load(opts.url, moves);
  return body;
}

// Motion capture on normalized bones
function decodeClip(c, mirror) {
  const raw = atob(c.data), bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  const v = new Int16Array(bytes.buffer);
  const n = c.n, bones = {};
  let at = 0;
  for (const [name, moves] of c.bones) {
    const len = moves ? n * 4 : 4, q = new Float32Array(len);
    for (let i = 0; i < len; i++) {
      const x = v[at + i] / 32767, comp = i % 4;
      // Mirror the VRM 0.x axes.
      q[i] = mirror && (comp === 0 || comp === 2) ? -x : x;
    }
    // Keep adjacent quaternions in the same hemisphere for interpolation.
    if (q.length > 4) {
      for (let k = 4; k < q.length; k += 4) {
        const d = q[k - 4] * q[k] + q[k - 3] * q[k + 1] + q[k - 2] * q[k + 2] + q[k - 1] * q[k + 3];
        if (d < 0) { q[k] = -q[k]; q[k + 1] = -q[k + 1]; q[k + 2] = -q[k + 2]; q[k + 3] = -q[k + 3]; }
      }
    }
    bones[name] = q; at += len;
  }
  const hips = new Float32Array(n * 3);
  for (let i = 0; i < n * 3; i++) {
    const x = v[at + i] / 16383;
    hips[i] = mirror && i % 3 !== 1 ? -x : x;
  }
  return {n, fps: c.fps, dur: (n - 1) / c.fps, bones, hips, v: c.v || 0};
}

const _qa = new THREE.Quaternion(), _qb = new THREE.Quaternion(), _qc = new THREE.Quaternion();
const ease = x => x * x * (3 - 2 * x);

function frameAt(c, time, loop) {
  const dur = c.dur || 1e-4;
  let tt = loop ? ((time % dur) + dur) % dur : Math.min(time, dur);
  let f = Math.min(tt * c.fps, c.n - 1);
  const i = Math.floor(f), j = loop ? (i + 1) % c.n : Math.min(i + 1, c.n - 1);
  return [i, j, f - i];
}
function readQuat(q, i, j, u, into) {
  if (q.length === 4) return into.fromArray(q);
  into.fromArray(q, i * 4);
  _qb.fromArray(q, j * 4);
  if (into.dot(_qb) < 0) _qb.set(-_qb.x, -_qb.y, -_qb.z, -_qb.w);
  return into.slerp(_qb, u);
}

class Motion {
  constructor(moves, mirror) {
    this.clips = {};
    for (const [name, c] of Object.entries(moves || {})) this.clips[name] = decodeClip(c, mirror);
    this.layers = []; this.pose = {}; this.hips = new THREE.Vector3();
  }
  has(name) { return !!this.clips[name]; }
  get current() { const l = this.layers[this.layers.length - 1]; return l ? l.name : ""; }
  get done() { const l = this.layers[this.layers.length - 1]; return !l || (!l.loop && l.t >= l.clip.dur); }
  // Crossfade clips over fade seconds.
  play(name, {fade = .3, loop = true, rate = 1, from = 0} = {}) {
    const clip = this.clips[name]; if (!clip) return false;
    const top = this.layers[this.layers.length - 1];
    if (top && top.name === name && top.loop === loop) { top.rate = rate; return true; }
    this.layers.push({name, clip, t: from, rate, loop, w: this.layers.length ? 0 : 1, fade: Math.max(.01, fade)});
    if (this.layers.length > 4) this.layers.shift();
    return true;
  }
  sampleInto(l, out, hips, k) {
    const c = l.clip;
    const [i, j, u] = frameAt(c, l.t, l.loop);
    // Blend across the loop boundary to hide discontinuities.
    let seam = 0;
    if (l.loop && c.dur > .6) {
      const rem = c.dur - (((l.t % c.dur) + c.dur) % c.dur);
      if (rem < .2) seam = 1 - rem / .2;
    }
    const [i0, j0, u0] = seam ? frameAt(c, 0, true) : [0, 0, 0];
    for (const [name, q] of Object.entries(c.bones)) {
      readQuat(q, i, j, u, _qa);
      if (seam) {
        readQuat(q, i0, j0, u0, _qc);
        if (_qa.dot(_qc) < 0) _qc.set(-_qc.x, -_qc.y, -_qc.z, -_qc.w);
        _qa.slerp(_qc, seam);
      }
      const cur = out[name] || (out[name] = new THREE.Quaternion());
      if (k >= 1) cur.copy(_qa);
      else { if (cur.dot(_qa) < 0) _qa.set(-_qa.x, -_qa.y, -_qa.z, -_qa.w); cur.slerp(_qa, k); }
    }
    const hipAt = (ii, jj, uu, into) => into.set(
      c.hips[ii * 3] + (c.hips[jj * 3] - c.hips[ii * 3]) * uu,
      c.hips[ii * 3 + 1] + (c.hips[jj * 3 + 1] - c.hips[ii * 3 + 1]) * uu,
      c.hips[ii * 3 + 2] + (c.hips[jj * 3 + 2] - c.hips[ii * 3 + 2]) * uu);
    hipAt(i, j, u, _v);
    if (seam) { hipAt(i0, j0, u0, _h); _v.lerp(_h, seam); }
    if (k >= 1) hips.copy(_v); else hips.lerp(_v, k);
  }
  update(dt) {
    if (!this.layers.length) return false;
    for (const l of this.layers) {
      l.t += dt * l.rate;
      l.t = l.loop ? l.t % l.clip.dur : Math.min(l.t, l.clip.dur);
    }
    const top = this.layers[this.layers.length - 1];
    top.w = Math.min(1, top.w + dt / top.fade);
    if (top.w >= 1) this.layers = [top];
    this.layers.forEach((l, i) => this.sampleInto(l, this.pose, this.hips, i ? ease(l.w) : 1));
    return true;
  }
}
const _v = new THREE.Vector3(), _h = new THREE.Vector3();

// Custom bloom with a transparent background
const QUAD_VS = "varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }";
const BLUR_FS = `uniform sampler2D tMap; uniform vec2 uDir; varying vec2 vUv;
void main(){ vec4 c = texture2D(tMap, vUv) * .2270;
  c += (texture2D(tMap, vUv + uDir * 1.3846) + texture2D(tMap, vUv - uDir * 1.3846)) * .3162;
  c += (texture2D(tMap, vUv + uDir * 3.2308) + texture2D(tMap, vUv - uDir * 3.2308)) * .0703;
  gl_FragColor = c; }`;
const MIX_FS = `uniform sampler2D tScene, tA, tB, tC; uniform float uStrength; varying vec2 vUv;
void main(){ vec4 s = texture2D(tScene, vUv);
  vec3 g = (texture2D(tA, vUv).rgb * .55 + texture2D(tB, vUv).rgb * .8 + texture2D(tC, vUv).rgb) * uStrength;
  float a = clamp(s.a + smoothstep(.15, .6, max(g.r, max(g.g, g.b))), 0., 1.);
  gl_FragColor = linearToOutputTexel(vec4(s.rgb + g, a)); }`;

class Glow {
  constructor(renderer, samples) {
    this.r = renderer;
    const rt = (extra = {}) => new THREE.WebGLRenderTarget(1, 1, {type: THREE.HalfFloatType, ...extra});
    this.sceneRT = rt({samples});
    this.bright = rt();
    this.levels = [0, 1, 2].map(() => [rt(), rt()]);
    this.cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2));
    this.quad.frustumCulled = false;
    this.blur = new THREE.ShaderMaterial({uniforms: {tMap: {value: null}, uDir: {value: new THREE.Vector2()}},
      vertexShader: QUAD_VS, fragmentShader: BLUR_FS, depthTest: false, depthWrite: false});
    this.mix = new THREE.ShaderMaterial({uniforms: {tScene: {value: this.sceneRT.texture},
      tA: {value: null}, tB: {value: null}, tC: {value: null}, uStrength: {value: 1}},
      vertexShader: QUAD_VS, fragmentShader: MIX_FS, depthTest: false, depthWrite: false});
    this.strength = 1;
  }
  setSize(w, h) {
    this.sceneRT.setSize(w, h);
    this.bright.setSize(Math.max(1, w >> 1), Math.max(1, h >> 1));
    this.levels.forEach((pair, i) => pair.forEach(t => t.setSize(Math.max(1, w >> (i + 1)), Math.max(1, h >> (i + 1)))));
    this.w = w; this.h = h;
  }
  pass(material, target) {
    this.quad.material = material;
    this.r.setRenderTarget(target);
    this.r.render(this.quad, this.cam);
  }
  render(scene, camera, glowOnly) {
    const r = this.r;
    r.setRenderTarget(this.sceneRT); r.clear(); r.render(scene, camera);
    r.setRenderTarget(this.bright); r.clear(); glowOnly();
    let src = this.bright;
    this.levels.forEach(([a, b], i) => {
      const w = Math.max(1, this.w >> (i + 1)), h = Math.max(1, this.h >> (i + 1));
      this.blur.uniforms.tMap.value = src.texture; this.blur.uniforms.uDir.value.set(1 / w, 0); this.pass(this.blur, a);
      this.blur.uniforms.tMap.value = a.texture; this.blur.uniforms.uDir.value.set(0, 1 / h); this.pass(this.blur, b);
      src = b;
    });
    const u = this.mix.uniforms;
    u.tA.value = this.levels[0][1].texture; u.tB.value = this.levels[1][1].texture; u.tC.value = this.levels[2][1].texture;
    u.uStrength.value = this.strength;
    this.pass(this.mix, null);
  }
}

class Body3D {
  constructor(stage, {mode = "bust", onDouble = null, quality = "high"} = {}) {
    this.stage = stage; this.mode = mode; this.onDouble = onDouble;
    // Low quality skips bloom and supersampling.
    this.quality = quality;
    this.state = "idle"; this.emotion = "neutral"; this.level = 0; this.mic = 0;
    this.wave = null; this.round = .5; this.neco = false;
    this.look = new THREE.Vector2(); this.lookGoal = new THREE.Vector2();
    this.lastPointer = 0; this.wanderAt = 0;
    this.blinkAt = performance.now() + 2000; this.blinkT = -1;
    this.weights = {};
    this.renderer = new THREE.WebGLRenderer({alpha: true, antialias: true,
      powerPreference: "low-power", premultipliedAlpha: true});
    this.renderer.setClearColor(0x000000, 0);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    // Supersample for cleaner edges.
    this.renderer.setPixelRatio(quality === "low" ? Math.min(devicePixelRatio || 1, 1.5)
      : mode === "body" ? Math.min((devicePixelRatio || 1) * 1.5, 1.75) : Math.min((devicePixelRatio || 1) * 2, 2.5));
    const canvas = this.renderer.domElement;
    canvas.className = "ely-canvas";
    // Handle context loss under GPU memory pressure.
    canvas.addEventListener("webglcontextlost", e => { e.preventDefault(); this.lost = true;
      console.warn("аватар: видеокарта отняла холст (мало видеопамяти)"); });
    canvas.addEventListener("webglcontextrestored", () => { this.lost = false; this.dropGlow("холст вернули"); });
    stage.appendChild(canvas);
    this.scene = new THREE.Scene();
    // Warm front key and pink accent
    const key = new THREE.DirectionalLight(0xffffff, 2.5); key.position.set(-.8, 1.7, 2.6);
    const fill = new THREE.HemisphereLight(0xf3eeff, 0x3a3038, .7);
    this.scene.add(key, fill);
    this.camera = mode === "body" ? new THREE.OrthographicCamera(0, 1, 1, 0, .1, 20)
      : new THREE.PerspectiveCamera(20, 1, .1, 20);
    this.clock = new THREE.Clock();
    this.target = new THREE.Object3D(); this.scene.add(this.target);
    // Desktop placement and behavior
    this.pos = new THREE.Vector2(0, 0); this.vel = new THREE.Vector2();
    this.act = "idle"; this.actUntil = 0; this.goalX = null; this.face = 0;
    this.gait = 0; this.errand = "";
    this.drag = null; this.poked = 0; this.sitK = 0; this.waveK = 0;
    this.eggs = {}; this.chibiK = 0; this.pokes = []; this.shakes = [];
    this.lastDir = 0; this.danceT = 0;
    this.motion = null; this.once = null; this.seated = false; this.fidgetAt = performance.now() + 12000;
    this.gm = "";                 // GM scene state from avatar.js
    this.floorPx = +(new URLSearchParams(location.search).get("floor") || 0);
    this.glow = null; this.glowing = new Set(); this.noGlow = new Set();
    new ResizeObserver(() => this.resize()).observe(stage);
    if (mode === "body") this.bindPointer(canvas);
  }

  async load(url, moves) {
    const loader = new GLTFLoader();
    loader.register(parser => new VRMLoaderPlugin(parser));
    const gltf = await loader.loadAsync(url);
    const vrm = gltf.userData.vrm;
    if (!vrm) throw new Error("в файле нет VRM");
    VRMUtils.removeUnnecessaryVertices(gltf.scene);
    if (VRMUtils.combineSkeletons) VRMUtils.combineSkeletons(gltf.scene);
    VRMUtils.rotateVRM0(vrm);
    // The loader turns VRM 0.x models away from the negative Z axis.
    this.baseYaw = vrm.scene.rotation.y;
    this.mirror = String((vrm.meta && vrm.meta.metaVersion) || "") === "0";
    vrm.scene.traverse(o => { o.frustumCulled = false; });
    this.vrm = vrm; this.scene.add(vrm.scene);
    if (vrm.lookAt) vrm.lookAt.target = this.target;
    vrm.scene.updateMatrixWorld(true);
    const head = this.bone("head").getWorldPosition(new THREE.Vector3());
    const hips = this.bone("hips").getWorldPosition(new THREE.Vector3());
    this.headY = head.y; this.hipsY = hips.y; this.height = head.y + .14;
    this.base = {};          // Normalized bone rotations in the rest pose
    for (const name of BONES) { const b = this.bone(name); if (b) this.base[name] = b.quaternion.clone(); }
    // Preserve rest-pose toe rotation for heeled shoes.
    for (const name of ["leftToes", "rightToes"]) { const b = this.bone(name); if (b) this.base[name] = b.quaternion.clone(); }
    this.hipsBase = this.bone("hips").position.clone();
    // Palm direction for handsOnLap
    this.palmSign = {};
    for (const side of ["left", "right"]) { const pn = this.palmNormal(side); this.palmSign[side] = pn && pn[1].y > 0 ? -1 : 1; }
    this.raw = name => this.vrm.humanoid.getRawBoneNode(name);
    this.shape();
    this.rawScale = {};
    for (const name of ["head", "leftUpperLeg", "rightUpperLeg", "leftUpperArm", "rightUpperArm"]) {
      const b = this.raw(name); if (b) this.rawScale[name] = b.scale.clone();
    }
    this.extras();
    this.irisHips = new THREE.Vector3();
    this.pulses = new Map();
    vrm.scene.traverse(o => {
      if (o.isMesh) for (const m of [].concat(o.material)) {
        if (m.name === "ElysiumPulse" && !m.isOutline && m.emissive)
          this.pulses.set(m, [m, m.emissive.clone(), m.color.clone()]);
      }
    });
    this.tune();
    this.signature();
    this.fitBody();
    this.cloth();
    if (moves) {
      this.motion = new Motion(moves, this.mirror);
      // Separate upper-body gestures from locomotion.
      this.upper = new Motion(moves, this.mirror); this.upperK = 0;
      this.motion.play(this.clip("idle"), {fade: 1.2});
    }
    if (this.renderer.capabilities.isWebGL2 && this.quality !== "low") {
      // Use up to eight MSAA samples even in full screen.
      this.glow = new Glow(this.renderer, Math.min(8, this.renderer.capabilities.maxSamples || 4));
      this.prepGlow();
    }
    // Set head scale before caching proportions.
    this.headScale = .93;
    this.applyScale(0);
    this.resize();
    if (this.mode === "body") { this.pos.x = this.worldW * .82; this.pos.y = this.floorY; }
    this.loop();
  }
  bone(name) { return this.vrm && this.vrm.humanoid.getNormalizedBoneNode(name); }
  // Prefer standing speech from ZeroEGGS (z_*).
  // Bandai feminine (f_*) → UAL.
  clip(name) {
    if (name === "walk" && this.motion?.has("heart_walk")) return "heart_walk";
    for (const c of ["z_" + name, "f_" + name]) if (this.motion && this.motion.has(c)) return c;
    return name;
  }
  // Match speech motion to the tone of the reply.
  talkClip() {
    const by = {smirk: "talk_sarcastic", argue: "disagree", annoyed: "disagree", happy: "talk_happy",
      proud: "talk_happy", love: "talk_flirty", soft: "talk_flirty", curious: "think",
      confused: "think", sleepy: "talk_flirty", think: "think"}[this.emotion] || "talk";
    if (by === "talk" && this.motion?.has("heart_talk")) return "heart_talk";
    const c = this.clip(by);
    return this.motion && this.motion.has(c) ? c : "";
  }

  // Adjust leg proportions.
  shape() {
    const widen = (name, k) => { const b = this.raw(name); if (b) { b.scale.x *= k; b.scale.z *= k; } };
    // Widen the legs in the mesh.
    const hip = 1.04, thigh = 1.04, calf = 1;       // Final width in world space
    widen("hips", hip); widen("spine", 1 / hip);
    for (const side of ["left", "right"]) {
      widen(side + "UpperLeg", thigh / hip);
      widen(side + "LowerLeg", calf / thigh);
      widen(side + "Foot", 1 / calf);
    }
    this.vrm.scene.updateMatrixWorld(true);
  }

  // Accessories over the base model
  extras() {
    // Attach ears and crown to the raw bone.
    const head = this.raw("head") || this.bone("head"), neck = this.bone("neck");
    // Account for the reversed local axes in VRM 0.x.
    const zf = this.mirror ? -1 : 1;
    this.zf = zf;
    this.halo = new THREE.Group();
    const leaf = new THREE.CircleGeometry(.026, 16); leaf.scale(1, .34, 1);
    this.leaves = [];
    for (let i = 0; i < 19; i++) {
      const a = THREE.MathUtils.degToRad(128 + (412 - 128) * i / 18);
      const m = new THREE.MeshBasicMaterial({color: 0xffc8dc, transparent: true, opacity: .5,
        depthWrite: false, side: THREE.DoubleSide});
      const l = new THREE.Mesh(leaf, m); this.glowing.add(m);
      l.position.set(Math.cos(a) * .2, -Math.sin(a) * .2, 0);
      l.rotation.z = -a + Math.PI / 2 + (i % 2 ? .38 : -.38);
      this.halo.add(l); this.leaves.push(l);
    }
    this.halo.position.set(0, .07, -.12 * zf);
    head.add(this.halo);
    this.collar = new THREE.Mesh(new THREE.TorusGeometry(.058, .0035, 8, 48),
      new THREE.MeshBasicMaterial({color: ROSE, transparent: true, opacity: .4, depthWrite: false}));
    this.collar.rotation.x = Math.PI / 2; this.collar.position.set(0, .02, .005 * zf);
    neck.add(this.collar);
    // Cat ears for Neco-Arc
    this.ears = new THREE.Group();
    const earGeo = new THREE.ConeGeometry(.055, .12, 4);
    const earMat = new THREE.MeshStandardMaterial({color: 0x2b252a, roughness: .7});
    const innerMat = new THREE.MeshStandardMaterial({color: 0xc9758f, roughness: .8});
    for (const s of [-1, 1]) {
      const ear = new THREE.Mesh(earGeo, earMat);
      ear.position.set(s * .085, .25, -.02 * zf); ear.rotation.z = -s * .4;
      const inner = new THREE.Mesh(new THREE.ConeGeometry(.034, .08, 4), innerMat);
      inner.position.set(0, -.012, .016 * zf); ear.add(inner);
      this.ears.add(ear);
    }
    this.ears.visible = false; head.add(this.ears);
  }

  // Head and leg scaling
  applyScale(c) {
    const head = this.raw("head");
    if (head && this.rawScale.head) head.scale.copy(this.rawScale.head).multiplyScalar(this.headScale * (1 + .85 * c));
    for (const leg of ["leftUpperLeg", "rightUpperLeg"]) {
      const b = this.raw(leg); if (b && this.rawScale[leg]) b.scale.copy(this.rawScale[leg]).multiplyScalar(1 - .2 * c);
    }
    this.sceneScale = 1 - .38 * c;
    this.vrm.scene.scale.setScalar(this.sceneScale);
    this.vrm.scene.updateMatrixWorld(true);
    const sb = this.vrm.springBoneManager;
    if (sb) { sb.setInitState(); sb.reset(); }
    this.chibiOn = c > .5;
  }

  // Shader shadows, outlines and rim light
  tune() {
    const rose = new THREE.Color(.42, .22, .32), ink = new THREE.Color(.16, .08, .13);
    const aniso = Math.min(8, this.renderer.capabilities.getMaxAnisotropy());
    this.vrm.scene.traverse(o => {
      if (!o.isMesh) return;
      for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
        // Cut out hair and lace using alpha.
        if (m.alphaTest > 0 && this.quality !== "low") m.alphaToCoverage = true;
        for (const key of ["map", "shadeMultiplyTexture", "normalMap"]) if (m[key]) { m[key].anisotropy = aniso; m[key].needsUpdate = true; }
        if (!("shadingToonyFactor" in m)) continue;
        const n = m.name || "";
        if (this.pulses.size || n.startsWith("EliAsphodel")) continue;
        // Odette uses Chinese material names.
        const eye = /eye|目|瞳|目光/i.test(n), face = /face|颜|睫眉|白目/i.test(n);
        const cloth = /cloth|tops|bottoms|shoes|skirt|sleeve|stocking|boot|ElizaCloth|ElizaSkirt|ElizaSleeve|ElizaStock|ElizaBoot/i.test(n);
        if (face) {
          // Light the face evenly.
          m.shadingToonyFactor = .95; m.shadingShiftFactor = .5;
        } else if (!eye) {
          m.shadingToonyFactor = .88;
          m.shadingShiftFactor = Math.max(-.2, Math.min(.1, m.shadingShiftFactor));
        }
        if (!eye && m.parametricRimColorFactor) {
          m.parametricRimColorFactor.copy(cloth ? rose.clone().multiplyScalar(.45) : rose);
          m.parametricRimFresnelPowerFactor = 3.2;
          m.parametricRimLiftFactor = .06;
          m.rimLightingMixFactor = 1;
        }
        if (m.outlineColorFactor) m.outlineColorFactor.copy(ink);
        if (m.isOutline || m.outlineWidthMode === "worldCoordinates") m.outlineWidthFactor *= 1.7;
        m.needsUpdate = true;
      }
    });
  }

  // Eliza face overlay
  signature() {
    const scene = this.vrm.scene;
    // Blend hair ends toward dusty rose.
    this.hairU = {uTime: {value: 0}, uTop: {value: 1}, uBottom: {value: 0}, uGlow: {value: .55}};
    const hair = [];
    scene.traverse(o => {
      if (!o.isSkinnedMesh) return;
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      if (mats.some(m => /hair/i.test(m.name || ""))) hair.push(o);
    });
    for (const mesh of this.pulses.size ? [] : hair) {
      const src = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material;
      // Add a hair outline.
      {
        const line = new THREE.MeshBasicMaterial({color: 0x2a1622, side: THREE.BackSide,
          map: src.map || null, alphaTest: src.alphaTest || .45});
        line.onBeforeCompile = sh => {
          sh.vertexShader = sh.vertexShader.replace("#include <skinning_vertex>",
            "#include <skinning_vertex>\n  transformed += normalize(objectNormal) * 0.0016;");
          sh.fragmentShader = sh.fragmentShader.replace("#include <map_fragment>",
            "#include <map_fragment>\n  diffuseColor.rgb = diffuse;");
        };
        const hull = new THREE.SkinnedMesh(mesh.geometry, line); this.noGlow.add(line);
        hull.bind(mesh.skeleton, mesh.bindMatrix);
        hull.position.copy(mesh.position); hull.quaternion.copy(mesh.quaternion); hull.scale.copy(mesh.scale);
        hull.frustumCulled = false;
        mesh.parent.add(hull);
      }
      for (const kind of ["tint", "glow"]) {
        const mat = new THREE.MeshBasicMaterial({color: kind === "tint" ? 0xc9758f : 0xffd8e8,
          map: src.map || null, transparent: true, depthWrite: false,
          alphaTest: src.alphaTest || .45, side: src.side,
          blending: kind === "glow" ? THREE.AdditiveBlending : THREE.NormalBlending,
          polygonOffset: true, polygonOffsetFactor: kind === "tint" ? -1 : -2, polygonOffsetUnits: kind === "tint" ? -1 : -2});
        mat.onBeforeCompile = sh => {
          Object.assign(sh.uniforms, this.hairU);
          sh.vertexShader = "varying float vWY;\n" + sh.vertexShader.replace("#include <skinning_vertex>",
            "#include <skinning_vertex>\n  vWY = (modelMatrix * vec4(transformed, 1.0)).y;");
          sh.fragmentShader = "varying float vWY;\nuniform float uTime, uTop, uBottom, uGlow;\n" + sh.fragmentShader
            .replace("#include <map_fragment>", "#include <map_fragment>\n  diffuseColor.rgb = diffuse;")
            .replace("#include <dithering_fragment>", (kind === "tint"
              ? "float tip = 1.0 - smoothstep(uBottom, uTop, vWY);\n  gl_FragColor.a *= tip * tip * 0.5;\n"
              : "float tip = 1.0 - smoothstep(uBottom, mix(uBottom, uTop, 0.55), vWY);\n" +
                "  float line = smoothstep(0.86, 1.0, 0.5 + 0.5 * sin(vWY * 70.0 + uTime * 2.2));\n" +
                "  gl_FragColor.a *= tip * line * uGlow;\n") + "#include <dithering_fragment>");
        };
        const layer = new THREE.SkinnedMesh(mesh.geometry, mat);
        if (kind === "tint") this.noGlow.add(mat);
        layer.bind(mesh.skeleton, mesh.bindMatrix);
        layer.position.copy(mesh.position); layer.quaternion.copy(mesh.quaternion); layer.scale.copy(mesh.scale);
        layer.frustumCulled = false; layer.renderOrder = 2;
        mesh.parent.add(layer);
      }
    }
    // Light the irises during thought.
    // tools/eliza_vrm.py).
    this.irises = [];
    scene.traverse(o => {
      if (!o.isMesh) return;
      for (const m of Array.isArray(o.material) ? o.material : [o.material])
        if (/iris/i.test(m.name || "") && !/^Iris /.test(m.name) && m.emissive) this.irises.push(m);
    });
    // The asphodel replaces the chest brooch.
    let suit = this.pulses.size > 0;
    this.suitMats = [];
    scene.traverse(o => {
      if (o.isMesh) for (const m of [].concat(o.material))
        if (/body/i.test(m.name || "") && m.emissiveMap && !m.isOutline) { suit = true; this.suitMats.push(m); }
    });
    this.collar.visible = !suit; this.suit = suit;
    // Joint chain for the cat tail
    this.tail = new THREE.Group(); this.tailLinks = [];
    const linkMat = new THREE.MeshStandardMaterial({color: 0xe9dce6, roughness: .8});
    let parent = this.tail;
    for (let i = 0; i < 9; i++) {
      const link = new THREE.Group();
      const seg = new THREE.Mesh(new THREE.CapsuleGeometry(.018 - i * .0012, .035, 4, 8),
        i > 6 ? new THREE.MeshStandardMaterial({color: 0xc9758f, roughness: .8}) : linkMat);
      seg.position.y = .03; link.add(seg);
      link.position.y = i ? .05 : 0;
      parent.add(link); this.tailLinks.push(link); parent = link;
    }
    this.tail.position.set(0, -.02, -.1 * this.zf); this.tail.rotation.x = -2.2 * this.zf;
    this.tail.visible = false;
    this.bone("hips").add(this.tail);
  }

  // Estimate body thickness from the mesh.
  fitBody() {
    const kids = {hips: "spine", spine: "chest", chest: "upperChest", upperChest: "neck",
      leftUpperLeg: "leftLowerLeg", rightUpperLeg: "rightLowerLeg", leftLowerLeg: "leftFoot", rightLowerLeg: "rightFoot",
      leftUpperArm: "leftLowerArm", rightUpperArm: "rightLowerArm", leftLowerArm: "leftHand", rightLowerArm: "rightHand"};
    const V = () => new THREE.Vector3(), segs = {}, byNode = new Map();
    this.vrm.scene.updateMatrixWorld(true);
    for (const [n, c] of Object.entries(kids)) {
      const a = this.raw(n), b = this.raw(c);
      if (a && b) { byNode.set(a, n); segs[n] = {a: a.getWorldPosition(V()), b: b.getWorldPosition(V()), d: []}; }
    }
    const v = V(), seg = V(), foot = V();
    this.vrm.scene.traverse(o => {
      if (!o.isSkinnedMesh || [].concat(o.material).some(m => /hair/i.test((m && m.name) || ""))) return;
      const g = o.geometry, si = g.attributes.skinIndex, sw = g.attributes.skinWeight, pos = g.attributes.position;
      if (!si || !sw || !pos) return;
      const bones = o.skeleton.bones, step = Math.max(1, Math.floor(pos.count / 8000));
      for (let i = 0; i < pos.count; i += step) {
        let best = -1, bw = 0;
        for (let k = 0; k < 4; k++) { const w = sw.getComponent(i, k); if (w > bw) { bw = w; best = si.getComponent(i, k); } }
        const name = bw >= .55 ? byNode.get(bones[best]) : null; if (!name) continue;
        o.getVertexPosition(i, v); o.localToWorld(v);
        const sg = segs[name]; seg.subVectors(sg.b, sg.a);
        const t = foot.subVectors(v, sg.a).dot(seg) / Math.max(1e-8, seg.lengthSq());
        if (t <= .08 || t >= .92) continue;         // Sample mid-bone to exclude thicker joints.
        foot.copy(sg.a).addScaledVector(seg, t);
        const dd = v.distanceTo(foot);
        sg.d.push(dd);
        // Bone front on a model facing +Z
        if (v.z - foot.z > .75 * dd) (sg.f || (sg.f = [])).push(dd);
      }
    });
    this.fit = {};
    for (const [n, sg] of Object.entries(segs)) {
      if (sg.d.length < 12) continue;
      sg.d.sort((x, y) => x - y);
      this.fit[n] = sg.d[Math.floor(sg.d.length * .85)];
      if (sg.f && sg.f.length >= 6) { sg.f.sort((x, y) => x - y); this.fit[n + "Front"] = sg.f[Math.floor(sg.f.length * .8)]; }
    }
  }
  // Measure mesh thickness on both sides.
  thick(name, fallback, lo = .02, hi = .2) {
    const f = this.fit || {};
    const v = f[name] ?? (name.startsWith("left") ? f["right" + name.slice(4)] : name.startsWith("right") ? f["left" + name.slice(5)] : undefined);
    return clamp(v ?? fallback, lo, hi);
  }

  // Add weight to skirt physics.
  cloth() {
    const sb = this.vrm.springBoneManager;
    this.skirt = [];
    if (!sb) return;
    for (const j of sb.joints) {
      const n = (j.bone && j.bone.name) || "";
      if (!/skirt/i.test(n) || /coat/i.test(n)) continue;
      j.settings.gravityDir.set(0, -1, 0);
      // Keep skirt nodes clear of the body.
      j.settings.hitRadius = /end/i.test(n) ? .022 : .016;
      this.skirt.push(j);
    }
    this.drapeK = -1;
    if (!this.skirt.length) return;
    // Skirt strips run from waist to hem.
    this.vrm.scene.updateMatrixWorld(true);
    const byBone = new Map(this.skirt.map(j => [j.bone, j])), V = () => new THREE.Vector3();
    this.skirtChains = this.skirt.filter(j => !byBone.has(j.bone.parent)).map(root => {
      const links = [];
      for (let j = root; j && j.child; j = byBone.get(j.child))
        links.push({bone: j.bone, child: j.child, rest: j.bone.quaternion.clone(), tip: j.child.position.clone(),
          len: j.bone.getWorldPosition(V()).distanceTo(j.child.getWorldPosition(V()))});
      return links;
    }).filter(c => c.length);
    // Blender export
    if (this.skirt[0].colliderGroups.length >= 8) return;
    // Fill VRoid collider gaps with capsules along thighs, shins and forearms and a sphere on each hand.
    const raw = n => this.raw(n);
    const cap = (bone, child, r, from = 0, to = 1) => {
      const b = raw(bone), c = raw(child); if (!b || !c) return null;
      const tail = c.position.clone();
      const shape = new VRMSpringBoneColliderShapeCapsule({offset: tail.clone().multiplyScalar(from),
        tail: tail.clone().multiplyScalar(to), radius: r});
      const col = new VRMSpringBoneCollider(shape); b.add(col); return col;
    };
    const ball = (bone, child, r, at = .45) => {
      const b = raw(bone), c = raw(child); if (!b || !c) return null;
      const col = new VRMSpringBoneCollider(new VRMSpringBoneColliderShapeSphere({
        offset: c.position.clone().multiplyScalar(at), radius: r}));
      b.add(col); return col;
    };
    const cols = [];
    for (const side of ["left", "right"]) {
      const thigh = this.thick(side + "UpperLeg", .066), calf = this.thick(side + "LowerLeg", .052);
      cols.push(cap(side + "UpperLeg", side + "LowerLeg", thigh, .05, 1),
        cap(side + "LowerLeg", side + "Foot", calf, 0, .9),
        ball(side + "LowerLeg", side + "Foot", (thigh + calf) / 2 + .004, 0),
        cap(side + "LowerArm", side + "Hand", this.thick(side + "LowerArm", .034, .02, .07), .15, 1),
        ball(side + "Hand", side + "MiddleProximal", .045, .5));
    }
    const group = {colliders: cols.filter(Boolean), name: "eliza-skirt"};
    for (const j of this.skirt) j.colliderGroups.push(group);
    // Register the added colliders.
    sb.addJoint(this.skirt[0]);
  }
  // Give standing fabric some weight and flexibility.
  drape(k) {
    if (!this.skirt.length) return;
    const cur = this.motion ? this.motion.current : "";
    const seated = this.seated || this.sitK > .2 || /^sit|crouch/.test(cur) || !!(this.gm && this.mode !== "body")
      || /^(sit|sitBack|sleepSit)$/.test(this.poseWant || "") && (this.mix ? this.mix.legs > .5 : true);
    const was = this.drapeK;
    this.drapeK = was < 0 ? (seated ? 1 : 0) : approach(was, seated ? 1 : 0, Math.min(1, k * 2.5));
    if (was > .02 && this.drapeK <= .02) for (const j of this.skirt) j.reset();   // Reset fabric when standing up.
    if (this.skirtSet) return;
    this.skirtSet = true;
    for (const j of this.skirt) {
      j.settings.gravityPower = .55; j.settings.stiffness = .22; j.settings.dragForce = .22;
      j.settings.gravityDir.set(0, -1, 0);
    }
  }

  // Drape the seated skirt over the thighs.
  holdSkirt() {
    const free = 1 - (this.drapeK > 0 ? this.drapeK : 0);
    if (!(free > .01) || !this.skirtChains) return;
    const V = () => new THREE.Vector3(), parentQ = new THREE.Quaternion(), rest = V(), cur = V(), q = new THREE.Quaternion();
    const LIMIT = [.12, .35, .6, .9];
    for (const chain of this.skirtChains) chain.forEach((link, i) => {
      const lim = LIMIT[Math.min(i, LIMIT.length - 1)];
      link.bone.parent.getWorldQuaternion(parentQ);
      rest.copy(link.tip).applyQuaternion(link.rest).applyQuaternion(parentQ).normalize();
      cur.copy(link.child.getWorldPosition(V())).sub(link.bone.getWorldPosition(V())).normalize();
      const ang = Math.acos(clamp(rest.dot(cur), -1, 1));
      if (ang <= lim) return;
      const to = rest.clone().lerp(cur, lim / ang).normalize();
      q.setFromUnitVectors(cur, to);
      const part = new THREE.Quaternion().slerp(q, free);
      link.bone.quaternion.premultiply(parentQ.clone().invert().multiply(part).multiply(parentQ));
      link.bone.updateMatrix(); link.bone.updateMatrixWorld(true);
    });
  }

  layLap() {
    const w = this.drapeK; if (!(w > .01) || !this.skirtChains) return;
    const B = n => this.bone(n), V = () => new THREE.Vector3(), sc = this.sceneScale || 1;
    const legs = {};
    for (const side of ["left", "right"]) {
      const u = B(side + "UpperLeg"), kn = B(side + "LowerLeg"), f = B(side + "Foot"); if (!u || !kn || !f) return;
      const U = u.getWorldPosition(V()), K = kn.getWorldPosition(V()), F = f.getWorldPosition(V());
      legs[side] = {U, K, F, a: K.clone().sub(U), c: F.clone().sub(K),
        r: (this.thick(side + "UpperLeg", .07) + .016) * sc, rt: (this.thick(side + "UpperLegFront", .06) + .016) * sc,
        rc: (this.thick(side + "LowerLeg", .055) + .016) * sc};
    }
    const L = legs.left, Rg = legs.right, up = V().set(0, 1, 0);
    const fwd = L.a.clone().add(Rg.a).setY(0).normalize();
    const lat = V().crossVectors(up, fwd).normalize();          // Toward her left
    const hipC = B("hips").getWorldPosition(V()), rh = (this.thick("hips", .14, .08, .22) + .012) * sc;
    // Interpolate along the thigh surface.
    const onLeg = (Lg, out, t, ang) => {
      const ry = Lg.rt, rx = Lg.r;
      const rr = 1 / Math.sqrt((Math.cos(ang) / ry) ** 2 + (Math.sin(ang) / rx) ** 2);
      const dir = up.clone().multiplyScalar(Math.cos(ang)).addScaledVector(out, Math.sin(ang));
      if (t <= 1) return Lg.U.clone().addScaledVector(Lg.a, t).addScaledVector(dir, rr);
      // Continue along the shin past the knee.
      const k = Math.min(1, (t - 1) * Lg.a.length() / Math.max(1e-4, Lg.c.length()));
      const shinFront = fwd.clone().multiplyScalar(Math.cos(ang)).addScaledVector(out, Math.sin(ang));
      return Lg.K.clone().addScaledVector(Lg.c, k).addScaledVector(shinFront, Lg.rc)
        .addScaledVector(up, Math.max(0, 1 - k * 4) * rr * .6);
    };
    // Step along the curve until the distance threshold is met.
    const walk = (P, curve, t0, len) => {
      let t = t0, C = null;
      for (; t <= 2.2; t += .01) { C = curve(t); if (C.distanceTo(P) >= len) break; }
      return {t, C: P.clone().addScaledVector(C.sub(P).normalize(), len)};
    };
    const outOf = p => {
      for (const Lg of [L, Rg]) for (const [a, b, r] of [[Lg.U, Lg.K, Math.min(Lg.r, Lg.rt) * .95], [Lg.K, Lg.F, Lg.rc]]) {
        const ab = b.clone().sub(a), t = clamp(p.clone().sub(a).dot(ab) / ab.lengthSq(), 0, 1);
        const c = a.clone().addScaledVector(ab, t), d = p.clone().sub(c), n = d.length();
        if (n < r && n > 1e-5) p.copy(c).addScaledVector(d.divideScalar(n), r);
      }
      const d = p.clone().sub(hipC), n = d.length();
      if (n < rh && n > 1e-5) p.copy(hipC).addScaledVector(d.divideScalar(n), rh);
      return p;
    };
    const parentQ = new THREE.Quaternion(), restDir = V(), q = new THREE.Quaternion();
    for (const chain of this.skirtChains) {
      const root = chain[0].bone.getWorldPosition(V());
      const off = root.clone().sub(hipC), side = off.dot(lat) >= 0 ? "left" : "right";
      const Lg = legs[side], out = lat.clone().multiplyScalar(side === "left" ? 1 : -1);
      // Waist position starts at the front.
      const a = Math.abs(Math.atan2(off.dot(lat), off.dot(fwd)));
      const lerp = (x, x0, x1, y0, y1) => y0 + (y1 - y0) * clamp((x - x0) / (x1 - x0), 0, 1);
      const curve = a < .3 ? t => onLeg(L, lat, t, -.8).add(onLeg(Rg, lat.clone().negate(), t, -.8)).multiplyScalar(.5)
          .addScaledVector(up, .012 * sc)                       // Bridge the gap between thighs.
        : a < 1.15 ? t => onLeg(Lg, out, t, lerp(a, .3, 1.15, -.45, .55))
        : a < 2.2 ? t => onLeg(Lg, out, t * .85, lerp(a, 1.15, 2.2, .75, 1.45))
        : t => {                    // Drape the back down to the seat.
          const seatY = Math.min(L.U.y, Rg.U.y) - Math.min(L.rt, Rg.rt) * .9, drop = Math.max(.01, root.y - seatY);
          const d = t * .3 * sc;
          return d <= drop ? outOf(root.clone().addScaledVector(up, -d).addScaledVector(fwd, -.02 * sc))
            : root.clone().setY(seatY).addScaledVector(fwd, d - drop).addScaledVector(fwd, -.02 * sc);
        };
      // Start the path at the waistband.
      const proj = Lx => clamp(root.clone().sub(Lx.U).dot(Lx.a) / Lx.a.lengthSq(), 0, .9);
      let P = root, t = a < .3 ? (proj(L) + proj(Rg)) / 2 : a < 2.2 ? proj(Lg) / (a < 1.15 ? 1 : .85) : 0;
      for (const link of chain) {
        const step = walk(P, curve, t, link.len); t = step.t;
        const C = outOf(step.C);
        // Rotate from the rest pose toward the target.
        link.bone.parent.getWorldQuaternion(parentQ);
        restDir.copy(link.tip).applyQuaternion(link.rest).applyQuaternion(parentQ).normalize();
        const to = C.clone().sub(link.bone.getWorldPosition(V()));
        if (to.lengthSq() > 1e-10) {
          q.setFromUnitVectors(restDir, to.normalize());
          const local = parentQ.clone().invert().multiply(q).multiply(parentQ).multiply(link.rest);
          link.bone.quaternion.slerp(local, w);
          link.bone.updateMatrix(); link.bone.updateMatrixWorld(true);
        }
        P = link.child.getWorldPosition(V());
      }
    }
  }

  resize() {
    const w = Math.max(1, this.stage.clientWidth), h = Math.max(1, this.stage.clientHeight);
    this.renderer.setSize(w, h, false);
    this.W = w; this.H = h;
    if (this.glow) { const v = this.renderer.getDrawingBufferSize(new THREE.Vector2()); this.glow.setSize(v.x, v.y); }
    if (!this.vrm) return;
    if (this.mode === "body") {
      // World units are meters and screen units are pixels.
      this.ppm = clamp(h * .42, 220, 520) / this.height;
      this.worldW = w / this.ppm; this.worldH = h / this.ppm; this.floorY = this.floorPx / this.ppm;
      Object.assign(this.camera, {left: 0, right: this.worldW, top: this.worldH, bottom: 0});
      this.camera.position.set(0, 0, 5); this.camera.lookAt(0, 0, 0);
    } else {
      // Frame the portrait from crown to waist.
      const top = this.headY + .36, bottom = this.headY - .5;
      const span = top - bottom, aspect = w / h;
      this.camera.aspect = aspect;
      const fov = THREE.MathUtils.degToRad(this.camera.fov);
      const dist = (span / 2) / Math.tan(fov / 2) * Math.max(1, .72 / aspect);
      this.portraitDistance = dist;
      this.camera.position.set(0, (top + bottom) / 2, dist);
      this.camera.lookAt(0, (top + bottom) / 2, 0);
      this.frameY = (top + bottom) / 2; this.camY = undefined;
    }
    this.camera.updateProjectionMatrix();
  }

  // Intent from plugins/will
  perform(name) {
    const now = performance.now(), body = this.mode === "body";
    const standing = !this.seated && this.act !== "drag" && this.act !== "fall";
    if (["nod"].includes(name) && this.startHeartGesture(name)) return;
    const once = {nod: "yes", no: "no"}[name];
    if (once) { if (standing) this.oneShot(once, .3); return; }
    if (name === "wave" && standing && this.motion && this.motion.has("f_wave")) { this.oneShot("f_wave", .3); return; }
    if (name === "wave") this.wavedAt = now;
    else if (name === "dance") this.egg("dance", 9000);
    else if (name === "neco") this.egg("neco", 15000);
    else if (name === "chibi") this.egg("chibi", 12000);
    else if (body && name === "sit") { this.act = "sit"; this.actUntil = now + 25000 + Math.random() * 20000; }
    else if (body && name === "stand") { if (this.act === "sit") this.act = "idle"; this.actUntil = now + 8000; }
    else if (body && name === "walk" && standing) {
      this.act = "walk"; this.goalX = .5 + Math.random() * Math.max(.1, this.worldW - 1);
    }
  }

  startHeartGesture(name) {
    if (!["nod", "wave", "sway"].includes(name)) return false;
    const clip = this.motion?.clips["heart_" + name];
    if (!clip || this.gm || ["drag", "fall", "walk"].includes(this.act) || this.state === "sleeping") return false;
    this.heartGesture = {clip, name, elapsed: 0, weight: 0, state: this.state};
    this.fidgetAt = performance.now() + (clip.dur + 22 + Math.random() * 18) * 1000;
    return true;
  }

  // Limit the gesture to the upper body to preserve foot contact.
  heartPosture(dt, now) {
    if (!this.heartGesture && now > this.fidgetAt && this.mode === "body" && this.state === "idle") {
      this.fidgetAt = now + 12000;
      const choices = ["sway"];
      if (!this.once && !this.has("dance") && !this.watching && this.waveK < .05) {
        this.startHeartGesture(choices[Math.floor(Math.random() * choices.length)]);
      }
    }
    const g = this.heartGesture;
    if (!g) return;
    g.elapsed += dt;
    if (this.once || this.gm || this.state !== g.state || ["drag", "fall", "walk"].includes(this.act)
        || this.has("dance") || this.waveK > .1) g.ending = true;
    const blend = 1.2;
    g.weight = g.ending ? Math.max(0, g.weight - dt / blend)
      : clamp(Math.min(g.elapsed, g.clip.dur - g.elapsed) / blend, 0, 1);
    if (g.weight <= 0) { this.heartGesture = null; return; }
    const [i, j, u] = frameAt(g.clip, g.elapsed, false);
    const postureFactor = {
      "peek": {"spine": .55, "chest": .5, "upperChest": .45, "neck": .3, "head": .75},
      "sit": {"spine": .3, "chest": .25, "upperChest": .25, "neck": .3, "head": .75},
      "bow": {"spine": .3, "chest": .25, "upperChest": .25, "neck": .65, "head": .8},
    }[g.name] || null;
    for (const [name, track] of Object.entries(g.clip.bones)) {
      const bone = this.bone(name);
      if (bone) bone.quaternion.slerp(readQuat(track, i, j, u, _qa), ease(g.weight) * (postureFactor?.[name] ?? 1));
    }
  }

  // Special reactions
  egg(name, ms = 8000) { this.eggs[name] = performance.now() + ms; }
  has(name) { return (this.eggs[name] || 0) > performance.now(); }

  pointer(nx, ny) { this.lookGoal.set(clamp(nx, -1, 1), clamp(ny, -1, 1)); this.lastPointer = performance.now(); }
  pointerScreen(x, y) { this.cursor = {x, y}; this.lastPointer = performance.now(); }

  // Desktop dragging and throwing
  bindPointer(canvas) {
    let down = null;
    window.addEventListener("pointerdown", e => {
      if (e.button !== 0 || !this.inside(e.clientX, e.clientY)) return;
      down = {x: e.clientX, y: e.clientY, t: performance.now()};
    });
    window.addEventListener("pointermove", e => {
      if (down && !this.drag && Math.hypot(e.clientX - down.x, e.clientY - down.y) > 6) {
        const w = this.toWorld(e.clientX, e.clientY);
        this.drag = {dx: this.pos.x - w.x, dy: this.pos.y - w.y, last: w, vx: 0, vy: 0};
        this.act = "drag"; this.once = null; this.seated = false;
      }
      if (this.drag) {
        const w = this.toWorld(e.clientX, e.clientY);
        this.drag.vx = (w.x - this.drag.last.x) * 60; this.drag.vy = (w.y - this.drag.last.y) * 60;
        // Detect shaking from fast direction changes.
        const dir = Math.sign(this.drag.vx);
        if (dir && dir !== this.lastDir && Math.abs(this.drag.vx) > 2.5) {
          this.lastDir = dir; const now = performance.now();
          this.shakes = this.shakes.filter(x => now - x < 2000); this.shakes.push(now);
          if (this.shakes.length >= 5) { this.egg("dizzy", 5000); this.shakes = []; }
        }
        this.drag.last = w;
        this.pos.set(w.x + this.drag.dx, w.y + this.drag.dy);
      }
    });
    window.addEventListener("pointerup", e => {
      if (this.drag) {
        this.vel.set(clamp(this.drag.vx, -6, 6), clamp(this.drag.vy, -4, 6));
        this.drag = null; this.act = "fall";
      } else if (down && performance.now() - down.t < 350) {
        this.poke();
        if (this.act === "sit" && this.state !== "sleeping") this.act = "idle";
      }
      down = null;
    });
    window.addEventListener("dblclick", e => {
      if (this.inside(e.clientX, e.clientY) && this.onDouble) this.onDouble();
    });
  }
  poke() {
    const now = performance.now();
    if (!this.drag && !this.seated) this.oneShot("hit", .06, 1.15);
    this.poked = now;
    this.pokes = this.pokes.filter(x => now - x < 4000); this.pokes.push(now);
    const recent = this.pokes.filter(x => now - x < 700).length;
    if (recent >= 3) { this.egg("chibi", 12000); this.pokes = []; }
    else if (this.pokes.length >= 10) { this.egg("sulk", 6000); this.pokes = []; }
  }
  toWorld(x, y) { return new THREE.Vector2(x / this.ppm, (this.H - y) / this.ppm); }
  inside(x, y) {
    const b = this.hitbox(); if (!b) return false;
    return x >= b[0] && x <= b[0] + b[2] && y >= b[1] && y <= b[1] + b[3];
  }
  hitbox() {      // Window bounds [x, y, w, h] in pixels
    if (!this.vrm || this.mode !== "body" || this.hidden) return null;
    // Track bounds using the actual bones.
    const pts = ["head", "leftHand", "rightHand", "leftFoot", "rightFoot", "hips", "leftLowerArm", "rightLowerArm"]
      .map(n => this.bone(n)).filter(Boolean).map(b => b.getWorldPosition(_v).clone());
    if (pts.length >= 4) {
      let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
      for (const p of pts) { x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); }
      const sc = this.sceneScale || 1, pad = .12 * sc;
      const top = y1 + .22 * sc + this.chibiK * .12;           // Allow space above the head bone for the crown.
      const px0 = (x0 - pad) * this.ppm, px1 = (x1 + pad) * this.ppm;
      const py0 = this.H - top * this.ppm, py1 = Math.min(this.H, this.H - Math.max(0, y0 - .08) * this.ppm);
      return [Math.round(px0), Math.round(py0), Math.round(px1 - px0), Math.round(py1 - py0)];
    }
    const half = (this.act === "drag" || this.waveK > .3 ? .42 : .3);
    const sc = this.sceneScale || 1;
    const top = this.pos.y + (this.height + .12) * sc - this.sitK * this.hipsY * .91 * sc + this.chibiK * .12;
    const bottom = this.pos.y - this.sitK * this.hipsY * .5 * sc;
    const x0 = (this.pos.x - half) * this.ppm, x1 = (this.pos.x + half) * this.ppm;
    const y0 = this.H - top * this.ppm, y1 = Math.min(this.H, this.H - Math.max(0, bottom) * this.ppm);
    return [Math.round(x0), Math.round(y0), Math.round(x1 - x0), Math.round(y1 - y0)];
  }
  anchor() {      // Speech bubble anchor
    const b = this.hitbox(); return b ? [b[0] + b[2] / 2, b[1]] : null;
  }

  // Release unused bloom buffers.
  dropGlow(why) {
    if (!this.glow) return;
    console.warn("аватар: свечение выключено —", why);
    const g = this.glow; this.glow = null;
    for (const t of [g.sceneRT, g.bright, ...g.levels.flat()]) t.dispose();
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.5)); this.resize();
  }

  loop() {
    requestAnimationFrame(() => this.loop());
    if (this.lost) return;
    // Skip hidden avatars.
    if (!this.renderer.domElement.clientWidth) return;
    // Limit full-screen rendering to 40 fps.
    const tick = performance.now();
    if (this.mode === "body" && !this.drag && tick - (this.lastFrame || 0) < 24) return;
    this.lastFrame = tick;
    const dt = Math.min(.05, this.clock.getDelta()), t = this.clock.elapsedTime;
    const k = 1 - Math.pow(.001, dt);
    if (this.mode === "body") this.behave(dt, t);
    this.iris = Iris.frame(this.bodyState);
    Iris.accent(this.pulses.values(), this.iris);
    this.expressions(dt, t, k);
    this.lookAt(k, t);
    this.posture(dt, t, k);
    this.decor(t, k);
    this.vrm.update(dt);
    this.holdSkirt();
    this.layLap();
    if (this.mode !== "body" && this.frameY !== undefined) {
      const hy = this.gm ? this.bone("head").getWorldPosition(_v).y - .07 : this.frameY;
      this.camY = approach(this.camY ?? hy, hy, Math.min(1, dt * 3));
      // Follow head and chest horizontally.
      const hx = (this.bone("head").getWorldPosition(_v).x + (this.bone("upperChest") || this.bone("chest")).getWorldPosition(_h).x) / 2;
      this.camX = approach(this.camX ?? hx, hx, Math.min(1, dt * 1.5));
      const distance = this.portraitDistance * Iris.portraitSpan(this.iris.gesture, this.camera.aspect);
      this.camera.position.z = approach(this.camera.position.z, distance, 1 - Math.exp(-dt * 14));
      this.camera.position.x = this.camX; this.camera.position.y = this.camY;
      this.camera.lookAt(this.camX, this.camY, 0);
    }
    if (this.glow) {
      const st = this.state, t2 = this.clock.elapsedTime;
      this.glow.strength = st === "sleeping" ? .45 : st === "thinking" || st === "working" ? 1.5 + .4 * Math.sin(t2 * 4)
        : st === "speaking" ? 1 + this.level * .7 : st === "listening" ? 1 + this.mic * .8 : 1;
      try {
        this.glow.render(this.scene, this.camera, () => this.glowOnly());
        // Handle GPU allocation failure.
        this.frames = (this.frames || 0) + 1;
        if (this.frames < 4 || this.frames % 120 === 0) {
          const gl = this.renderer.getContext(), err = gl.getError();
          if (err === gl.OUT_OF_MEMORY || err === gl.INVALID_FRAMEBUFFER_OPERATION) this.dropGlow("видеокарта: " + err);
        }
        if (this.glow) return;
      } catch (e) { this.dropGlow(String(e)); }
    }
    this.renderer.render(this.scene, this.camera);
  }

  // Temporarily replace materials for the bloom pass.
  prepGlow() {
    const off = new THREE.MeshBasicMaterial({visible: false}), dark = new Map();
    const occluder = m => {
      if (!dark.has(m)) dark.set(m, new THREE.MeshBasicMaterial({color: 0x000000, map: m.map || null,
        alphaTest: m.alphaTest || 0, transparent: !!m.transparent, side: m.side}));
      return dark.get(m);
    };
    const glowOf = m => {
      if (!m || m.isOutline || this.noGlow.has(m)) return off;
      if ("shadingToonyFactor" in m) {
        if (!m.emissive) return occluder(m);
        const g = new THREE.MeshBasicMaterial({map: m.emissiveMap || null, side: m.side,
          transparent: !!m.transparent, alphaTest: m.alphaTest || 0});
        // Tint the irises and costume accents.
        this.syncs.push(() => g.color.copy(m.emissive).multiplyScalar(m.emissiveIntensity ?? 1));
        return g;
      }
      if (this.glowing.has(m)) {        // Use half-strength bloom for the halo.
        const g = m.clone(); g.color = m.color.clone().multiplyScalar(.35);
        const sync = () => { g.opacity = m.opacity; };
        this.syncs.push(sync); return g;
      }
      if (m.blending === THREE.AdditiveBlending) return m;
      return occluder(m);
    };
    this.swaps = []; this.syncs = [];
    this.scene.traverse(o => {
      if (!o.isMesh) return;
      const glow = Array.isArray(o.material) ? o.material.map(glowOf) : glowOf(o.material);
      this.swaps.push([o, o.material, glow]);
    });
  }
  glowOnly() {
    for (const sync of this.syncs) sync();
    for (const [mesh, , glow] of this.swaps) mesh.material = glow;
    try { this.renderer.render(this.scene, this.camera); }
    finally { for (const [mesh, orig] of this.swaps) mesh.material = orig; }
  }

  // Window edges act as platforms on the desktop.
  world(d) {
    if (this.mode !== "body" || !this.ppm) return;
    const now = performance.now(), wins = d.windows || [];
    // Hide over full-screen applications.
    this.hidden = wins.some(w => w.full && w.active);
    const c = d.cursor;
    if (c && (!this.cursor || Math.hypot(c.x - this.cursor.x, c.y - this.cursor.y) > 1)) {
      this.pointerScreen(c.x, c.y); this.trackPat(c.x, c.y, now);
    }
    const active = wins.find(w => w.active);
    if (active) this.videoAt = {x: (active.x + active.w / 2) / this.ppm, y: (this.H - active.y - active.h / 2) / this.ppm};
    if (active && active.id !== this.activeId) {
      // Glance at the newly focused window.
      this.activeId = active.id;
      const gx = (active.x + active.w / 2) / this.ppm;
      const gy = (this.H - active.y - active.h / 3) / this.ppm;
      this.glance = {x: gx, y: gy, until: now + 4500};
      if (this.state === "idle" && this.act !== "drag" && this.act !== "fall" && !this.seated
          && Math.abs(gx - this.pos.x) > .7) {
        this.act = "walk"; this.errand = "window";
        this.goalX = clamp(gx, .4, (this.worldW || 2) - .4);
        this.actUntil = now + 16000;
      }
    }
    // Use unobstructed top edges.
    const plats = [{id: "floor", x0: 0, x1: this.worldW, y: this.floorY || 0}];
    wins.forEach((w, i) => {
      if (w.full || w.w < 160 || w.y < 40 || w.y > this.H - 60) return;
      let spans = [[w.x, w.x + w.w]];
      for (const u of wins.slice(i + 1)) {          // Stacking order
        if (u.y > w.y || u.y + u.h < w.y) continue;
        spans = spans.flatMap(([a, b]) => u.x >= b || u.x + u.w <= a ? [[a, b]]
          : [[a, Math.max(a, u.x)], [Math.min(b, u.x + u.w), b]].filter(([p, q]) => q - p > 1));
      }
      spans.forEach(([a, b], k) => {
        if ((b - a) / this.ppm < .7) return;
        plats.push({id: w.id + ":" + k, win: w.id, x0: a / this.ppm, x1: b / this.ppm, y: (this.H - w.y) / this.ppm});
      });
    });
    // Follow a moving support window.
    const was = (this.plats || []).find(p => p.id === this.on);
    const now_on = plats.find(p => p.id === this.on);
    if (was && now_on && this.act !== "drag" && this.act !== "fall") {
      this.pos.x += (now_on.x0 - was.x0); this.pos.y = now_on.y;
    }
    this.plats = plats;
  }
  platUnder(x, top) {      // Highest platform below the given point
    let best = null;
    for (const p of this.plats || []) {
      if (x < p.x0 || x > p.x1 || p.y > top + .01) continue;
      if (!best || p.y > best.y) best = p;
    }
    return best || {id: "floor", x0: 0, x1: this.worldW, y: this.floorY || 0};
  }
  // Detect petting above the head.
  trackPat(x, y, now) {
    const b = this.hitbox(); if (!b) return;
    const over = x > b[0] && x < b[0] + b[2] && y > b[1] && y < b[1] + b[3] * .3;
    if (!over) { this.patX = null; return; }
    if (this.patX !== null && this.patX !== undefined) {
      const dir = Math.sign(x - this.patX);
      if (dir && dir !== this.patDir) { this.patDir = dir; (this.pats = (this.pats || []).filter(t => now - t < 1500)).push(now); }
      if (this.pats && this.pats.length >= 4) { this.egg("pat", 4000); this.pats = []; }
    }
    this.patX = x;
  }
  hop(target) {           // Compute a ballistic jump to the platform.
    const tx = clamp(this.pos.x + (Math.random() - .5) * .4, target.x0 + .35, target.x1 - .35);
    const dx = (target.x0 + target.x1) / 2 - this.pos.x, dy = target.y - this.pos.y;
    const x = Math.abs(dx) < 1.5 ? tx : clamp(this.pos.x + dx, target.x0 + .35, target.x1 - .35);
    const T = .55 + Math.max(0, dy) * .12 + Math.abs(x - this.pos.x) * .05;
    this.vel.set((x - this.pos.x) / T, (dy + .5 * 9.8 * T * T) / T);
    this.face = Math.sign(x - this.pos.x) * 1.2;
    this.act = "fall"; this.on = null; this.once = null; this.seated = false;
  }

  behave(dt, t) {
    const now = performance.now(), st = this.state;
    if (this.act === "drag") { this.face = approach(this.face, 0, .1); this.on = null; return; }
    if (this.act === "fall") {
      const prevY = this.pos.y;
      this.vel.y -= 9.8 * dt; this.pos.x += this.vel.x * dt; this.pos.y += this.vel.y * dt;
      if (this.pos.x < .3 || this.pos.x > this.worldW - .3) { this.vel.x *= -.4; this.pos.x = clamp(this.pos.x, .3, this.worldW - .3); }
      if (this.vel.y <= 0) {         // One-way platforms catch descending motion only.
        const p = this.platUnder(this.pos.x, prevY);
        if (this.pos.y <= p.y) {
          this.pos.y = p.y; this.vel.set(0, 0); this.act = "idle"; this.on = p.id;
          this.actUntil = now + 1500; this.landed = now; this.oneShot("land", .08);
        }
      }
      return;
    }
    // Handle loss of support when a window closes.
    const under = this.platUnder(this.pos.x, this.pos.y);
    if (under.id !== this.on && this.on !== null && (this.plats || []).length) {
      if (under.y < this.pos.y - .02) { this.act = "fall"; this.vel.set(0, 0); this.on = null; this.seated = false; return; }
    }
    this.on = under.id; this.pos.y = under.y;
    const plat = under;
    const hour = new Date().getHours();
    if (this._slept && st !== "sleeping") this._woke = true;
    this._slept = st === "sleeping";
    if (st === "idle" && hour >= 2 && hour < 5 && !this.has("yawn") && Math.random() < dt / 40) {
      this.egg("yawn", 2600); this.startHeartGesture("yawn");
    }
    if (st === "sleeping") { this.act = "sit"; }
    else if (st !== "idle") {
      // Fade out the current step when busy.
      if (this.act === "walk") { this.goalX = this.pos.x; this.errand = ""; }
      else if (this.act === "sit" && st !== "speaking") this.act = "idle";
    } else if (this.sound && this.sound.video && !this.sound.music && this.act !== "sit") {
      this.act = "sit"; this.actUntil = now + 15000; this.watching = true;   // Watching a video
    } else if (this.watching && !(this.sound && this.sound.video) && now > this.actUntil) {
      this.watching = false; this.act = "idle"; this.actUntil = now + 3000;
    } else if (now > this.actUntil && this.act !== "walk") {  // Idle behavior
      const r = Math.random();
      if (this.sound && this.sound.music && this.sound.level > .08 && r < .2) {
        this.egg("dance", 8000 + Math.random() * 6000); this.actUntil = now + 14000; return;
      }
      const others = (this.plats || []).filter(p => p.id !== plat.id && Math.abs((p.x0 + p.x1) / 2 - this.pos.x) < 7
        && p.y - this.pos.y < 3.2);
      if (r < .28) {
        let goal = plat.x0 + .4 + Math.random() * Math.max(.1, plat.x1 - plat.x0 - .8);
        // Walk toward a distant low cursor.
        if (this.cursor && now - this.lastPointer < 1200) {
          const w = this.toWorld(this.cursor.x, this.cursor.y);
          if (Math.abs(w.y - this.pos.y) < 1.5 && Math.abs(w.x - this.pos.x) > .8)
            goal = clamp(w.x, plat.x0 + .35, plat.x1 - .35);
        }
        this.act = "walk"; this.goalX = goal; this.errand = "";
        if (hour === 3 && Math.random() < .2) this.egg("zombie", 20000);
      }
      else if (r < .34 && others.length) { this.hop(others[Math.floor(Math.random() * others.length)]); return; }
      else if (r < .48) { this.act = "sit"; this.actUntil = now + 18000 + Math.random() * 22000; }
      else { this.act = "idle"; this.actUntil = now + 8000 + Math.random() * 10000; }
    }
    if (this.act === "walk" && this.goalX !== null) {
      const goal = clamp(this.goalX, plat.x0 + .3, plat.x1 - .3);
      const dir = Math.sign(goal - this.pos.x) || 0;
      const turn = Math.min(1, dt * 4.5);
      this.face = approach(this.face, dir * 1.2, turn);
      // Turn in place before walking.
      const aimed = Math.abs((this.face || 0) - dir * 1.2) < .45;
      this.aimed = aimed;
      this.gait = approach(this.gait || 0, aimed ? 1 : 0, Math.min(1, dt * 2.4));
      const walk = this.motion && this.motion.clips[this.clip("walk")];
      const v = walk && walk.v ? walk.v * this.hipsY : .62;
      const stepping = clamp(1 - (this.mix ? this.mix.legs : 1) * 1.6, 0, 1);
      this.pos.x += dir * (this.has("zombie") ? .3 : v) * this.gait * stepping * dt * (this.sceneScale || 1);
      if (Math.abs(goal - this.pos.x) < .07) {
        const err = this.errand;
        this.act = "idle"; this.goalX = null; this.errand = "";
        this.actUntil = now + 5000 + Math.random() * 5000;
        if (err === "window") this.oneShot("interact", .45);
      }
    } else {
      this.gait = approach(this.gait || 0, 0, Math.min(1, dt * 3));
      this.face = approach(this.face, 0, Math.min(1, dt * 3));
    }
    // Respond to the nearby pointer while idle.
    if (this.cursor && st === "idle" && this.act === "idle") {
      const w = this.toWorld(this.cursor.x, this.cursor.y);
      if (Math.abs(w.x - this.pos.x) < .7 && Math.abs(w.y - this.pos.y - 1) < 1 && now - (this.waveSeen || 0) > 30000
          && now - this.lastPointer < 400) {
        this.waveSeen = now; this.perform("wave");
      }
    }
    // Transition clips for sitting and standing
    const sit = this.act === "sit";
    if (sit && !this.seated) {
      this.seated = true;
      // Rest hands on the knees.
      this.sitPose = "sit";
    }
    else if (!sit && this.seated) { this.seated = false; this._woke = false; }
  }

  expressions(dt, t, k) {
    const e = this.vrm.expressionManager; if (!e) return;
    const now = performance.now(), sleeping = this.state === "sleeping";
    const poke = now - this.poked < 1600;
    const goal = {happy: 0, angry: 0, sad: 0, relaxed: 0, surprised: 0, aa: 0, ih: 0, ou: 0, ee: 0, oh: 0, blink: 0};
    let feel = poke ? "surprised" : this.emotion;
    if (this.has("sulk")) feel = "argue";
    if (this.has("dizzy")) feel = "annoyed";
    if (this.has("neco") || this.neco) feel = feel === "neutral" ? "happy" : feel;
    ({happy: () => goal.happy = .6, proud: () => goal.happy = .48,
      love: () => { goal.happy = .42; goal.relaxed = .25; },
      soft: () => goal.relaxed = .55, sleepy: () => { goal.relaxed = .5; goal.blink = .45; },
      curious: () => goal.surprised = .18, confused: () => { goal.surprised = .16; goal.relaxed = .12; },
      argue: () => goal.angry = .45,
      annoyed: () => { goal.angry = .28; goal.sad = .1; }, surprised: () => goal.surprised = .65,
      smirk: () => goal.happy = .22, think: () => goal.relaxed = .15}[feel] || (() => {}))();
    if (sleeping) { goal.relaxed = .35; goal.blink = 1; }
    if (this.has("yawn") && !sleeping) {      // Round the mouth and narrow the eyes for a yawn.
      const y = Math.sin(clamp((this.eggs.yawn - now) / 2600, 0, 1) * Math.PI);
      goal.oh = y * .9; goal.blink = Math.max(goal.blink, y * .6);
    }
    // Blink
    if (!sleeping) {
      if (this.blinkT < 0 && now > this.blinkAt) this.blinkT = 0;
      if (this.blinkT >= 0) {
        this.blinkT += dt;
        goal.blink = Math.max(0, 1 - Math.abs(this.blinkT / .07 - 1));
        if (this.blinkT > .14) { this.blinkT = -1; this.blinkAt = now + 1800 + Math.random() * 4000; }
      }
      goal.blink *= 1 - goal.happy * .8;   // Joy already narrows the eyes.
    }
    // Use volume and spectrum for lip sync.
    if (this.state === "speaking") {
      const lv = this.level, r = this.round;
      goal.aa = lv * (.85 - r * .45); goal.ih = lv * r * .45; goal.ee = lv * r * .25;
      goal.ou = lv * (1 - r) * .3; goal.oh = lv * (1 - r) * .35;
    }
    const a = this.voiceAudio;
    const key = a && !a.paused ? Iris.sample(a.irisWords, a.currentTime, a.duration) : "";
    Iris.expression(goal, e, this.iris.expression, key, this.state === "speaking", this.level);
    for (const [name, v] of Object.entries(goal)) {
      const fast = name.startsWith("v_") || ["aa", "ih", "ou", "ee", "oh", "blink"].includes(name);
      this.weights[name] = approach(this.weights[name] || 0, v, fast ? Math.min(1, k * 18) : k * 4);
      e.setValue(name, this.weights[name]);
    }
  }

  lookAt(k, t) {
    const now = performance.now(), st = this.state;
    const {gaze:g, scene} = this.iris;
    const studio = !g.name && ["paint","compose","edit","write"].includes(scene.name);
    if ((g.weight && g.name !== "cursor") || studio) {
      const [x,y] = studio ? [.26,.4] : g.name === "point" ? [g.x,g.y] : g.name === "studio" ? [.46,.38] : [0,0];
      const u = studio ? scene.weight : g.weight;
      this.look.x = approach(this.look.x, x*u + this.lookGoal.x*(1-u), Math.min(1,k*3));
      this.look.y = approach(this.look.y, y*u + this.lookGoal.y*(1-u), Math.min(1,k*3));
      this.target.position.set((this.mode==="body"?this.pos.x:0)+this.look.x*.9,
        (this.mode==="body"?this.pos.y:0)+this.headY-this.look.y*.55, 1.6);
      return;
    }
    // Track the video or active window.
    const look = this.mode === "body" && (this.watching && this.videoAt || this.glance && now < this.glance.until && this.glance);
    if (look) { this.target.position.lerp(new THREE.Vector3(look.x, look.y, 1.6), Math.min(1, k * 3)); return; }
    if (this.gm && this.desk && this.mode !== "body") {
      // Look at the book while reading.
      const at = this.gm === "read" ? this.book.getWorldPosition(new THREE.Vector3())
        : this.camera.position.clone().add(new THREE.Vector3(0, -.05, 0));
      this.target.position.lerp(at, Math.min(1, k * 3));
      return;
    }
    if (this.mode === "body" && this.cursor && now - this.lastPointer < 4000) {
      const w = this.toWorld(this.cursor.x, this.cursor.y);
      this.target.position.lerp(new THREE.Vector3(w.x, w.y, 1.6), Math.min(1, k * 2));
      return;
    }
    if (now - this.lastPointer > 3500 && now > this.wanderAt) {
      this.lookGoal.set((Math.random() - .5) * .7, (Math.random() - .5) * .35);
      if (st === "thinking") this.lookGoal.set(.6, -.7);
      if (st === "sleeping") this.lookGoal.set(0, .8);
      this.wanderAt = now + 4500 + Math.random() * 5000;
    }
    this.look.x = approach(this.look.x, this.lookGoal.x, k * 4);
    this.look.y = approach(this.look.y, this.lookGoal.y, k * 4);
    const ox = this.mode === "body" ? this.pos.x : 0, oy = this.mode === "body" ? this.pos.y : 0;
    this.target.position.set(ox + this.look.x * .9, oy + this.headY - this.look.y * .55, 1.6);
  }

  // Choose between a pose and motion capture.
  pickMove(now) {
    const m = this.motion, st = this.state, body = this.mode === "body";
    let pose = this.standHands || "stand", clip = this.clip("idle"), legs = 1, upper = 1, upperClip = "", rate = 1, fade = .5;
    if (this.once && m && m.current === this.once && !m.done) {
      this.poseWant = "stand"; this.mixGoal = {legs: 0, upper: 0}; this.upperWant = ""; return;
    }
    this.once = null;
    if (this.gm && !body) pose = "sit";                          // At the GM table
    else if (this.has("dance") && m) {
      clip = "dance"; legs = upper = 0;
      rate = this.sound && this.sound.music && this.sound.bpm ? this.sound.bpm / 120 : 1;
    }
    else if (body && (this.act === "drag" || this.act === "fall")) pose = "stand";
    else if (this.seated) pose = st === "sleeping" ? "sleepSit" : this.sitPose || "sit";
    else if (body && this.act === "walk" && this.aimed && m) {
      clip = this.has("zombie") ? "zombie" : this.clip("walk"); legs = upper = 0; fade = .45;
      rate = .7 + .4 * (this.gait || 1);
    }
    else if (st === "sleeping") pose = body ? "sleepSit" : "sleepStand";
    else if (st === "speaking") {
      // Match speech to the captured performance.
      const talk = this.talkClip();
      if (talk) {
        if (this.emotion === "happy" && m.has("z_laugh") && this.laughFor !== this.replyMark && Math.random() < .35) {
          this.laughFor = this.replyMark; if (this.oneShot("z_laugh", .3)) return;
        }
        clip = talk; upper = .3;
      }
    }
    else if (st === "working") pose = "work";
    else if (st === "listening") pose = "listen";
    else if (st === "thinking") pose = "think";
    else if (["curious", "confused", "think", "soft"].includes(this.emotion)) pose = "listen";
    else if (["argue", "annoyed"].includes(this.emotion) || this.has("sulk")) { upperClip = "fold_arms"; upper = 0; }
    this.poseWant = pose; this.mixGoal = {legs, upper}; this.upperWant = upperClip;
    if (m) m.play(clip, {fade, rate});
  }
  // Rest palms on thighs when seated.
  handsOnLap() {
    const sitting = /^(sit|sleepSit)$/.test(this.poseWant || "") && !this.once;
    this.lapK = approach(this.lapK || 0, sitting ? (this.mix ? this.mix.upper : 1) : 0, .1);
    const w = this.lapK; if (w < .01 || !this.palmSign) return;
    const B = n => this.bone(n), V = () => new THREE.Vector3();
    this.vrm.scene.updateMatrixWorld(true);
    const L = B("leftUpperLeg").getWorldPosition(V()), R = B("rightUpperLeg").getWorldPosition(V());
    const sc = this.sceneScale || 1;
    for (const side of ["left", "right"]) {
      const ua = B(side + "UpperArm"), la = B(side + "LowerArm"), ha = B(side + "Hand");
      const ul = B(side + "UpperLeg"), kl = B(side + "LowerLeg");
      if (!ua || !la || !ha || !ul || !kl) continue;
      const out = (side === "left" ? L.clone().sub(R) : R.clone().sub(L)).setY(0).normalize();
      const U = ul.getWorldPosition(V()), K = kl.getWorldPosition(V());
      const along = K.clone().sub(U), fwd = along.clone().setY(0).normalize();
      // Position the wrist on the thigh surface.
      const T = U.addScaledVector(along, .48).add(V().set(0, (this.thick(side + "UpperLegFront", .06) + .03) * sc, 0))
        .addScaledVector(out, .018 * sc);
      const pole = out.clone().addScaledVector(fwd, -.7).add(V().set(0, -.3, 0)).normalize();
      const keep = [ua.quaternion.clone(), la.quaternion.clone(), ha.quaternion.clone()];
      this.twoBone(ua, la, ha, T, pole);
      // Point the fingers toward the outer knee.
      this.palmDown(side, ha, fwd.clone().multiplyScalar(.95).addScaledVector(out, .3).normalize());
      if (w < .999) {
        ua.quaternion.copy(keep[0].slerp(ua.quaternion, w));
        la.quaternion.copy(keep[1].slerp(la.quaternion, w));
        ha.quaternion.copy(keep[2].slerp(ha.quaternion, w));
        ua.updateMatrixWorld(true);
      }
    }
  }
  twoBone(ua, la, ha, T, pole) {
    const V = () => new THREE.Vector3();
    const S = ua.getWorldPosition(V()), E0 = la.getWorldPosition(V()), H0 = ha.getWorldPosition(V());
    const a = S.distanceTo(E0), b = E0.distanceTo(H0);
    const d = T.clone().sub(S), dist = clamp(d.length(), Math.abs(a - b) + 1e-3, a + b - 1e-3);
    const dir = d.normalize();
    const cosA = clamp((a * a + dist * dist - b * b) / (2 * a * dist), -1, 1), sinA = Math.sqrt(1 - cosA * cosA);
    const pp = pole.clone().addScaledVector(dir, -pole.dot(dir));
    if (pp.lengthSq() < 1e-8) pp.set(0, -1, 0);
    pp.normalize();
    const E = S.clone().addScaledVector(dir, a * cosA).addScaledVector(pp, a * sinA);
    this.turnBone(ua, E0.sub(S), E.clone().sub(S));
    const E1 = la.getWorldPosition(V()), H1 = ha.getWorldPosition(V());
    this.turnBone(la, H1.sub(E1), S.addScaledVector(dir, dist).sub(E1));
  }
  turnBone(bone, from, to) {
    if (from.lengthSq() < 1e-10 || to.lengthSq() < 1e-10) return;
    const dq = new THREE.Quaternion().setFromUnitVectors(from.normalize(), to.normalize());
    this.turnWorld(bone, dq);
  }
  turnWorld(bone, dq) {
    const pq = bone.parent.getWorldQuaternion(new THREE.Quaternion());
    bone.quaternion.premultiply(pq.clone().invert().multiply(dq).multiply(pq));
    bone.updateMatrixWorld(true);
  }
  palmNormal(side) {
    const B = n => this.bone(n), V = () => new THREE.Vector3();
    const h = B(side + "Hand"), m = B(side + "MiddleProximal"), i = B(side + "IndexProximal"), l = B(side + "LittleProximal");
    if (!h || !m || !i || !l) return null;
    const f = m.getWorldPosition(V()).sub(h.getWorldPosition(V())).normalize();
    const sv = i.getWorldPosition(V()).sub(l.getWorldPosition(V()));
    return [f, V().crossVectors(f, sv).normalize()];
  }
  palmDown(side, ha, fwd, normalGoal = null) {
    const V = () => new THREE.Vector3();
    let pn = this.palmNormal(side); if (!pn) return;
    this.turnBone(ha, pn[0], fwd.clone().add(V().set(0, -.1, 0)).normalize());
    pn = this.palmNormal(side); if (!pn) return;
    const [f, n0] = pn, n = n0.multiplyScalar(this.palmSign[side]);
    const down = normalGoal || V().set(0, -1, 0); down.addScaledVector(f, -down.dot(f));
    n.addScaledVector(f, -n.dot(f));
    if (down.lengthSq() < 1e-8 || n.lengthSq() < 1e-8) return;
    down.normalize(); n.normalize();
    const ang = Math.atan2(f.dot(V().crossVectors(n, down)), n.dot(down));
    this.turnWorld(ha, new THREE.Quaternion().setFromAxisAngle(f, ang));
  }

  // Keep arms clear of the torso and each other.
  keepHandsOut() {
    const B = n => this.bone(n);
    const hips = B("hips"), spine = B("spine"), top = B("upperChest") || B("chest");
    if (!hips || !spine || !top) return;
    this.vrm.scene.updateMatrixWorld(true);
    const sc = this.sceneScale || 1;
    const P = n => B(n).getWorldPosition(new THREE.Vector3());
    const torso = Math.max(this.thick("spine", .105, .06, .2), this.thick("chest", .105, .06, .2));
    const caps = [[P("hips"), P("spine"), this.thick("hips", .135, .08, .22) * sc],
      [P("spine"), P(top === B("upperChest") ? "upperChest" : "chest"), torso * sc]];
    if (this.seated || /^(sit|sitBack|sleepSit)$/.test(this.poseWant || ""))
      for (const s of ["left", "right"]) if (B(s + "UpperLeg") && B(s + "LowerLeg"))
        caps.push([P(s + "UpperLeg"), P(s + "LowerLeg"), (this.thick(s + "UpperLeg", .066) - .012) * sc]);
    const palm = s => { const h = B(s + "Hand"), m = B(s + "MiddleProximal"); if (!h) return null;
      const a = h.getWorldPosition(new THREE.Vector3()); return m ? a.lerp(m.getWorldPosition(new THREE.Vector3()), .6) : a; };
    const hand = {left: palm("left"), right: palm("right")}, r = .024 * sc;
    for (const s of ["left", "right"]) {
      const H = hand[s], arm = B(s + "UpperArm"); if (!H || !arm) continue;
      const push = new THREE.Vector3(), seg = new THREE.Vector3(), c = new THREE.Vector3();
      for (const [a, b, rad] of caps) {
        seg.subVectors(b, a); const t = clamp(c.subVectors(H, a).dot(seg) / Math.max(1e-6, seg.lengthSq()), 0, 1);
        c.copy(a).addScaledVector(seg, t); const d = H.distanceTo(c), need = rad + r - d;
        if (need > 0 && d > 1e-5) push.addScaledVector(c.subVectors(H, c).normalize(), need);
      }
      const o = hand[s === "left" ? "right" : "left"];
      if (o) { const d = H.distanceTo(o), need = 2 * r * .9 - d; if (need > 0 && d > 1e-5) push.addScaledVector(c.subVectors(H, o).normalize(), need / 2); }
      if (push.lengthSq() < 1e-6) continue;
      const S = arm.getWorldPosition(new THREE.Vector3()), v = H.clone().sub(S), w = v.clone().add(push);
      const dq = new THREE.Quaternion().setFromUnitVectors(v.normalize(), w.normalize());
      const pq = arm.parent.getWorldQuaternion(new THREE.Quaternion());
      arm.quaternion.premultiply(pq.clone().invert().multiply(dq).multiply(pq));
      arm.updateMatrixWorld(true);
      hand[s] = palm(s);
    }
  }

  // Blend toward the target pose.
  poseNow(dt, now) {
    const name = this.poseWant || "stand";
    if (/^(stand|standSides|listen|sleepStand)$/.test(name) && now > (this.weightAt || 0)) {
      if (this.weightAt) {
        this.weightSide = -(this.weightSide || 1);
        // Vary the resting arm pose.
        this.standHands = Math.random() < .3 ? "standSides" : "stand";
      }
      this.weightAt = now + 15000 + Math.random() * 15000;
    }
    const side = (this.weightSide || 1) > 0;
    const target = (side ? POSES : POSE_FLIP)[name] || POSES.stand;
    const cur = this.poseCur || (this.poseCur = {b: {}, hips: target.hips.slice(), name, side});
    const seat = n => /^(sit|sitBack|sleepSit)$/.test(n);
    const rateK = cur.name !== name ? (seat(name) !== seat(cur.name) ? 2.2 : 3.2) : cur.side !== side ? 1.4 : 3.2;
    if (cur.name !== name || cur.side !== side) { cur.rate = rateK; cur.name = name; cur.side = side; }
    const kk = Math.min(1, dt * (cur.rate || 3.2));
    for (const key of new Set([...Object.keys(target.b), ...Object.keys(cur.b)])) {
      const c = cur.b[key] || (cur.b[key] = [0, 0, 0]), g = target.b[key] || ZERO3;
      for (let i = 0; i < 3; i++) c[i] = approach(c[i], g[i], kk);
    }
    for (let i = 0; i < 3; i++) cur.hips[i] = approach(cur.hips[i], target.hips[i], kk);
    return cur;
  }
  oneShot(name, fade = .3, rate = 1) {
    if (!this.motion || !this.motion.play(name, {loop: false, fade, rate})) return false;
    this.once = name; return true;
  }

  // Layer procedural motion over captured poses.
  posture(dt, t, k) {
    const st = this.state, now = performance.now();
    const dragged = this.act === "drag";
    // Use procedural arm movement as a fallback.
    const waving = this.wavedAt !== undefined && now - this.wavedAt < 2600;
    this.waveK = approach(this.waveK, waving && !dragged && !this.seated && !this.once ? 1 : 0, k * 5);
    this.pickMove(now);
    const moving = this.motion && this.motion.update(dt);
    const P = moving ? this.motion.pose : {};
    const mg = this.mixGoal || {legs: 1, upper: 1};
    const mix = this.mix || (this.mix = {legs: mg.legs, upper: mg.upper});
    const mk = Math.min(1, dt * (mg.legs < mix.legs && this.act === "walk" ? 7 : 4));
    mix.legs = approach(mix.legs, mg.legs, mk); mix.upper = approach(mix.upper, mg.upper, mk);
    const pose = this.poseNow(dt, now);
    if (this.upper) {
      if (this.upperWant) this.upper.play(this.upperWant, {fade: .45});
      this.upperK = approach(this.upperK, this.upperWant ? 1 : 0, Math.min(1, k * 2.5));
      if (this.upperK > .01 && this.upper.update(dt)) {
        const w = ease(Math.min(1, this.upperK));
        for (const [name, q] of Object.entries(this.upper.pose)) {
          if (!UPPER.test(name) || !P[name]) continue;
          P[name].slerp(q, w);
        }
      }
    }
    // Apply local XYZ angles over the clip.
    const goal = {};
    const add = (name, x = 0, y = 0, z = 0) => { const g = goal[name] || (goal[name] = [0, 0, 0]); g[0] += x; g[1] += y; g[2] += z; };
    const breath = Math.sin(t * (st === "sleeping" ? .9 : 1.6));
    const {pose:stance,beat} = this.iris;
    const [pitch,roll] = {lean:[.13,0],listen:[.055,.09],relax:[.04,-.08],proud:[-.08,0]}[stance.name] || [0,0];
    const hit = beat === null ? 0 : Math.exp(-6 * (beat % 1));
    add("chest", pitch*stance.weight + hit*.037, 0, roll*stance.weight);
    add("head", hit*.05,0,-roll*stance.weight*.3);
    add("chest", breath * .012); add("upperChest", breath * .008);
    const lx = this.mode === "body" ? 0 : this.look.x;
    const nod = st === "speaking" ? this.level * .07 * Math.sin(t * 7) : 0;
    const tilt = {think: .12, smirk: -.08, soft: -.07}[this.emotion] || (st === "listening" ? .1 : 0);
    add("neck", this.look.y * .08 + nod, lx * .18, 0);
    add("head", st === "sleeping" ? .42 : 0, lx * .1, st === "sleeping" ? .12 : tilt);
    if (this.gm === "read") add("head", .3, 0, .05);          // Look down at the book.
    else if (this.gm === "wait") add("head", -.04, 0, -.09);  // Look up with a slight head tilt.
    if (this.seated && st !== "sleeping" && st !== "speaking") {
      add("leftLowerLeg", .13 * Math.sin(t * 1.7), 0, 0); add("rightLowerLeg", .13 * Math.sin(t * 1.7 + 2.4), 0, 0);
    }
    if (this.has("dizzy")) { add("neck", Math.cos(t * 6) * .06, 0, Math.sin(t * 6) * .12); }
    // Nod to room audio from room.py.
    const snd = this.sound, free = st === "idle";
    const groove = snd && snd.music && snd.bpm && free && !this.once && this.act !== "drag" && this.act !== "fall";
    this.grooveK = approach(this.grooveK || 0, groove ? Math.min(1, .5 + (snd.level || 0)) : 0, Math.min(1, k * 2));
    this.bounce = 0;
    if (this.grooveK > .01 && snd.bpm) {
      const beats = (Date.now() / 1000 - (snd.beat_at || 0)) * snd.bpm / 60;
      const ph = beats - Math.floor(beats), g = this.grooveK;
      this.bounce = (1 - Math.cos(ph * Math.PI * 2)) / 2 * g;
      add("head", -.05 * this.bounce, 0, 0); add("neck", -.03 * this.bounce, 0, 0);
      add("hips", 0, .05 * Math.sin(beats * Math.PI) * g, .035 * Math.sin(beats * Math.PI) * g);
      add("chest", 0, -.03 * Math.sin(beats * Math.PI) * g, -.02 * Math.sin(beats * Math.PI) * g);
    }
    if (snd && snd.speech && !snd.music && st === "idle") add("head", 0, 0, .1);   // Listen or let the legs hang while held.
    if (this.mode === "body" && (this.act === "drag" || this.act === "fall")) {
      const sw = clamp((this.drag ? this.drag.vx : this.vel.x) * .06, -.35, .35);
      const tuck = this.act === "fall" ? .35 : .12;
      add("leftUpperLeg", -tuck + sw, 0, 0); add("rightUpperLeg", -tuck * .6 + sw * .8, 0, 0);
      add("leftLowerLeg", tuck * 1.6, 0, 0); add("rightLowerLeg", tuck * 1.2, 0, 0);
      add("leftFoot", .3, 0, 0); add("rightFoot", .3, 0, 0);
    }
    this.off = this.off || {};
    for (const name of new Set([...Object.keys(goal), ...Object.keys(this.off)])) {
      const cur = this.off[name] || (this.off[name] = [0, 0, 0]), g = goal[name] || [0, 0, 0];
      for (let i = 0; i < 3; i++) cur[i] = approach(cur[i], g[i], Math.min(1, k * 6));
    }
    const euler = new THREE.Euler(), q = new THREE.Quaternion();
    const toQ = ([x, y, z]) => q.setFromEuler(this.mirror ? euler.set(-x, y, -z, "XYZ") : euler.set(x, y, z, "XYZ"));
    for (const name of BONES) {
      const b = this.bone(name); if (!b) continue;
      if (P[name]) b.quaternion.copy(P[name]); else if (this.base[name]) b.quaternion.copy(this.base[name]);
      const w = LEG_BONES.test(name) ? mix.legs : mix.upper;
      if (w > .001) b.quaternion.slerp(toQ(pose.b[name] || ZERO3), w);
      if (this.off[name]) b.quaternion.multiply(toQ(this.off[name]));
    }
    for (const [name, pq] of Object.entries(P)) {
      if (BONES.includes(name)) continue;
      const b = this.bone(name); if (!b) continue;
      if (TOES.test(name) && this.base[name]) b.quaternion.copy(this.base[name]).slerp(pq, .25);
      else b.quaternion.copy(pq);
    }
    // Keep subtle finger motion at rest.
    const typing = this.poseWant === "work" && mix.upper > .5;
    // Curl fingers in a staggered wave.
    const lively = st === "speaking" ? .04 + this.level * .05 : .025;
    for (const name of FINGERS) {
      const b = this.bone(name); if (!b) continue;
      if (!P[name]) b.quaternion.set(0, 0, 0, 1);
      if (mix.upper > .001) b.quaternion.slerp(toQ(pose.b[name] || ZERO3), mix.upper * (1 - .6 * (this.lapK || 0)));
      if (/Thumb/.test(name)) continue;
      const left = name.startsWith("left"), f = FINGER_PHASE[name] || 0;
      const order = /Index/.test(name) ? 0 : /Middle/.test(name) ? 1 : /Ring/.test(name) ? 2 : 3;
      let curl = lively * (1 + Math.sin(t * .9 - order * .35 + (left ? 0 : 1.3)));
      if (typing && /(Index|Middle)Proximal/.test(name)) curl += .32 * Math.max(0, Math.sin(t * 9 + f * 2.3 + (left ? 0 : 1.6)));
      b.quaternion.multiply(toQ([0, 0, left ? -curl : curl]));
    }
    // Open the palm for gestures.
    const open = /wave|bye|guide|bow/.test(this.once || "") || this.waveK > .3 ? 1
      : (this.lapK || 0) > .5 ? .75 : st === "speaking" ? .45 : 0;
    this.openK = approach(this.openK || 0, open, Math.min(1, k * 6));
    if (this.openK > .01) for (const name of FINGERS) {
      const b = this.bone(name); if (b) b.quaternion.slerp(toQ(OPEN[name] || ZERO3), this.openK);
    }
    this.handsOnLap();
    this.heartPosture(dt, now);
    Iris.direct(this);
    this.keepHandsOut();
    // Layer a right-handed wave over the clip.
    if (this.waveK > .01) {
      const w = ease(Math.min(1, this.waveK));
      for (const [name, e] of [["rightUpperArm", [0, 0, -.95]], ["rightLowerArm", [0, 0, -1 + Math.sin(t * 9) * .35]],
        ["rightHand", [0, 0, 0]]]) {
        const b = this.bone(name); if (!b) continue;
        b.quaternion.slerp(toQ(e).clone(), w);
      }
    }
    this.drape(k);
    // Scale hip displacement by clip height.
    const hips = this.bone("hips");
    const hm = moving ? this.motion.hips : _v.set(0, 0, 0);
    // Pose offsets use VRM 1.0 axes.
    const ph = pose.hips, mi = this.mirror ? -1 : 1;
    hm.lerp(_h.set(ph[0] * mi, ph[1], ph[2] * mi), mix.legs);
    // Avoid sideways drift while walking.
    const step = this.act === "walk" ? .25 : 1;
    hips.position.set(this.hipsBase.x + hm.x * this.hipsBase.y * step,
      this.hipsBase.y + hm.y * this.hipsBase.y * (this.act === "walk" ? .5 : 1) - (this.bounce || 0) * .015,
      this.hipsBase.z + hm.z * this.hipsBase.y * step);
    // Seat the avatar on the taskbar edge.
    const sitDrop = this.seated || this.once === "sit_in" || this.once === "sit_out" ? clamp(-hm.y / .41, 0, 1) : 0;
    this.sitK = approach(this.sitK, sitDrop, Math.min(1, k * 8));
    const sc = this.sceneScale || 1;
    const spin = this.has("dance") && !this.motion ? (now % 1600) / 1600 * Math.PI * 2 : 0;
    if (this.mode === "body") {
      const squash = this.landed && now - this.landed < 220 ? .95 : 1;
      this.vrm.scene.position.set(this.pos.x, this.pos.y - this.sitK * this.hipsY * .5 * sc, 0);
      this.vrm.scene.scale.set(sc, sc * squash, sc);
      this.yaw = approach(this.yaw || 0, this.face, .1);
      this.vrm.scene.rotation.y = this.baseYaw + (spin || this.yaw);
    } else {
      this.vrm.scene.scale.setScalar(sc);
      this.vrm.scene.rotation.y = this.baseYaw + spin;
    }
  }

  // Build the GM desk and book.
  buildDesk() {
    const desk = new THREE.Group();
    const top = new THREE.Mesh(new THREE.BoxGeometry(.95, .035, .42),
      new THREE.MeshStandardMaterial({color: 0x2a2229, roughness: .55}));
    const edge = new THREE.Mesh(new THREE.BoxGeometry(.95, .008, .01),
      new THREE.MeshStandardMaterial({color: 0xb89b5e, metalness: .8, roughness: .3}));
    edge.position.set(0, .012, .21);
    // Extend the front panel to the floor.
    const front = new THREE.Mesh(new THREE.BoxGeometry(.95, .62, .02),
      new THREE.MeshStandardMaterial({color: 0x221c21, roughness: .7}));
    front.position.set(0, -.31, .2);
    desk.add(top, edge, front);
    const book = new THREE.Group();
    const paper = new THREE.MeshStandardMaterial({color: 0xf6ece8, roughness: .9});
    const cover = new THREE.MeshStandardMaterial({color: 0x7d3a55, roughness: .6});
    for (const s of [-1, 1]) {
      const page = new THREE.Mesh(new THREE.BoxGeometry(.13, .012, .17), paper);
      page.position.set(s * .066, .02, 0); page.rotation.z = -s * .1;
      const back = new THREE.Mesh(new THREE.BoxGeometry(.135, .006, .175), cover);
      back.position.set(s * .067, .011, 0); back.rotation.z = -s * .1;
      book.add(page, back);
    }
    // Pink light pattern over the pages
    const rune = new THREE.Mesh(new THREE.RingGeometry(.028, .034, 32),
      new THREE.MeshBasicMaterial({color: ROSE, transparent: true, opacity: .55, side: THREE.DoubleSide,
        depthWrite: false}));
    rune.rotation.x = -Math.PI / 2; rune.position.set(.066, .029, 0);
    this.glowing.add(rune.material); this.rune = rune;
    book.add(rune);
    book.position.set(0, .02, -.06); book.rotation.x = .3;
    desk.add(book);
    this.book = book; this.desk = desk;
    desk.visible = false;
    this.scene.add(desk);
    if (this.glow) this.prepGlow();
  }

  decor(t, k) {
    const st = this.state, n = this.leaves.length;
    if (this.gm && this.mode !== "body" && !this.desk) this.buildDesk();
    if (this.desk) {
      const on = !!this.gm && this.mode !== "body";
      this.desk.visible = on;
      if (on) {
        // Position the desk in front at knee height.
        const sc = this.sceneScale || 1;
        this.desk.position.set(0, this.hipsY * .59 * sc + .16 * sc, .3 * sc);
        this.desk.scale.setScalar(sc);
        this.rune.material.opacity = this.gm === "read" ? .45 + .3 * Math.sin(t * 3) : .25;
        this.rune.rotation.z = t * .4;
      }
    }
    this.leaves.forEach((leaf, i) => {
      let o;
      if (st === "sleeping") o = .08;
      else if (st === "listening") o = .35 + this.mic * .6;
      else if (st === "thinking") { const h = (t * 7) % n, d = Math.min(Math.abs(i - h), n - Math.abs(i - h));
        o = .15 + .8 * Math.exp(-d * d / 4); }
      else if (st === "working") o = .5 + .35 * Math.sin(t * 4 + i * .7);
      else if (st === "speaking") o = .25 + this.level * .7;
      else o = .45 + .12 * Math.sin(t * .8 + i * .4);
      leaf.material.opacity = Math.min(1, o * 1.15);
    });
    this.collar.material.opacity = st === "speaking" ? .35 + this.level * .65 : st === "listening" ? .3 + this.mic * .5 : .3;
    // Reuse the voice signal for costume trim.
    const suitGlow = st === "sleeping" ? .3 : st === "speaking" ? .75 + this.level * 1.3
      : st === "listening" ? .75 + this.mic * 1.1 : st === "thinking" || st === "working" ? .9 + .45 * Math.sin(t * 4) : .8;
    for (const m of this.suitMats || []) m.emissiveIntensity = approach(m.emissiveIntensity ?? 1, suitGlow, .25);
    const neco = this.neco || this.has("neco");
    this.ears.visible = neco; this.tail.visible = neco;
    if (neco) this.tailLinks.forEach((l, i) => { l.rotation.z = Math.sin(t * 2.4 - i * .5) * .22; l.rotation.x = .12; });
    // Anchor the hair gradient to the head.
    const hy = this.bone("head").getWorldPosition(new THREE.Vector3()).y;
    const span = (this.headY - this.hipsY + .15) * this.vrm.scene.scale.y;
    this.hairU.uTime.value = t; this.hairU.uTop.value = hy - .15 * span; this.hairU.uBottom.value = hy - span;
    this.hairU.uGlow.value = st === "sleeping" ? .15 : st === "working" || st === "thinking" ? .9 : .55;
    for (const m of this.irises) {
      const glow = st === "thinking" || st === "working" ? .35 + .15 * Math.sin(t * 5) : 0;
      m.emissive.setRGB(glow, glow * .6, glow * .8);
    }
    // Scale head and body independently for chibi mode.
    const wantChibi = this.has("chibi");
    if (wantChibi !== !!this.chibiOn) { this.applyScale(wantChibi ? 1 : 0); this.puff = performance.now(); }
    this.chibiK = this.chibiOn ? 1 : 0;
  }
}

const TOES = /Toes$/;
const ZERO3 = [0, 0, 0];
// Upper-body mask for gestures
const UPPER = /^(chest|upperChest|neck|left(Shoulder|UpperArm|LowerArm|Hand|Thumb|Index|Middle|Ring|Little)|right(Shoulder|UpperArm|LowerArm|Hand|Thumb|Index|Middle|Ring|Little))/;
const BONES = ["hips", "spine", "chest", "upperChest", "neck", "head", "leftShoulder", "rightShoulder",
  "leftUpperArm", "rightUpperArm", "leftLowerArm", "rightLowerArm", "leftHand", "rightHand",
  "leftUpperLeg", "rightUpperLeg", "leftLowerLeg", "rightLowerLeg", "leftFoot", "rightFoot"];

// Procedural poses without motion capture
const sideMirror = L => {
  const o = {};
  for (const [k, v] of Object.entries(L)) {
    o[k] = v;
    if (k.startsWith("left")) o["right" + k.slice(4)] = [v[0], -v[1], -v[2]];
  }
  return o;
};
// Relaxed fingers curve slightly.
const HAND = sideMirror({
  leftThumbProximal: [0, -.25, .12], leftThumbIntermediate: [0, -.2, 0], leftThumbDistal: [0, -.15, 0],
  leftIndexProximal: [0, 0, -.18], leftIndexIntermediate: [0, 0, -.32], leftIndexDistal: [0, 0, -.2],
  leftMiddleProximal: [0, 0, -.26], leftMiddleIntermediate: [0, 0, -.4], leftMiddleDistal: [0, 0, -.24],
  leftRingProximal: [0, 0, -.32], leftRingIntermediate: [0, 0, -.45], leftRingDistal: [0, 0, -.26],
  leftLittleProximal: [0, 0, -.38], leftLittleIntermediate: [0, 0, -.48], leftLittleDistal: [0, 0, -.28],
});
// Weight on the right foot, left foot forward
const LEGS = {hips: [0, 0, .06], spine: [0, 0, -.05], chest: [0, 0, -.02], neck: [0, 0, .03],
  leftUpperLeg: [-.18, .08, -.1], leftLowerLeg: [.3, 0, 0], leftFoot: [-.1, 0, 0],
  rightUpperLeg: [.02, 0, -.05]};
// Hands folded low
const CLASP = sideMirror({leftShoulder: [0, 0, -.06], leftUpperArm: [-.18, -.65, -1.3], leftLowerArm: [0, -.7, 0],
  leftHand: [.05, .2, .2]});
const SIDES = sideMirror({leftShoulder: [0, 0, -.05], leftUpperArm: [-.05, .1, -1.28], leftLowerArm: [0, -.35, .05],
  leftHand: [0, .1, .25]});
const SIT_LEGS = sideMirror({spine: [.05, 0, 0], chest: [.03, 0, 0],
  leftUpperLeg: [-1.5, .12, -.06], leftLowerLeg: [1.45, 0, 0], leftFoot: [.25, 0, 0]});
// Rest each hand on its own knee.
const LAP = sideMirror({leftUpperArm: [-.5, -.3, -1.25], leftLowerArm: [0, -.6, 0], leftHand: [.15, 0, -.1]});
const STAND_HIPS = [-.04, -.012, 0], SIT_HIPS = [0, -.41, .31];
export const POSES = {
  stand: {b: {...HAND, ...LEGS, ...CLASP}, hips: STAND_HIPS},
  standSides: {b: {...HAND, ...LEGS, ...SIDES}, hips: STAND_HIPS},
  listen: {b: {...HAND, ...LEGS, ...CLASP, spine: [.06, 0, -.05], chest: [.04, 0, -.02], head: [0, 0, .14]}, hips: STAND_HIPS},
  think: {b: {...HAND, ...LEGS, leftUpperArm: [-.3, -.9, -1.2], leftLowerArm: [0, -1.6, 0],
    rightUpperArm: [-.5, .6, 1.25], rightLowerArm: [0, 2.3, 0], head: [.05, 0, .08]}, hips: STAND_HIPS},
  work: {b: {...HAND, ...LEGS, ...sideMirror({leftUpperArm: [-.55, -.4, -1.15], leftLowerArm: [0, -1.5, 0],
    leftHand: [0, 0, .25]}), head: [.12, 0, 0]}, hips: STAND_HIPS},
  sleepStand: {b: {...HAND, ...LEGS, ...CLASP, neck: [.2, 0, .03], head: [.25, 0, .1]}, hips: STAND_HIPS},
  sit: {b: {...HAND, ...SIT_LEGS, ...LAP}, hips: SIT_HIPS},
  sitBack: {b: {...HAND, ...SIT_LEGS, ...sideMirror({leftUpperArm: [.3, 0, -1.3], leftLowerArm: [0, -.2, 0]}),
    spine: [-.05, 0, 0]}, hips: SIT_HIPS},
  sleepSit: {b: {...HAND, ...SIT_LEGS, ...LAP, spine: [.18, 0, 0], chest: [.08, 0, 0], neck: [.25, 0, 0],
    head: [.3, 0, .12]}, hips: SIT_HIPS},
};
// Mirror the stance to shift weight.
function flipPose(pose) {
  const b = {};
  for (const [k, v] of Object.entries(pose.b)) {
    const other = k.startsWith("left") ? "right" + k.slice(4) : k.startsWith("right") ? "left" + k.slice(5) : k;
    b[other] = [v[0], -v[1], -v[2]];
  }
  return {b, hips: [-pose.hips[0], pose.hips[1], pose.hips[2]]};
}
const POSE_FLIP = Object.fromEntries(Object.entries(POSES).map(([k, v]) => [k, flipPose(v)]));
const LEG_BONES = /^(hips|left(UpperLeg|LowerLeg|Foot|Toes)|right(UpperLeg|LowerLeg|Foot|Toes))$/;
const FINGERS = Object.keys(HAND);
// Open palm for gestures
const OPEN = sideMirror({
  leftThumbProximal: [0, -.05, .28], leftThumbIntermediate: [0, -.05, 0], leftThumbDistal: [0, -.04, 0],
  leftIndexProximal: [0, .12, -.05], leftIndexIntermediate: [0, 0, -.06], leftIndexDistal: [0, 0, -.04],
  leftMiddleProximal: [0, .02, -.06], leftMiddleIntermediate: [0, 0, -.08], leftMiddleDistal: [0, 0, -.05],
  leftRingProximal: [0, -.07, -.08], leftRingIntermediate: [0, 0, -.1], leftRingDistal: [0, 0, -.06],
  leftLittleProximal: [0, -.15, -.1], leftLittleIntermediate: [0, 0, -.12], leftLittleDistal: [0, 0, -.07],
});
const FINGER_PHASE = Object.fromEntries(FINGERS.map((n, i) => [n, (i * 7) % 5]));
