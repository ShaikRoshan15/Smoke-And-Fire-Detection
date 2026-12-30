/* 3D evidence view: the analysed picture as a surface, raised where the SHAP
 * heatmap is red (supports the result) and lowered where it is blue. */
import * as THREE from '../vendor/three.module.min.js';

const loadImage = (src) => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = src; });

document.querySelectorAll('.relief').forEach((el) => {
  const io = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) { io.disconnect(); build(el).catch(() => el.classList.add('failed')); } }, { rootMargin: '300px' });
  io.observe(el);
});

async function build(el) {
  const canvas = el.querySelector('canvas'), stage = el.querySelector('.relief-stage'), slider = el.querySelector('input[type=range]');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  const heat = await loadImage(el.dataset.heatmap);
  const aspect = heat.naturalWidth / heat.naturalHeight;

  // signed influence per grid point, lightly blurred through downsampling
  const NX = 200, NY = Math.max(40, Math.round(NX / aspect));
  const c = document.createElement('canvas'); c.width = NX; c.height = NY;
  const g = c.getContext('2d', { willReadFrequently: true }); g.imageSmoothingQuality = 'high'; g.drawImage(heat, 0, 0, NX, NY);
  const px = g.getImageData(0, 0, NX, NY).data;
  const w = aspect >= 1 ? 4 : 4 * aspect, h = w / aspect;
  const geo = new THREE.PlaneGeometry(w, h, NX - 1, NY - 1);
  const inf = new Float32Array(NX * NY);
  for (let i = 0; i < inf.length; i++) inf[i] = (px[i * 4] - px[i * 4 + 2]) / 255;
  geo.setAttribute('inf', new THREE.BufferAttribute(inf, 1));

  const loader = new THREE.TextureLoader(), cache = {};
  const texture = (key) => cache[key] || (cache[key] = loader.loadAsync(el.dataset[key]).then((t) => { t.anisotropy = 8; return t; }));
  const U = { uMap: { value: await texture('overlay') }, uH: { value: 0 } };
  const mesh = new THREE.Mesh(geo, new THREE.ShaderMaterial({ uniforms: U, side: THREE.DoubleSide,
    vertexShader: 'attribute float inf; uniform float uH; varying vec2 vUv; varying vec3 vP; void main(){ vUv=uv; vec3 p=position; p.z+=inf*uH; vec4 m=modelViewMatrix*vec4(p,1.); vP=m.xyz; gl_Position=projectionMatrix*m; }',
    fragmentShader: `uniform sampler2D uMap; varying vec2 vUv; varying vec3 vP; void main(){
      vec3 n=normalize(cross(dFdx(vP),dFdy(vP))); if(!gl_FrontFacing) n=-n;
      float l=.62+.46*max(dot(n,normalize(vec3(-.45,.55,.75))),0.);
      vec3 c=texture2D(uMap,vUv).rgb*l; gl_FragColor=vec4(gl_FrontFacing?c:c*.3,1.); }` }));
  const group = new THREE.Group(); group.add(mesh);
  const frame = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.PlaneGeometry(w + .08, h + .08)), new THREE.LineBasicMaterial({ color: 0xff8a4c, transparent: true, opacity: .55 }));
  group.add(frame);
  const scene = new THREE.Scene(); scene.add(group);
  const camera = new THREE.PerspectiveCamera(36, 1, .1, 50);

  const HOME = { rx: -.78, ry: 0, rz: .38, d: 1 };
  const now = { rx: -.1, ry: 0, rz: 0, d: 1 }, want = { ...HOME };
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.dataset.motion === 'off';
  let raf = 0;
  const draw = () => {
    raf = 0;
    const k = still() ? 1 : .13; let moving = 0;
    for (const a of ['rx', 'rz', 'd']) { const e = want[a] - now[a]; now[a] += e * k; moving += Math.abs(e); }
    const eh = +slider.value / 100 * 1.5 - U.uH.value; U.uH.value += eh * k; moving += Math.abs(eh);
    group.rotation.set(now.rx, 0, 0); mesh.rotation.z = frame.rotation.z = now.rz;
    const fit = Math.max(h * 1.2 + .5, w * 1.2 / camera.aspect) / 2 / Math.tan(18 * Math.PI / 180);
    camera.position.set(0, .05, fit * now.d + .45); camera.lookAt(0, 0, 0);
    renderer.render(scene, camera);
    if (moving > .001) kick();
  };
  const kick = () => { if (!raf) raf = requestAnimationFrame(draw); };
  new ResizeObserver(() => { const r = stage.getBoundingClientRect(); if (!r.width) return; renderer.setSize(r.width, r.height, false); camera.aspect = r.width / r.height; camera.updateProjectionMatrix(); kick(); }).observe(stage);

  let drag = null;
  canvas.addEventListener('pointerdown', (e) => { drag = [e.clientX, e.clientY]; canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener('pointermove', (e) => {
    if (!drag) return;
    want.rz += (e.clientX - drag[0]) * .008; want.rx = Math.min(.15, Math.max(-1.4, want.rx + (e.clientY - drag[1]) * .006));
    drag = [e.clientX, e.clientY]; kick();
  });
  for (const ev of ['pointerup', 'pointercancel']) canvas.addEventListener(ev, () => { drag = null; });
  canvas.addEventListener('keydown', (e) => {
    const m = { ArrowLeft: ['rz', -.12], ArrowRight: ['rz', .12], ArrowUp: ['rx', -.08], ArrowDown: ['rx', .08] }[e.key];
    if (!m) return; e.preventDefault(); want[m[0]] += m[1]; want.rx = Math.min(.15, Math.max(-1.4, want.rx)); kick();
  });
  slider.addEventListener('input', kick);
  el.querySelector('[data-reset]').addEventListener('click', () => { Object.assign(want, HOME); slider.value = 55; kick(); });
  el.querySelectorAll('[data-layer]').forEach((b) => b.addEventListener('click', async () => {
    el.querySelectorAll('[data-layer]').forEach((o) => o.setAttribute('aria-pressed', String(o === b)));
    const t = await texture(b.dataset.layer);
    if (b.getAttribute('aria-pressed') === 'true') { U.uMap.value = t; kick(); }
  }));
  el.classList.add('ready'); kick();
}
