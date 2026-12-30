/* Real-time forest scene used behind every page.
 *
 * <body data-scene="home|page|result" data-fire="0..1" data-smoke="0..1">
 * Everything is generated in code: no textures or models are downloaded.
 */
import * as THREE from '../vendor/three.module.min.js';

const canvas = document.getElementById('scene');
const body = document.body;
const root = document.documentElement;
const reduced = matchMedia('(prefers-reduced-motion: reduce)');

let renderer = null;
try {
  // opaque context: tree edges use alpha-to-coverage, which must not let the page show through
  const opts = { alpha: false, antialias: true, powerPreference: 'high-performance' };
  const context = canvas.getContext('webgl2', opts);
  if (!context) throw new Error('WebGL 2 unavailable');
  renderer = new THREE.WebGLRenderer({ canvas, context, ...opts });
} catch (_) {
  root.classList.add('no-webgl');       // CSS shows a painted sky instead
}
if (renderer) start();

function start() {
  const isHome = body.dataset.scene === 'home';
  const small = innerWidth < 768;
  const fireLevel = parseFloat(body.dataset.fire || '0');
  const smokeLevel = parseFloat(body.dataset.smoke || '0');

  // ------------------------------------------------------------ deterministic noise
  let s = 90210;
  const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
  const perm = new Float32Array(4096).map(() => rnd());
  const hash = (x, y) => perm[((x * 73 + y * 1051) % 4096 + 4096) % 4096];
  const smooth = (t) => t * t * (3 - 2 * t);
  const step = (a, b, x) => smooth(Math.min(1, Math.max(0, (x - a) / (b - a))));
  const noise = (x, y) => {
    const xi = Math.floor(x), yi = Math.floor(y), u = smooth(x - xi), v = smooth(y - yi);
    const a = hash(xi, yi), b = hash(xi + 1, yi), c = hash(xi, yi + 1), d = hash(xi + 1, yi + 1);
    return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
  };
  const fbm = (x, y, o = 5) => { let v = 0, a = .5; for (let i = 0; i < o; i++) { v += a * noise(x, y); x = x * 2.03 + 17; y = y * 2.03 + 9; a *= .5; } return v; };
  const ridge = (x, y) => { let v = 0, a = .55; for (let i = 0; i < 5; i++) { v += a * (1 - Math.abs(noise(x, y) * 2 - 1)); x = x * 2.1 + 5; y = y * 2.1 + 31; a *= .48; } return v; };

  const heightAt = (x, z) => {
    let h = fbm(x * .013 + 40, z * .013 + 40) * 26 - 12;
    h += step(45, 210, Math.abs(x + z * .12)) * 34 * (.6 + fbm(x * .01, z * .01, 3));
    const far = step(-110, -400, z);
    h += far * Math.pow(ridge(x * .0062 + 3, z * .0062), 2.1) * 125;
    h += 17 * Math.exp(-((x - 16) ** 2 + (z + 46) ** 2) / 1500);        // the knoll that burns
    return h;
  };

  const FIRE = new THREE.Vector3(16, heightAt(16, -42), -42);

  // ------------------------------------------------------------ shared uniforms
  const DUSK = { zenith: '#0a1524', horizon: '#5d4b4c', haze: '#ef8136', fog: '#39383f', ambient: '#50627a', sun: '#ff8d45', dir: [-.42, .055, -.9], dens: .0036, stars: 1 };
  const DAY = { zenith: '#6f93ab', horizon: '#d5d5c8', haze: '#ffe5b4', fog: '#b9c1bd', ambient: '#a9b9bd', sun: '#ffe0a8', dir: [-.55, .34, -.76], dens: .0023, stars: 0 };
  const U = {
    uTime: { value: 0 }, uFire: { value: FIRE }, uPower: { value: fireLevel }, uFlick: { value: 1 },
    uSmoke: { value: smokeLevel }, uHeat: { value: 0 }, uScan: { value: 0 },
    uZenith: { value: new THREE.Color() }, uHorizon: { value: new THREE.Color() }, uHaze: { value: new THREE.Color() },
    uFog: { value: new THREE.Color() }, uAmb: { value: new THREE.Color() }, uSunCol: { value: new THREE.Color() },
    uSun: { value: new THREE.Vector3() }, uDens: { value: .003 }, uStars: { value: 1 }, uNoise: { value: null },
  };
  const target = {};
  const setTheme = (instant) => {
    const t = root.dataset.theme === 'light' ? DAY : DUSK;
    target.t = t;
    if (instant) blendTheme(1);
  };
  const tmpC = new THREE.Color(), tmpV = new THREE.Vector3();
  function blendTheme(k) {
    const t = target.t;
    for (const [u, key] of [['uZenith', 'zenith'], ['uHorizon', 'horizon'], ['uHaze', 'haze'], ['uFog', 'fog'], ['uAmb', 'ambient'], ['uSunCol', 'sun']])
      U[u].value.lerp(tmpC.set(t[key]), k);
    U.uSun.value.lerp(tmpV.set(...t.dir).normalize(), k).normalize();
    U.uDens.value += (t.dens - U.uDens.value) * k;
    U.uStars.value += (t.stars - U.uStars.value) * k;
  }
  U.uSun.value.set(-.4, .2, -.9);
  setTheme(true);
  new MutationObserver(() => { setTheme(reduced.matches); wake(); }).observe(root, { attributes: true, attributeFilter: ['data-theme'] });

  // tiling cloud noise, shared by smoke, flames and sky
  {
    const N = 256, data = new Uint8Array(N * N * 4), P = [4, 8, 16, 32, 64], g = P.map((p) => Float32Array.from({ length: p * p }, rnd));
    for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
      let v = 0, a = .52;
      P.forEach((p, i) => {
        const fx = x / N * p, fy = y / N * p, xi = fx | 0, yi = fy | 0, u = smooth(fx - xi), w = smooth(fy - yi);
        const at = (X, Y) => g[i][(Y % p) * p + X % p];
        v += a * ((at(xi, yi) * (1 - u) + at(xi + 1, yi) * u) * (1 - w) + (at(xi, yi + 1) * (1 - u) + at(xi + 1, yi + 1) * u) * w);
        a *= .5;
      });
      data.fill(Math.min(255, v * 262), (y * N + x) * 4, (y * N + x) * 4 + 4);
    }
    const t = new THREE.DataTexture(data, N, N);
    t.wrapS = t.wrapT = THREE.RepeatWrapping; t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter;
    t.generateMipmaps = true; t.needsUpdate = true;
    U.uNoise.value = t;
  }

  const COMMON = /* glsl */`
    uniform float uTime,uPower,uFlick,uSmoke,uHeat,uScan,uDens,uStars;
    uniform vec3 uFire,uZenith,uHorizon,uHaze,uFog,uAmb,uSunCol,uSun;
    uniform sampler2D uNoise;
    vec3 tone(vec3 c){ c*=1.08; c=(c*(2.51*c+.03))/(c*(2.43*c+.59)+.14); return pow(clamp(c,0.,1.),vec3(1./2.2)); }
    vec3 fogCol(vec3 dir){ float g=pow(max(dot(dir,uSun),0.),7.); return mix(uFog,uHaze*.8,g*.42); }
    vec3 atmos(vec3 c, vec3 w){
      vec3 v=w-cameraPosition; float d=length(v);
      float low=exp(-max(w.y+4.,0.)*.055);
      float f=1.-exp(-d*uDens*(.75+low*1.1));
      return mix(c,fogCol(v/d),f);
    }
    vec3 fireLight(vec3 w){
      float d=distance(w,uFire+vec3(0.,5.,0.));
      return vec3(1.,.36,.09)*uPower*uFlick*(5.2/(1.+d*d*.0065));
    }
    // attribution view: distance from the fire drawn as a heat ramp, plus an expanding survey ring
    vec3 analyse(vec3 c, vec3 w){
      float d=distance(w.xz,uFire.xz), l=dot(c,vec3(.35,.5,.15));
      float n=texture2D(uNoise,w.xz*.011).r;
      float h=clamp(exp(-d*.021)*1.25+(n-.5)*.75,0.,1.);
      vec3 ramp=mix(vec3(.02,.09,.28),vec3(.05,.38,.62),smoothstep(.0,.3,h));
      ramp=mix(ramp,vec3(.95,.62,.12),smoothstep(.32,.62,h));
      ramp=mix(ramp,vec3(1.,.13,.04),smoothstep(.62,.95,h));
      c=mix(c,ramp*(.28+l*2.6),uHeat*.9);
      float r=fract(uTime*.16)*150.;
      float ring=exp(-abs(d-r)*.9)+.25*exp(-max(r-d,0.)*.1)*step(d,r);
      return c+vec3(1.,.72,.42)*ring*uScan*(1.-r/150.)*.9;
    }`;
  const mat = (o) => new THREE.ShaderMaterial({ uniforms: U, ...o, vertexShader: COMMON + o.vertexShader, fragmentShader: COMMON + o.fragmentShader });

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(48, 1, .5, 1400);

  // ------------------------------------------------------------ sky
  const sky = new THREE.Mesh(new THREE.SphereGeometry(1000, 40, 24), mat({
    side: THREE.BackSide, depthWrite: false,
    vertexShader: 'varying vec3 vD; void main(){ vD=position; vec4 p=projectionMatrix*mat4(mat3(viewMatrix))*vec4(position,1.); gl_Position=p.xyww; }',
    fragmentShader: /* glsl */`varying vec3 vD;
      float h3(vec3 p){ return fract(sin(dot(p,vec3(12.98,78.23,37.72)))*43758.5); }
      void main(){
        vec3 d=normalize(vD); float y=max(d.y,0.), sd=max(dot(d,uSun),0.);
        vec3 c=mix(uHorizon,uZenith,pow(smoothstep(0.,.62,y),.62));
        c=mix(fogCol(d),c,smoothstep(-.01,.13,d.y));
        c+=uHaze*(pow(sd,7.)*.42*(1.-y)+pow(sd,60.)*.5+smoothstep(.9995,.9999,sd)*2.4);
        vec2 p=d.xz/(y+.13);
        float a=texture2D(uNoise,p*.055+uTime*.0011).r, b=texture2D(uNoise,p*vec2(.16,.11)-uTime*.0016).r;
        float cl=smoothstep(.5,.86,a*.68+b*.4)*smoothstep(.02,.2,d.y);
        vec3 cc=mix(uHorizon*.75,uHaze*1.05,pow(sd,2.5)*.8+.1);
        c=mix(c,cc,cl*.72);
        vec3 g3=d*170., q=floor(g3); float st=step(.996,h3(q))*smoothstep(.32,.05,length(fract(g3)-.5))*smoothstep(.15,.5,d.y)*(1.-cl);
        c+=st*uStars*(.35+.35*sin(uTime*2.+h3(q+3.)*40.));
        c=mix(c,vec3(dot(c,vec3(.3,.5,.2)))*vec3(.55,.75,1.),uHeat*.7);
        gl_FragColor=vec4(tone(c),1.);
      }`,
  }));
  sky.frustumCulled = false; sky.renderOrder = -10;
  scene.add(sky);

  // ------------------------------------------------------------ terrain
  const seg = small ? 150 : 230;
  const tg = new THREE.PlaneGeometry(900, 720, seg, seg); tg.rotateX(-Math.PI / 2); tg.translate(0, 0, -190);
  const pos = tg.attributes.position;
  for (let i = 0; i < pos.count; i++) pos.setY(i, heightAt(pos.getX(i), pos.getZ(i)));
  tg.computeVertexNormals();
  scene.add(new THREE.Mesh(tg, mat({
    vertexShader: 'varying vec3 vW,vN; void main(){ vW=position; vN=normal; gl_Position=projectionMatrix*viewMatrix*vec4(position,1.); }',
    fragmentShader: /* glsl */`varying vec3 vW,vN;
      void main(){
        vec3 n=normalize(vN);
        float a=texture2D(uNoise,vW.xz*.021).r, b=texture2D(uNoise,vW.xz*.17).r, c0=texture2D(uNoise,vW.xz*.006).r;
        n=normalize(n+vec3(b-.5,0.,a-.5)*.55);
        vec3 grass=mix(vec3(.075,.085,.04),vec3(.21,.17,.085),smoothstep(.3,.75,a*.6+b*.4));
        vec3 rock=mix(vec3(.13,.13,.135),vec3(.3,.28,.26),b);
        float far=smoothstep(-150.,-250.,vW.z);
        float slope=1.-smoothstep(.62,.9,vN.y+(b-.5)*.2);
        vec3 c=mix(grass,rock,max(slope,far*smoothstep(26.,60.,vW.y)));
        c=mix(c,vec3(.03,.045,.03),far*(1.-smoothstep(20.,62.,vW.y+a*22.))*.85);
        c=mix(c,vec3(.75,.8,.86),smoothstep(62.,84.,vW.y+b*26.)*smoothstep(.42,.75,vN.y)*far);
        float burn=smoothstep(34.,6.,distance(vW.xz,uFire.xz)+a*18.)*step(.01,uPower);
        c=mix(c,vec3(.018,.015,.013),burn*.92);
        float sun=max(dot(n,normalize(uSun+vec3(0.,.12,0.))),0.);
        vec3 l=uAmb*(.42+.4*n.y)+uSunCol*sun*1.55;
        c=c*l+c*fireLight(vW)*(.5+.7*max(dot(n,normalize(uFire+vec3(0.,9.,0.)-vW)),0.));
        c+=vec3(1.,.22,.03)*burn*smoothstep(.66,.8,b)*uPower*uFlick*.8;
        c=analyse(c,vW);
        gl_FragColor=vec4(tone(atmos(c,vW)),1.);
      }`,
  })));

  // ------------------------------------------------------------ conifers
  const treeTex = (() => {
    const W = 1024, H = 1024, c = document.createElement('canvas'); c.width = W; c.height = H;
    const g = c.getContext('2d'), CW = W / 4;
    for (let v = 0; v < 4; v++) {
      const cx = CW * (v + .5), dead = v === 3, sparse = [1, .78, 1.12, .55][v];
      g.save(); g.beginPath(); g.rect(CW * v + 3, 0, CW - 6, H); g.clip(); g.lineCap = 'round';
      g.fillStyle = '#4a3a2c'; g.beginPath(); g.moveTo(cx - 9, H); g.lineTo(cx - 1.5, 30); g.lineTo(cx + 1.5, 30); g.lineTo(cx + 9, H); g.fill();
      const rows = dead ? 34 : 74;
      for (let i = 0; i < rows; i++) {
        const t = i / rows, y = 26 + t * (H * (dead ? .84 : .9));
        const spread = (10 + Math.pow(t, .82) * 104 * sparse) * (.72 + rnd() * .42);
        for (const dir of [-1, 1]) {
          if (dead && rnd() < .3) continue;
          const len = spread * (.7 + rnd() * .4), droop = len * (.26 + rnd() * .2) + 5, ex = cx + dir * len, ey = y + droop;
          g.strokeStyle = '#3d3226'; g.lineWidth = dead ? 2.4 : 2;
          g.beginPath(); g.moveTo(cx, y); g.quadraticCurveTo(cx + dir * len * .55, y + droop * .3, ex, ey); g.stroke();
          const nN = dead ? 5 : Math.max(9, len * .62);
          for (let k = 0; k < nN; k++) {
            const u = Math.pow(rnd(), .8), px = cx + dir * len * u, py = y + droop * (u * u * .7 + u * .3);
            const shade = 58 + rnd() * 62 + u * 46;
            g.strokeStyle = dead ? '#4b3d30' : `rgb(${shade * .62 | 0},${shade | 0},${shade * .52 | 0})`;
            g.lineWidth = dead ? 1.2 : 1.6 + rnd() * 1.8;
            const nl = (dead ? 14 : 15) * (.6 + rnd() * .7) * (.55 + t * .6);
            g.beginPath(); g.moveTo(px, py); g.lineTo(px + dir * nl * (.3 + rnd() * .5), py + nl * (.35 + rnd() * .6)); g.stroke();
          }
        }
      }
      g.restore();
    }
    const t = new THREE.CanvasTexture(c); t.anisotropy = 4; return t;
  })();

  const clearings = isHome
    ? [[-14, 122, 13], [-6, 96, 9], [-24, 26, 11], [58, 14, 9], [-4, 60, 7]]
    : [[0, 104, 12], [2, 84, 8]];
  const wantTrees = small ? 4800 : 9000;
  // keep the line of sight from the ground-level cameras to the fire open
  const sights = (isHome ? [[-14, 122, 21], [-24, 26, 13]] : [[0, 104, 19]]).map(([x, z, h]) => [x, heightAt(x, z) + h, z]);
  const blocks = (x, z, top) => sights.some(([sx, sy, sz]) => {
    const dx = FIRE.x - sx, dz = FIRE.z - sz, L2 = dx * dx + dz * dz, t = ((x - sx) * dx + (z - sz) * dz) / L2;
    if (t < 0 || t > .97) return false;
    return Math.hypot(sx + dx * t - x, sz + dz * t - z) < 9 + t * 15 && top > sy + (FIRE.y + 1 - sy) * t;
  });
  const quad = new THREE.PlaneGeometry(1, 1); quad.translate(0, .5, 0);
  const q2 = quad.clone().rotateY(Math.PI / 2), pine = new THREE.InstancedBufferGeometry();
  {
    const merge = (n, k) => { const a = new Float32Array(quad.attributes[n].count * k * 2); a.set(quad.attributes[n].array); a.set(q2.attributes[n].array, quad.attributes[n].array.length); return new THREE.BufferAttribute(a, k); };
    pine.setAttribute('position', merge('position', 3)); pine.setAttribute('uv', merge('uv', 2));
    pine.setIndex([...quad.index.array, ...Array.from(quad.index.array, (i) => i + 4)]);
    const list = [];
    for (let i = 0, tries = 0; i < wantTrees && tries < wantTrees * 8; tries++) {
      const near = rnd() < .45, x = (rnd() - .5) * (near ? 260 : 620), z = near ? 130 - rnd() * 210 : 100 - rnd() * 420, y = heightAt(x, z);
      if (fbm(x * .022 + 9, z * .022, 3) < .36 + rnd() * .12 || y > 46 + rnd() * 16) continue;
      if (clearings.some(([cx, cz, r]) => (x - cx) ** 2 + (z - cz) ** 2 < r * r)) continue;
      const df = Math.hypot(x - FIRE.x, z - FIRE.z);
      if (fireLevel > 0 && df < 9 && rnd() < .5) continue;
      let h = 7 + rnd() * rnd() * 12 + rnd() * 3, burnt = fireLevel > 0 && df < 24 && rnd() < .55;
      if (blocks(x, z, y + h)) { h = 1.6 + rnd() * 2.6; if (blocks(x, z, y + h)) continue; }   // saplings only
      list.push([x, y - .5, z, h, rnd() * 6.283, burnt ? 3 : (rnd() * 3) | 0, .6 + rnd() * .75, .28 + rnd() * .16]); i++;
    }
    list.sort((m, n) => n[2] - m[2]);               // nearest first: hidden trees are rejected early
    const a = list.flatMap((t) => t.slice(0, 4)), b = list.flatMap((t) => t.slice(4));
    pine.setAttribute('iA', new THREE.InstancedBufferAttribute(new Float32Array(a), 4));
    pine.setAttribute('iB', new THREE.InstancedBufferAttribute(new Float32Array(b), 4));
    pine.instanceCount = a.length / 4;
  }
  const treeMat = mat({
    side: THREE.DoubleSide, alphaToCoverage: true,
    vertexShader: /* glsl */`attribute vec4 iA,iB; varying vec2 vUv; varying vec3 vW,vB; varying float vS;
      void main(){
        float c=cos(iB.x),s=sin(iB.x); vec3 p=position; p.xz*=iA.w*iB.w*1.25; p.y*=iA.w;
        p.xz=mat2(c,-s,s,c)*p.xz;
        float w=sin(uTime*1.1+iA.x*.09+iA.z*.06)+.5*sin(uTime*2.7+iA.x);
        p.x+=w*uv.y*uv.y*iA.w*.013;
        vW=p+iA.xyz; vB=iA.xyz; vUv=vec2((iB.y+uv.x)*.25,uv.y); vS=iB.z;
        gl_Position=projectionMatrix*viewMatrix*vec4(vW,1.);
      }`,
    fragmentShader: /* glsl */`uniform sampler2D uTree; varying vec2 vUv; varying vec3 vW,vB; varying float vS;
      void main(){
        vec4 t=texture2D(uTree,vUv); 
        float d=distance(vW,cameraPosition);
        float a=t.a*(1.+min(d*.012,1.6)); 
        if(a<.38) discard;
        vec3 base=pow(t.rgb,vec3(2.2))*vS*vec3(.42,.46,.5);
        vec3 v=normalize(vW-cameraPosition);
        float back=pow(max(dot(v,uSun),0.),4.);
        vec3 l=uAmb*(.35+.55*vUv.y)+uSunCol*(.16+back*1.0)*(.25+.75*vUv.y);
        vec3 c=base*l+(base*.9+.006)*fireLight(vW)*(.35+.65*vUv.y);
        c=analyse(c,vW);
        gl_FragColor=vec4(tone(atmos(c,vW)),clamp((a-.38)*4.,0.,1.));
      }`,
  });
  treeMat.uniforms = { ...U, uTree: { value: treeTex } };
  const trees = new THREE.Mesh(pine, treeMat); trees.frustumCulled = false; scene.add(trees);

  // ------------------------------------------------------------ billboards: smoke, valley mist, flames, embers, glow
  const billboards = (n, fill, material, order) => {
    const g = new THREE.InstancedBufferGeometry(), p = new THREE.PlaneGeometry(1, 1);
    g.setAttribute('position', p.attributes.position); g.setAttribute('uv', p.attributes.uv); g.setIndex(p.index);
    const a = new Float32Array(n * 4); for (let i = 0; i < n; i++) a.set(fill(i / n, i), i * 4);
    g.setAttribute('iA', new THREE.InstancedBufferAttribute(a, 4)); g.instanceCount = n;
    const m = new THREE.Mesh(g, material); m.frustumCulled = false; m.renderOrder = order; scene.add(m); return m;
  };
  const RIGHT = 'vec3 R=vec3(viewMatrix[0][0],viewMatrix[1][0],viewMatrix[2][0]); vec3 Up=vec3(viewMatrix[0][1],viewMatrix[1][1],viewMatrix[2][1]);';
  const additive = { transparent: true, depthWrite: false, blending: THREE.AdditiveBlending };

  // mist lying in the valley
  billboards(small ? 9 : 16, (t) => { const x = (rnd() - .5) * 260, z = -190 + t * 235; return [x, heightAt(x * .5, z) + 5 + rnd() * 6, z, 70 + rnd() * 60]; }, mat({
    transparent: true, depthWrite: false,
    vertexShader: `attribute vec4 iA; varying vec2 vUv; varying vec3 vW; varying float vK; void main(){ ${RIGHT}
      vUv=uv; vK=iA.w; vec3 c=iA.xyz; c.x+=sin(uTime*.03+iA.w)*22.;
      vW=c+R*position.x*iA.w*1.8+vec3(0.,1.,0.)*position.y*iA.w*.26; gl_Position=projectionMatrix*viewMatrix*vec4(vW,1.); }`,
    fragmentShader: `varying vec2 vUv; varying vec3 vW; varying float vK; void main(){
      vec2 q=vUv*2.-1.; float n=texture2D(uNoise,vUv*vec2(.7,.22)+vec2(uTime*.004+vK,vK*.37)).r;
      float a=smoothstep(1.,.15,length(q))*smoothstep(.3,.8,n)*.34*smoothstep(18.,60.,distance(vW,cameraPosition));
      vec3 v=normalize(vW-cameraPosition); vec3 c=fogCol(v)*1.12+fireLight(vW)*.1;
      gl_FragColor=vec4(tone(c),a*(1.-uHeat*.7)); }`,
  }), 1);

  const spot = () => { const a = rnd() * 6.283, r = Math.sqrt(rnd()), x = FIRE.x + Math.cos(a) * r * 25, z = FIRE.z + Math.sin(a) * r * 11; return [x, heightAt(x, z), z]; };

  if (smokeLevel > 0) {
    const n = Math.round((small ? 40 : 78) * (.55 + smokeLevel * .45));
    billboards(n, (t) => { const p = spot(); return [p[0], p[1], p[2], t]; }, mat({
      transparent: true, depthWrite: false,
      vertexShader: `attribute vec4 iA; varying vec2 vUv; varying vec3 vW; varying float vL,vS; void main(){ ${RIGHT}
        float l=fract(uTime*.021+iA.w); vL=l; vS=iA.w; vUv=uv;
        vec3 c=iA.xyz; float g=.5+uSmoke*.6;
        c.y+=3.+pow(l,.78)*92.*g; c.x+=pow(l,1.7)*85.+sin(l*9.+iA.w*50.)*4.*l; c.z-=l*l*34.;
        float z=mix(9.,54.,pow(l,.8))*g*(.75+fract(iA.w*37.)*.5), r=(fract(iA.w*91.)-.5)*3.+uTime*.05*(fract(iA.w*17.)-.5);
        vec2 p=mat2(cos(r),-sin(r),sin(r),cos(r))*position.xy*z;
        vW=c+R*p.x+Up*p.y; gl_Position=projectionMatrix*viewMatrix*vec4(vW,1.); }`,
      fragmentShader: `varying vec2 vUv; varying vec3 vW; varying float vL,vS; void main(){
        vec2 q=vUv*2.-1.; float r=length(q);
        float n=texture2D(uNoise,vUv*.42+vec2(vS*7.3,vS*3.1-uTime*.012)).r, m=texture2D(uNoise,vUv*1.15+vec2(-vS*5.,uTime*.018)).r;
        float body=smoothstep(1.,.05,r+(n-.5)*.95)*smoothstep(.2,.72,n*.65+m*.45);
        float a=body*smoothstep(0.,.05,vL)*pow(1.-vL,.85)*(.55+uSmoke*.5);
        float lit=clamp(.45+(vUv.y-.5)*.5+(n-.5)*1.5,0.,1.3);
        vec3 c=mix(vec3(.07,.065,.065),vec3(.42,.4,.4),vL*.9)*(uAmb*1.3+uSunCol*.5)*(.25+lit*1.15);
        c+=vec3(1.,.3,.07)*uPower*uFlick*exp(-vL*9.)*(1.35-vUv.y)*m*1.7;
        c=mix(c,atmos(c,vW),.45); gl_FragColor=vec4(tone(c),clamp(a,0.,.94)*(1.-uHeat*.72)); }`,
    }), 2);
  }

  if (fireLevel > 0) {
    // soft light bloom around the fire front
    billboards(1, () => [FIRE.x, FIRE.y + 6, FIRE.z, 1], mat({ ...additive, depthTest: false,
      vertexShader: `attribute vec4 iA; varying vec2 vUv; void main(){ ${RIGHT} vUv=uv*2.-1.;
        vec3 w=iA.xyz+R*position.x*120.+Up*position.y*78.; gl_Position=projectionMatrix*viewMatrix*vec4(w,1.); }`,
      fragmentShader: 'varying vec2 vUv; void main(){ float r=max(1.-length(vUv),0.); gl_FragColor=vec4(vec3(1.,.36,.1)*r*r*r*uPower*uFlick*.42*(1.-uHeat*.6),1.); }' }), 3);

    billboards(Math.round((small ? 38 : 64) * (.35 + fireLevel * .65)), () => { const p = spot(); return [p[0], p[1] - .8, p[2], rnd()]; }, mat({ transparent: true, depthWrite: false,
      blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor,   // glows at night, keeps its colour by day
      vertexShader: `attribute vec4 iA; varying vec2 vUv; varying float vS; varying vec3 vW; void main(){ ${RIGHT}
        vUv=uv; vS=iA.w; float pulse=.86+.14*sin(uTime*3.+iA.w*60.);
        float h=(6.+pow(fract(iA.w*13.7),2.)*17.)*(.45+uPower*.65)*pulse, w=h*(.5+.32*fract(iA.w*5.3));
        vW=iA.xyz+normalize(vec3(R.x,0.,R.z))*position.x*w+vec3(0.,1.,0.)*(position.y+.5)*h; vW.x+=uv.y*uv.y*h*.22;
        gl_Position=projectionMatrix*viewMatrix*vec4(vW,1.); }`,
      fragmentShader: `varying vec2 vUv; varying float vS; varying vec3 vW; void main(){
        float t=uTime*(.55+vS*.25), y=vUv.y;
        float n=texture2D(uNoise,vec2(vUv.x*.42+vS*9.,y*.34-t*.62)).r, m=texture2D(uNoise,vec2(vUv.x*.95-vS*4.,y*.75-t*1.15)).r;
        float f=n*.62+m*.42; float x=abs((vUv.x-.5)*2.+(n-.5)*y*1.7);
        float w=.82*pow(1.-y,.62)*smoothstep(-.02,.1,y);
        float d=smoothstep(.0,.2,y)*smoothstep(w,w*.12,x)*smoothstep(y*.98,y*.98+.36,f+.17)*smoothstep(1.,.7,y);
        vec3 c=mix(vec3(.75,.07,.0),vec3(1.,.36,.03),smoothstep(.1,.5,d));
        c=mix(c,vec3(1.,.72,.26),smoothstep(.55,1.,d*(1.15-y*.55)));
        float k=d*(1.-uHeat*.45); gl_FragColor=vec4(c*k*.72,k*.5); }` }), 4);

    billboards(Math.round((small ? 110 : 260) * fireLevel) + 20, () => { const p = spot(); return [p[0], p[1], p[2], rnd()]; }, mat({ ...additive,
      vertexShader: `attribute vec4 iA; varying vec2 vUv; varying float vA; void main(){ ${RIGHT}
        float l=fract(uTime*(.07+.09*fract(iA.w*7.))+iA.w*31.); vUv=uv*2.-1.;
        vec3 c=iA.xyz; c.y+=2.+l*(26.+30.*fract(iA.w*3.)); c.x+=l*l*42.+sin(uTime*1.7+iA.w*80.)*2.6*l; c.z+=cos(uTime*1.3+iA.w*50.)*3.*l;
        vA=(1.-l)*smoothstep(0.,.05,l)*(.55+.45*sin(uTime*11.+iA.w*90.));
        float z=.16+.22*fract(iA.w*19.); vec3 w=c+R*position.x*z+Up*position.y*z; gl_Position=projectionMatrix*viewMatrix*vec4(w,1.); }`,
      fragmentShader: 'varying vec2 vUv; varying float vA; void main(){ float r=max(1.-length(vUv),0.); gl_FragColor=vec4(vec3(1.,.5,.14)*r*vA*2.4*(1.-uHeat),1.); }' }), 5);
  }

  // ------------------------------------------------------------ camera
  const V = (x, y, z) => new THREE.Vector3(x, y, z);
  const over = (x, z, h) => V(x, heightAt(x, z) + h, z);
  const F = (dx, dy, dz) => V(FIRE.x + dx, FIRE.y + dy, FIRE.z + dz);
  const shots = isHome ? [
    { p: over(-14, 122, 21), t: F(-3, 17, -40) },     // establishing shot
    { p: over(-24, 26, 13), t: F(-21, 6, 0) },         // close on the fire front
    { p: F(-34, 74, 66), t: F(-22, 0, 2) },              // aerial attribution view
    { p: V(-10, 84, 128), t: V(-24, 40, -170) },         // pull back to the range
  ] : [{ p: over(0, 104, 19), t: body.dataset.scene === 'result' ? F(-30, -21, -20) : F(-14, 17, -20) }];
  const eye = shots[0].p.clone(), look = shots[0].t.clone(), wantEye = V(), wantLook = V();
  const marks = [...document.querySelectorAll('[data-shot]')];
  let shot = 0;
  const readShot = () => {
    if (!isHome || !marks.length) return 0;
    const mid = innerHeight / 2;
    let v = 0;
    const c = marks.map((m) => { const r = m.getBoundingClientRect(); return r.top + r.height / 2; });
    if (mid <= c[0]) return 0;
    for (let i = 0; i < c.length - 1; i++) if (mid >= c[i] && mid < c[i + 1]) { const t = (mid - c[i]) / (c[i + 1] - c[i]); v = i + step(.12, .88, t); return Math.min(v, shots.length - 1); }
    return shots.length - 1;
  };
  const mouse = { x: 0, y: 0, sx: 0, sy: 0 };
  if (matchMedia('(pointer: fine)').matches) addEventListener('pointermove', (e) => { mouse.x = e.clientX / innerWidth * 2 - 1; mouse.y = e.clientY / innerHeight * 2 - 1; }, { passive: true });

  // ------------------------------------------------------------ loop, with automatic resolution scaling
  const best = Math.min(devicePixelRatio || 1, small ? 1.25 : 1.5);
  let ratio = best, W = 0, H = 0;
  try { ratio = Math.min(best, Math.max(.45, parseFloat(sessionStorage.getItem('wildfire-ratio')) || best)); } catch (_) {}
  const resize = () => {
    W = innerWidth; H = canvas.clientHeight || innerHeight;
    renderer.setPixelRatio(ratio); renderer.setSize(W, H, false);
    camera.aspect = W / H; camera.fov = W < H ? 62 : 48; camera.updateProjectionMatrix(); wake();
  };
  let raf = 0, last = 0, acc = 0, cnt = 0, slow = 0, warm = 0, time = 12, first = true;
  const paused = () => reduced.matches || root.dataset.motion === 'off';
  const busy = () => body.classList.contains('is-analyzing');   // leave the machine to the model

  function frame(now) {
    raf = 0;
    if (document.hidden) return;
    const minGap = busy() ? 95 : isHome ? 0 : 30;
    if (now - last < minGap - 2) { raf = requestAnimationFrame(frame); return; }
    const raw = now - last, dt = Math.min(.1, raw / 1000); last = now;
    const still = paused();
    if (!still) time += dt;
    U.uTime.value = time;
    const k = still || first ? 1 : 1 - Math.exp(-dt * 3.2);
    blendTheme(first || still ? 1 : 1 - Math.exp(-dt * 2.6));
    U.uFlick.value = .9 + .07 * Math.sin(time * 9.1) + .06 * Math.sin(time * 14.7 + 1) + .05 * Math.sin(time * 3.3);

    shot += (readShot() - shot) * k;
    const i = Math.min(Math.floor(shot), shots.length - 1), j = Math.min(i + 1, shots.length - 1), f = shot - i;
    wantEye.lerpVectors(shots[i].p, shots[j].p, f); wantLook.lerpVectors(shots[i].t, shots[j].t, f);
    U.uHeat.value = isHome ? Math.max(0, 1 - Math.abs(shot - 2) * 1.9) : 0;
    U.uScan.value = isHome ? Math.max(0, 1 - Math.abs(shot - 1) * 1.7) : busy() ? 1 : 0;
    mouse.sx += (mouse.x - mouse.sx) * k * .6; mouse.sy += (mouse.y - mouse.sy) * k * .6;
    const amp = still ? 0 : 1;
    eye.copy(wantEye); look.copy(wantLook);
    if (W < H) { look.x += (FIRE.x - look.x) * .85; look.y -= 9; }     // portrait: centre the fire, above the copy
    eye.x += (mouse.sx * 4.5 + Math.sin(time * .11) * 2.4) * amp; eye.y += (-mouse.sy * 2 + Math.sin(time * .17) * .7) * amp;
    eye.y = Math.max(eye.y, heightAt(eye.x, eye.z) + 6);
    camera.position.copy(eye); camera.lookAt(look); camera.updateMatrixWorld();
    renderer.render(scene, camera);
    if (first) { first = false; root.classList.add('scene-ready'); }

    if (!still && !busy() && raw < 400) {
      acc += raw; cnt++;
      if (acc > 1100) {                                  // about once a second
        const avg = acc / cnt, goal = isHome ? 30 : 42; acc = cnt = 0;
        slow = avg > goal ? slow + 1 : 0;
        if ((slow >= 2 || avg > goal * 1.6) && warm++ > 0 && ratio > .45) {
          ratio = Math.max(.45, ratio * Math.max(.6, Math.sqrt(goal / avg))); slow = 0;
          try { sessionStorage.setItem('wildfire-ratio', ratio.toFixed(2)); } catch (_) {}
          resize();
        }
      }
    }
    if (!still) raf = requestAnimationFrame(frame);
  }
  function wake() { if (!raf) raf = requestAnimationFrame(frame); }
  addEventListener('resize', resize);
  addEventListener('scroll', wake, { passive: true });
  document.addEventListener('visibilitychange', () => { last = performance.now(); wake(); });
  document.addEventListener('motionchange', wake);
  reduced.addEventListener('change', wake);
  canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); root.classList.add('no-webgl'); });
  canvas.addEventListener('webglcontextrestored', () => { root.classList.remove('no-webgl'); wake(); });
  resize();
}
