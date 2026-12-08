import { Canvas, useFrame } from '@react-three/fiber';
import { useMemo, useRef, type RefObject } from 'react';
import * as THREE from 'three';

export type CoreMode = 'idle' | 'listening' | 'transcribing' | 'thinking' | 'speaking' | 'success' | 'error';

interface CoreProps {
  mode: CoreMode;
  color: string;
  /** Live audio analyser (microphone while listening, TTS while speaking). */
  analyserRef?: RefObject<AnalyserNode | null>;
  reduced?: boolean;
  onActivate?: () => void;
  activateLabel?: string;
}

const NOISE = /* glsl */ `
vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 permute(vec4 x){return mod289(((x*34.0)+1.0)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1.0/6.0,1.0/3.0);const vec4 D=vec4(0.0,0.5,1.0,2.0);
  vec3 i=floor(v+dot(v,C.yyy));vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz);vec3 l=1.0-g;vec3 i1=min(g.xyz,l.zxy);vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx;vec3 x2=x0-i2+C.yyy;vec3 x3=x0-D.yyy;i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
  float n_=0.142857142857;vec3 ns=n_*D.wyz-D.xzx;vec4 j=p-49.0*floor(p*ns.z*ns.z);
  vec4 x_=floor(j*ns.z);vec4 y_=floor(j-7.0*x_);vec4 x=x_*ns.x+ns.yyyy;vec4 y=y_*ns.x+ns.yyyy;vec4 h=1.0-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy);vec4 b1=vec4(x.zw,y.zw);vec4 s0=floor(b0)*2.0+1.0;vec4 s1=floor(b1)*2.0+1.0;vec4 sh=-step(h,vec4(0.0));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x);vec3 p1=vec3(a0.zw,h.y);vec3 p2=vec3(a1.xy,h.z);vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
  vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0);m=m*m;
  return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}`;

const coreVertex = /* glsl */ `
uniform float uTime; uniform float uEnergy; uniform float uLevel;
varying vec3 vNormal; varying vec3 vView; varying float vDisp;
${NOISE}
void main(){
  float n = snoise(normal * 1.6 + vec3(uTime * 0.35));
  float n2 = snoise(normal * 4.0 - vec3(uTime * 0.6));
  float disp = (n * 0.12 + n2 * 0.04) * (0.35 + uEnergy) + uLevel * 0.22 * (0.5 + 0.5 * n2);
  vDisp = disp;
  vec3 pos = position + normal * disp;
  vec4 mv = modelViewMatrix * vec4(pos, 1.0);
  vNormal = normalize(normalMatrix * normal);
  vView = normalize(-mv.xyz);
  gl_Position = projectionMatrix * mv;
}`;

const coreFragment = /* glsl */ `
uniform vec3 uColor; uniform vec3 uDeep; uniform float uEnergy;
varying vec3 vNormal; varying vec3 vView; varying float vDisp;
void main(){
  float fres = pow(1.0 - max(dot(vNormal, vView), 0.0), 2.2);
  vec3 base = mix(uDeep, uColor, 0.18 + vDisp * 2.2);
  vec3 col = base + uColor * fres * (1.1 + uEnergy * 0.8);
  gl_FragColor = vec4(col, 0.92);
}`;

function readLevel(analyser: AnalyserNode | null | undefined, buf: Uint8Array<ArrayBuffer>): number {
  if (!analyser) return 0;
  analyser.getByteTimeDomainData(buf);
  let sum = 0;
  for (let i = 0; i < buf.length; i++) {
    const v = (buf[i] - 128) / 128;
    sum += v * v;
  }
  return Math.min(1, Math.sqrt(sum / buf.length) * 4);
}

const ENERGY: Record<CoreMode, number> = {
  idle: 0.15, listening: 0.35, transcribing: 0.6, thinking: 0.85, speaking: 0.45, success: 0.3, error: 0.1,
};
const SPIN: Record<CoreMode, number> = {
  idle: 0.12, listening: 0.2, transcribing: 0.9, thinking: 0.7, speaking: 0.25, success: 0.18, error: 0.05,
};

