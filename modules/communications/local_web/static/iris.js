/* Brief gesture commands and speech cues */
export function frame(state, now = Date.now() / 1000) {
  const layers = state?.layers || {};
  const result = {beat: null};
  for (const key of ["gaze", "expression", "pose", "gesture", "aura", "scene"]) {
    const c = layers[key], age = now - c?.at;
    if (!c || !(age >= 0 && age < c.duration)) {
      result[key] = {weight: 0, name: "", age: 0};
      continue;
    }
    const u = Math.min(1, Math.min(age, c.duration - age) / Math.min(.35, c.duration * .32));
    result[key] = {...c, age, weight: c.strength * u * u * (3 - 2 * u)};
  }
  const clock = state?.transport;
  if (clock && now >= clock.at && now - clock.at < 1.5 && clock.bpm > 0) {
    result.beat = ((clock.beat + (now - clock.at) * clock.bpm / 60) % 8 + 8) % 8;
  }
  return result;
}

const phones = {aa:"аaя", ih:"иiы", ou:"уuю", ee:"эeе", oh:"оoё", v_close:"мпбmpb",
  v_sz:"сзшщжчцsz", v_fv:"фвfv", v_l:"лl"};
const dictionary = new Map(Object.entries(phones).flatMap(([key, chars]) => [...chars].map(c => [c,key])));
let last = "", track = [], total = 0;
export function sample(text, at, seconds) {
  if (!text || !Number.isFinite(seconds) || at <= .06 || at >= seconds - .1) return "";
  if (text !== last) {
    last = text; total = 0;
    track = [...text.toLowerCase()].map(c => {
      const key = dictionary.get(c);
      total += c === "\n" ? .8 : /\s/.test(c) ? .35 : /\p{P}/u.test(c) ? 1.2 :
        key && !key.startsWith("v_") ? 1.5 : .75;
      return [total, key || (/\p{L}/u.test(c) ? "v_small" : "v_close")];
    });
  }
  const t = (at - .06) / (seconds - .16) * total;
  return track.find(([end]) => end > t)?.[1] || "";
}

const fallback = {delight:"happy", excited:"happy", shy:"relaxed", tired:"sad",
  inspired:"relaxed", thoughtful:"sad", focus:"angry", smirk:"relaxed", sorrow:"sad"};
export function expression(goal, manager, cue, voice, speaking, level) {
  for (const key of [...Object.keys(fallback), "v_fv", "v_close", "v_small", "v_l", "v_sz"]) {
    if (manager.getExpression(key)) goal[key] = 0;
  }
  if (cue.weight) {
    for (const k of ["happy","sad","angry","relaxed","surprised"]) goal[k] *= 1 - cue.weight;
    const key = manager.getExpression(cue.name) ? cue.name : fallback[cue.name];
    if (key) goal[key] = cue.weight * (1 - goal.blink * .7) * (speaking ? .38 : 1);
  }
  if (speaking && voice && manager.getExpression(voice)) {
    for (const k of ["aa","ih","ou","ee","oh"]) goal[k] *= .16;
    goal[voice] = voice.startsWith("v_") ? .78 : Math.min(.88, level * 1.2 + .08);
  }
}

const colors = {rose:[1,.18,.38], lilac:[.65,.33,1], ice:[.12,.74,1], gold:[1,.66,.19]};
export function accent(materials, state) {
  const {aura, scene, beat} = state;
  const pulse = beat === null ? 0 : .25 + .75 * Math.exp(-6 * (beat % 1));
  const k = aura.name === "off" ? 0 : Math.max(aura.weight, scene.weight * .32, pulse);
  const rgb = colors[aura.name] || colors.gold;
  for (const [mat,base,pigment] of materials) {
    mat.emissive.copy(base).multiplyScalar(1 - k);
    mat.emissive.r += rgb[0]*k; mat.emissive.g += rgb[1]*k; mat.emissive.b += rgb[2]*k;
    mat.color.setRGB(...rgb).lerp(pigment, 1-k);
  }
}

export function direct(actor) {
  const m = actor.motion, state = actor.iris;
  if (!m || actor.act === "drag" || actor.act === "fall") return;
  let cue = state.gesture, name = "heart_" + cue.name, loop = false;
  let clip = m.clips[name];
  if (!cue.weight || !clip || cue.age >= clip.dur) {
    cue = state.scene; loop = true;
    if (!cue.weight) return;
    name = {paint:"iris_paint",compose:"iris_keys",write:"iris_keys",idea:"iris_idea",
      edit:"heart_read",listen:"iris_beat",reflect:"heart_think"}[cue.name];
    clip = m.clips[name];
    if (!clip) return;
  }
  const t = name === "iris_beat" && state.beat !== null ? state.beat * clip.dur / 8 : cue.age;
  const k = cue.weight * (loop ? .86 : Math.min(1, (clip.dur - cue.age) / .3));
  const pose = {};
  m.sampleInto({clip,t,loop},pose,actor.irisHips,1);
  for (const [bone,q] of Object.entries(pose)) {
    if (!/Leg|Foot|Toes|hips/.test(bone)) actor.bone(bone)?.quaternion.slerp(q,k);
  }
}

// Keep the open palm in frame.
export function portraitSpan(gesture, aspect) {
  if (gesture.name !== "wave") return 1;
  const extra = Math.max(0, 1.03 / Math.max(.72, aspect) - 1);
  return 1 + extra * gesture.weight;
}
