/**
 * Real 3D Automotive Showroom Showcase (Three.js + GLTFLoader + DRACOLoader + RoomEnvironment).
 * Loads local Ferrari 458 Italia GLB (/models/ferrari.glb, Three.js examples / vicent091036)
 * with local Draco decoders (/draco/gltf/), metallic clearcoat reflections, headlight beams,
 * neon underglow, expanding shockwave ring, and motion particles.
 */
import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { DRACOLoader } from 'three/examples/jsm/loaders/DRACOLoader.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';

interface HeroCarShowcase3DProps {
  onEntranceComplete?: () => void;
}

function canCreateWebGLContext(): boolean {
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
    return Boolean(gl);
  } catch {
    return false;
  }
}

export const HeroCarShowcase3D: React.FC<HeroCarShowcase3DProps> = ({
  onEntranceComplete,
}) => {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [webglAvailable, setWebglAvailable] = useState<boolean>(() => canCreateWebGLContext());
  const [modelLoaded, setModelLoaded] = useState<boolean>(false);
  const [loadFailed, setLoadFailed] = useState<boolean>(false);
  const [isPaused, setIsPaused] = useState<boolean>(false);
  const [reducedMotion, setReducedMotion] = useState<boolean>(() =>
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
  const [replayNonce, setReplayNonce] = useState<number>(0);

  const isPausedRef = useRef<boolean>(isPaused);
  isPausedRef.current = isPaused;
  const reducedMotionRef = useRef<boolean>(reducedMotion);
  reducedMotionRef.current = reducedMotion;
  const onEntranceCompleteRef = useRef(onEntranceComplete);
  onEntranceCompleteRef.current = onEntranceComplete;

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const handleChange = () => setReducedMotion(mq.matches);
    mq.addEventListener?.('change', handleChange);
    return () => mq.removeEventListener?.('change', handleChange);
  }, []);

  useEffect(() => {
    if (webglAvailable && !loadFailed) return;
    const t = window.setTimeout(() => {
      onEntranceCompleteRef.current?.();
    }, 1500);
    return () => window.clearTimeout(t);
  }, [webglAvailable, loadFailed]);

  useEffect(() => {
    const container = mountRef.current;
    if (!container || !webglAvailable) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: 'high-performance',
      });
    } catch {
      setWebglAvailable(false);
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    const initialW = container.clientWidth || 320;
    const initialH = container.clientHeight || 280;
    renderer.setSize(initialW, initialH, false);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.1;

    container.innerHTML = '';
    renderer.domElement.style.display = 'block';
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.maxWidth = '100%';
    renderer.domElement.style.height = '100%';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const pmremGenerator = new THREE.PMREMGenerator(renderer);
    const envTarget = pmremGenerator.fromScene(new RoomEnvironment(), 0.04);
    scene.environment = envTarget.texture;
    scene.environmentIntensity = 0.85;

    const camera = new THREE.PerspectiveCamera(38, initialW / initialH, 0.1, 100);
    camera.position.set(-5.8, 1.9, 6.4);

    // Showroom studio lighting
    const ambient = new THREE.AmbientLight(0xdbeafe, 0.55);
    scene.add(ambient);

    const keyLight = new THREE.DirectionalLight(0xffffff, 2.2);
    keyLight.position.set(5, 8, 6);
    keyLight.castShadow = true;
    keyLight.shadow.mapSize.width = 1024;
    keyLight.shadow.mapSize.height = 1024;
    scene.add(keyLight);

    const rimLight = new THREE.SpotLight(0xf43f5e, 20, 22, Math.PI / 4, 0.5);
    rimLight.position.set(-5.5, 4.2, -4.5);
    scene.add(rimLight);

    const fillLight = new THREE.PointLight(0x38bdf8, 10, 18);
    fillLight.position.set(4.5, 2.6, -3.5);
    scene.add(fillLight);

    // Showroom floor & illuminated runway
    const floor = new THREE.Mesh(
      new THREE.CircleGeometry(12, 64),
      new THREE.MeshStandardMaterial({
        color: 0x070b14,
        roughness: 0.34,
        metalness: 0.5,
      })
    );
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    scene.add(floor);

    const laneMat = new THREE.MeshBasicMaterial({
      color: 0xe11d48,
      transparent: true,
      opacity: 0.24,
    });
    [-1.45, 1.45].forEach((zLane) => {
      const lane = new THREE.Mesh(new THREE.PlaneGeometry(20, 0.05), laneMat);
      lane.rotation.x = -Math.PI / 2;
      lane.position.set(0, 0.008, zLane);
      scene.add(lane);
    });

    const ringMat = new THREE.MeshBasicMaterial({
      color: 0xf43f5e,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.78,
    });
    const ring = new THREE.Mesh(new THREE.RingGeometry(2.55, 2.7, 72), ringMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.012;
    scene.add(ring);

    const pulseRingMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.0,
    });
    const pulseRing = new THREE.Mesh(new THREE.RingGeometry(2.0, 2.14, 72), pulseRingMat);
    pulseRing.rotation.x = -Math.PI / 2;
    pulseRing.position.y = 0.015;
    scene.add(pulseRing);

    // Luminous showroom particles
    const particleCount = 150;
    const particlePositions = new Float32Array(particleCount * 3);
    const particleSeeds = new Float32Array(particleCount);
    for (let i = 0; i < particleCount; i++) {
      particlePositions[i * 3] = (Math.random() - 0.5) * 15;
      particlePositions[i * 3 + 1] = 0.15 + Math.random() * 2.9;
      particlePositions[i * 3 + 2] = (Math.random() - 0.5) * 11;
      particleSeeds[i] = Math.random() * Math.PI * 2;
    }
    const particleGeom = new THREE.BufferGeometry();
    particleGeom.setAttribute('position', new THREE.BufferAttribute(particlePositions, 3));
    const particleMat = new THREE.PointsMaterial({
      color: 0xfda4af,
      size: 0.065,
      transparent: true,
      opacity: 0.75,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const particles = new THREE.Points(particleGeom, particleMat);
    scene.add(particles);

    // Car Rig Group (faces +X so entrance glides cleanly left -> center)
    const carGroup = new THREE.Group();
    carGroup.visible = false;
    scene.add(carGroup);

    // Special Effects attached to Car Rig
    const beamMat = new THREE.MeshBasicMaterial({
      color: 0xfef08a,
      transparent: true,
      opacity: 0.14,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
    });
    const beamGeom = new THREE.ConeGeometry(0.68, 3.6, 24, 1, true);
    [-0.72, 0.72].forEach((zPos) => {
      const beam = new THREE.Mesh(beamGeom, beamMat);
      beam.rotation.z = Math.PI / 2;
      beam.position.set(3.85, 0.45, zPos);
      carGroup.add(beam);
    });

    const underglowMat = new THREE.MeshBasicMaterial({
      color: 0xf43f5e,
      transparent: true,
      opacity: 0.14,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const underglow = new THREE.Mesh(new THREE.RingGeometry(1.1, 2.15, 64), underglowMat);
    underglow.rotation.x = -Math.PI / 2;
    underglow.position.y = 0.025;
    carGroup.add(underglow);

    const trailMat = new THREE.MeshBasicMaterial({
      color: 0xfb7185,
      transparent: true,
      opacity: 0.0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const leftTrail = new THREE.Mesh(new THREE.BoxGeometry(3.0, 0.035, 0.07), trailMat);
    leftTrail.position.set(-3.7, 0.72, 0.76);
    const rightTrail = new THREE.Mesh(new THREE.BoxGeometry(3.0, 0.035, 0.07), trailMat);
    rightTrail.position.set(-3.7, 0.72, -0.76);
    carGroup.add(leftTrail, rightTrail);

    // Real Ferrari 458 Materials
    const bodyMaterial = new THREE.MeshPhysicalMaterial({
      color: 0xe11d48,
      metalness: 0.85,
      roughness: 0.22,
      clearcoat: 1.0,
      clearcoatRoughness: 0.04,
    });
    const detailsMaterial = new THREE.MeshStandardMaterial({
      color: 0xf1f5f9,
      metalness: 0.92,
      roughness: 0.2,
    });
    const glassMaterial = new THREE.MeshPhysicalMaterial({
      color: 0x111827,
      metalness: 0.2,
      roughness: 0.05,
      transmission: 0.72,
      transparent: true,
      opacity: 0.88,
    });

    const wheels: THREE.Object3D[] = [];
    let entranceStartMs: number | null = null;
    let isDisposed = false;

    const textureLoader = new THREE.TextureLoader();
    const aoShadowTex = textureLoader.load('/models/ferrari_ao.png');

    const dracoLoader = new DRACOLoader();
    dracoLoader.setDecoderPath('/draco/gltf/');

    const gltfLoader = new GLTFLoader();
    gltfLoader.setDRACOLoader(dracoLoader);

    gltfLoader.load(
      '/models/ferrari.glb',
      (gltf) => {
        if (isDisposed) return;
        const carModel = gltf.scene.children[0] || gltf.scene;
        // Align Ferrari (-Z forward) to +X axis inside carGroup
        carModel.rotation.y = -Math.PI / 2;

        const bodyMesh = carModel.getObjectByName('body') as THREE.Mesh | undefined;
        if (bodyMesh) bodyMesh.material = bodyMaterial;

        ['rim_fl', 'rim_fr', 'rim_rl', 'rim_rr', 'trim'].forEach((partName) => {
          const obj = carModel.getObjectByName(partName) as THREE.Mesh | undefined;
          if (obj) obj.material = detailsMaterial;
        });

        const glassMesh = carModel.getObjectByName('glass') as THREE.Mesh | undefined;
        if (glassMesh) glassMesh.material = glassMaterial;

        ['wheel_fl', 'wheel_fr', 'wheel_rl', 'wheel_rr'].forEach((wName) => {
          const wObj = carModel.getObjectByName(wName);
          if (wObj) wheels.push(wObj);
        });

        const aoMesh = new THREE.Mesh(
          new THREE.PlaneGeometry(0.655 * 4, 1.3 * 4),
          new THREE.MeshBasicMaterial({
            map: aoShadowTex,
            blending: THREE.MultiplyBlending,
            toneMapped: false,
            transparent: true,
            premultipliedAlpha: true,
          })
        );
        aoMesh.rotation.x = -Math.PI / 2;
        aoMesh.position.y = 0.018;
        aoMesh.renderOrder = 2;
        carModel.add(aoMesh);

        carGroup.add(carModel);
        carGroup.visible = true;
        entranceStartMs = performance.now();
        setModelLoaded(true);
      },
      undefined,
      () => {
        if (!isDisposed) {
          setLoadFailed(true);
        }
      }
    );

    const pointerOffset = { x: 0, y: 0 };
    const onPointerMove = (ev: PointerEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      pointerOffset.x = ((ev.clientX - rect.left) / rect.width - 0.5) * 0.65;
      pointerOffset.y = ((ev.clientY - rect.top) / rect.height - 0.5) * 0.25;
    };
    renderer.domElement.addEventListener('pointermove', onPointerMove);

    let inViewport = true;
    const observer =
      typeof IntersectionObserver !== 'undefined'
        ? new IntersectionObserver((entries) => {
            inViewport = entries.some((e) => e.isIntersecting);
          })
        : null;
    if (observer) observer.observe(container);

    const handleResize = () => {
      if (!container) return;
      const w = container.clientWidth || 320;
      const h = container.clientHeight || 280;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h, false);
    };
    window.addEventListener('resize', handleResize);
    const resizeObs =
      typeof ResizeObserver !== 'undefined'
        ? new ResizeObserver(() => handleResize())
        : null;
    if (resizeObs) resizeObs.observe(container);

    const entranceDurationSec = 2.4;
    let prevMs = performance.now();
    let turntableAngle = 0.48;
    let entranceSignaled = false;
    let rafId = 0;

    const renderFrame = (nowMs: number) => {
      rafId = window.requestAnimationFrame(renderFrame);
      const dt = Math.min((nowMs - prevMs) / 1000, 0.05);
      prevMs = nowMs;

      if (!inViewport || document.hidden) return;

      // Animate showroom particles continuously even while car decodes
      const idleSec = nowMs / 1000;
      const posAttr = particleGeom.getAttribute('position') as THREE.BufferAttribute;
      for (let i = 0; i < particleCount; i++) {
        const seed = particleSeeds[i];
        let px = posAttr.getX(i);
        const py = posAttr.getY(i) + Math.sin(idleSec * 2 + seed) * 0.0025;
        const speed = entranceStartMs !== null && (nowMs - entranceStartMs) / 1000 <= entranceDurationSec ? 4.8 : 0.35;
        px -= dt * speed;
        if (px < -7.5) px = 7.5;
        posAttr.setXY(i, px, py);
      }
      posAttr.needsUpdate = true;

      const aspectZoom = camera.aspect < 1.15 ? 1.15 / Math.max(camera.aspect, 0.68) : 1;

      if (entranceStartMs === null) {
        camera.position.set(-4.6 * aspectZoom, 1.85, 5.2 * aspectZoom);
        camera.lookAt(0, 0.5, 0);
        renderer.render(scene, camera);
        return;
      }

      if (reducedMotionRef.current) {
        carGroup.position.set(0, 0, 0);
        carGroup.rotation.y = 0.48;
        trailMat.opacity = 0;
        pulseRingMat.opacity = 0;
        camera.position.set(4.5 * aspectZoom, 1.75, 5.1 * aspectZoom);
        camera.lookAt(0, 0.5, 0);
        renderer.render(scene, camera);
        if (!entranceSignaled) {
          entranceSignaled = true;
          onEntranceCompleteRef.current?.();
        }
        return;
      }

      const elapsed = (nowMs - entranceStartMs) / 1000;
      if (elapsed <= entranceDurationSec) {
        const rawT = Math.min(elapsed / entranceDurationSec, 1);
        const ease = 1 - Math.pow(1 - rawT, 3);
        const currentX = -9.6 * (1 - ease);
        carGroup.position.x = currentX;
        carGroup.position.y = Math.sin(rawT * Math.PI) * 0.015;
        carGroup.rotation.y = -0.04 + ease * 0.52;
        for (const w of wheels) {
          w.rotation.x = currentX * 2.9;
        }

        rimLight.position.x = -5.5 + ease * 7.8;
        rimLight.intensity = 16 + Math.sin(rawT * Math.PI) * 14;
        beamMat.opacity = 0.14 + Math.sin(rawT * Math.PI) * 0.1;
        underglowMat.opacity = 0.22 + Math.sin(rawT * Math.PI * 3) * 0.08;
        trailMat.opacity = (1 - rawT) * 0.45;
        const pulseScale = 0.8 + rawT * 1.15;
        pulseRing.scale.set(pulseScale, pulseScale, 1);
        pulseRingMat.opacity = (1 - rawT) * 0.55;

        camera.position.set(
          (-5.2 + ease * 9.7) * aspectZoom + pointerOffset.x,
          1.95 - ease * 0.2 - pointerOffset.y,
          (6.2 - ease * 1.1) * aspectZoom
        );
        camera.lookAt(currentX * 0.25, 0.5, 0);
      } else {
        if (!entranceSignaled) {
          entranceSignaled = true;
          onEntranceCompleteRef.current?.();
        }
        carGroup.position.set(0, 0, 0);
        if (!isPausedRef.current) {
          turntableAngle += dt * 0.22;
        }
        carGroup.rotation.y = turntableAngle;
        trailMat.opacity = Math.max(0, trailMat.opacity - dt * 0.8);
        pulseRingMat.opacity = Math.max(0, pulseRingMat.opacity - dt * 0.6);
        underglowMat.opacity = 0.18 + Math.sin(elapsed * 2.4) * 0.05;
        ringMat.opacity = 0.55 + Math.sin(elapsed * 2.0) * 0.15;
        beamMat.opacity = 0.12 + Math.sin(elapsed * 1.5) * 0.03;

        camera.position.lerp(
          new THREE.Vector3(
            (4.5 + pointerOffset.x) * aspectZoom,
            1.75 - pointerOffset.y,
            5.1 * aspectZoom
          ),
          0.06
        );
        camera.lookAt(0, 0.5, 0);
      }

      renderer.render(scene, camera);
    };

    rafId = window.requestAnimationFrame(renderFrame);

    return () => {
      isDisposed = true;
      window.cancelAnimationFrame(rafId);
      window.removeEventListener('resize', handleResize);
      if (resizeObs) resizeObs.disconnect();
      renderer.domElement.removeEventListener('pointermove', onPointerMove);
      if (observer) observer.disconnect();
      dracoLoader.dispose();
      aoShadowTex.dispose();
      envTarget.dispose();
      pmremGenerator.dispose();
      scene.traverse((obj) => {
        if (obj instanceof THREE.Mesh || obj instanceof THREE.Points) {
          obj.geometry.dispose();
          if (Array.isArray(obj.material)) {
            obj.material.forEach((m) => m.dispose());
          } else {
            obj.material.dispose();
          }
        }
      });
      renderer.dispose();
      if (renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, [webglAvailable, replayNonce]);

  if (!webglAvailable || loadFailed) {
    return (
      <div className="hero-3d-fallback" role="region" aria-label="GoCars Showroom Preview">
        <div className="hero-fallback-badge">GoCars Studio Showroom</div>
        <div className="hero-fallback-title">Self-Drive • With Chauffeur • Driver Only</div>
        <p className="hero-fallback-sub">
          {loadFailed
            ? '3D vehicle asset could not be loaded cleanly. Fleet browsing and booking remain 100% active.'
            : 'WebGL acceleration is unavailable on this device. Instant fleet browsing and booking remain 100% active.'}
        </p>
      </div>
    );
  }

  return (
    <div className="hero-3d-stage hero-3d-stage--fullscreen" role="region" aria-label="Interactive 3D Car Entrance Showcase">
      <div
        ref={mountRef}
        className="hero-3d-canvas-host"
        data-testid="hero-3d-canvas"
      />
      {!modelLoaded && (
        <div
          style={{
            position: 'absolute',
            top: '50%',
            left: '50%',
            transform: 'translate(-50%, -50%)',
            zIndex: 10,
            color: '#fda4af',
            fontSize: '0.85rem',
            fontWeight: 600,
            letterSpacing: '0.04em',
            backgroundColor: 'rgba(15, 23, 42, 0.78)',
            padding: '0.45rem 0.9rem',
            borderRadius: '999px',
            border: '1px solid rgba(244, 63, 94, 0.35)',
          }}
        >
          Loading 3D Ferrari Showroom...
        </div>
      )}
      <div className="hero-3d-controls">
        {!reducedMotion && (
          <>
            <button
              type="button"
              className="hero-3d-ctrl-btn"
              onClick={() => setIsPaused((prev) => !prev)}
            >
              {isPaused ? 'Play Showcase' : 'Pause Showcase'}
            </button>
            <button
              type="button"
              className="hero-3d-ctrl-btn"
              onClick={() => {
                setIsPaused(false);
                setModelLoaded(false);
                setReplayNonce((n) => n + 1);
              }}
            >
              Replay Entrance
            </button>
          </>
        )}
      </div>
    </div>
  );
};

export default HeroCarShowcase3D;