function Core({ mode, color, analyserRef, reduced, onActivate }: CoreProps) {
  const group = useRef<THREE.Group>(null);
  const shell = useRef<THREE.LineSegments>(null);
  const ringA = useRef<THREE.Mesh>(null);
  const ringB = useRef<THREE.Mesh>(null);
  const points = useRef<THREE.Points>(null);
  const hovered = useRef(false);
  const level = useRef(0);
  const buf = useMemo(() => new Uint8Array(512), []);
  const target = useMemo(() => new THREE.Color(), []);

  const uniforms = useMemo(() => ({
    uTime: { value: 0 },
    uEnergy: { value: 0.2 },
    uLevel: { value: 0 },
    uColor: { value: new THREE.Color(color) },
    uDeep: { value: new THREE.Color('#0a1530') },
  }), []); // eslint-disable-line react-hooks/exhaustive-deps

  const shellGeo = useMemo(() => new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(1.55, 1)), []);
  const particleGeo = useMemo(() => {
    const count = reduced ? 350 : 1100;
    const pos = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      const r = 2.2 + Math.random() * 2.6;
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      pos.set([r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi) * 0.55, r * Math.sin(phi) * Math.sin(theta)], i * 3);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    return g;
  }, [reduced]);

  useFrame((state, dt) => {
    const t = state.clock.elapsedTime;
    const live = mode === 'listening' || mode === 'speaking' ? readLevel(analyserRef?.current, buf) : 0;
    level.current += (live - level.current) * Math.min(1, dt * 12);
    uniforms.uTime.value = t;
    uniforms.uEnergy.value += ((reduced ? 0.1 : ENERGY[mode]) + (hovered.current ? 0.15 : 0) - uniforms.uEnergy.value) * Math.min(1, dt * 2);
    uniforms.uLevel.value = level.current;
    target.set(color);
    uniforms.uColor.value.lerp(target, Math.min(1, dt * 3));

    const spin = SPIN[mode];
    if (group.current) {
      // Gentle parallax toward the pointer.
      group.current.rotation.y += (state.pointer.x * 0.35 - group.current.rotation.y) * dt * 1.5;
      group.current.rotation.x += (-state.pointer.y * 0.25 - group.current.rotation.x) * dt * 1.5;
      const s = 1 + level.current * 0.12 + (hovered.current ? 0.04 : 0);
      group.current.scale.lerp(new THREE.Vector3(s, s, s), Math.min(1, dt * 8));
    }
    if (shell.current) {
      shell.current.rotation.y += dt * spin * 0.6;
      shell.current.rotation.z += dt * spin * 0.2;
      (shell.current.material as THREE.LineBasicMaterial).color.copy(uniforms.uColor.value);
    }
    if (ringA.current) ringA.current.rotation.z += dt * spin;
    if (ringB.current) ringB.current.rotation.z -= dt * spin * 0.7;
    [ringA, ringB].forEach((r) => r.current && (r.current.material as THREE.MeshBasicMaterial).color.copy(uniforms.uColor.value));
    if (points.current) {
      points.current.rotation.y += dt * (0.02 + spin * 0.05);
      (points.current.material as THREE.PointsMaterial).color.copy(uniforms.uColor.value);
    }
  });

  return (
    <group ref={group}>
      <mesh
        onPointerOver={() => { hovered.current = true; if (onActivate) document.body.style.cursor = 'pointer'; }}
        onPointerOut={() => { hovered.current = false; document.body.style.cursor = ''; }}
        onClick={onActivate}
      >
        <icosahedronGeometry args={[1, reduced ? 12 : 48]} />
        <shaderMaterial vertexShader={coreVertex} fragmentShader={coreFragment} uniforms={uniforms} transparent />
      </mesh>
      <lineSegments ref={shell} geometry={shellGeo}>
        <lineBasicMaterial transparent opacity={0.22} />
      </lineSegments>
      <mesh ref={ringA} rotation={[Math.PI / 2.3, 0.2, 0]}>
        <torusGeometry args={[2.05, 0.006, 8, 160]} />
        <meshBasicMaterial transparent opacity={0.55} />
      </mesh>
      <mesh ref={ringB} rotation={[Math.PI / 1.8, -0.5, 0.4]}>
        <torusGeometry args={[2.4, 0.004, 8, 160]} />
        <meshBasicMaterial transparent opacity={0.3} />
      </mesh>
      <points ref={points} geometry={particleGeo}>
        <pointsMaterial size={0.025} sizeAttenuation transparent opacity={0.7} blending={THREE.AdditiveBlending} depthWrite={false} />
      </points>
    </group>
  );
}

export default function CoreScene(props: CoreProps) {
  return (
    <div className="relative h-full w-full" role={props.onActivate ? 'button' : 'img'}
      aria-label={props.activateLabel ?? `AI core, ${props.mode}`}
      tabIndex={props.onActivate ? 0 : undefined}
      onKeyDown={(e) => { if (props.onActivate && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); props.onActivate(); } }}
    >
      <Canvas
        dpr={[1, props.reduced ? 1.25 : 1.75]}
        camera={{ position: [0, 0, 6.2], fov: 42 }}
        gl={{ antialias: true, alpha: true, powerPreference: 'high-performance' }}
      >
        <Core {...props} />
      </Canvas>
    </div>
  );
}
