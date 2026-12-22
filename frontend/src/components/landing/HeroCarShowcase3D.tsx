import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';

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

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const handleChange = () => setReducedMotion(mq.matches);
    mq.addEventListener?.('change', handleChange);
    return () => mq.removeEventListener?.('change', handleChange);
  }, []);

  useEffect(() => {
    const container = mountRef.current;
    if (!container || !webglAvailable) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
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
    renderer.toneMappingExposure = 1.15;

    container.innerHTML = '';
    renderer.domElement.style.display = 'block';
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.maxWidth = '100%';
    renderer.domElement.style.height = '100%';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();

    const width = initialW;
    const height = initialH;
    const camera = new THREE.PerspectiveCamera(38, width / height, 0.1, 100);
    camera.position.set(-5.8, 2.0, 6.4);

    // Showroom Lighting
    const ambient = new THREE.AmbientLight(0xdbeafe, 0.65);
    scene.add(ambient);

    const keyLight = new THREE.DirectionalLight(0xffffff, 2.4);
    keyLight.position.set(5, 8, 6);
    keyLight.castShadow = true;
    keyLight.shadow.mapSize.width = 1024;
    keyLight.shadow.mapSize.height = 1024;
    keyLight.shadow.camera.near = 1;
    keyLight.shadow.camera.far = 25;
    keyLight.shadow.camera.left = -5;
    keyLight.shadow.camera.right = 5;
    keyLight.shadow.camera.top = 5;
    keyLight.shadow.camera.bottom = -5;
    scene.add(keyLight);

    const rimLight = new THREE.SpotLight(0xf43f5e, 18, 20, Math.PI / 4, 0.5);
    rimLight.position.set(-5.5, 4.0, -4.5);
    scene.add(rimLight);

    const fillLight = new THREE.PointLight(0x38bdf8, 8, 16);
    fillLight.position.set(4.5, 2.5, -3.5);
    scene.add(fillLight);

    // Showroom floor & illuminated ring
    const floorGeom = new THREE.CircleGeometry(7.2, 64);
    const floorMat = new THREE.MeshStandardMaterial({
      color: 0x0b1220,
      roughness: 0.42,
      metalness: 0.35,
    });
    const floor = new THREE.Mesh(floorGeom, floorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    scene.add(floor);

    const ringGeom = new THREE.RingGeometry(2.35, 2.48, 64);
    const ringMat = new THREE.MeshBasicMaterial({
      color: 0xf43f5e,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.65,
    });
    const ring = new THREE.Mesh(ringGeom, ringMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.01;
    scene.add(ring);

    // Sculpted 3D Luxury Sports Sedan Group
    const carGroup = new THREE.Group();
    scene.add(carGroup);

    const paintMat = new THREE.MeshPhysicalMaterial({
      color: 0xe11d48,
      metalness: 0.65,
      roughness: 0.22,
      clearcoat: 1.0,
      clearcoatRoughness: 0.08,
    });
    const trimMat = new THREE.MeshStandardMaterial({
      color: 0x111827,
      metalness: 0.75,
      roughness: 0.3,
    });
    const chromeMat = new THREE.MeshStandardMaterial({
      color: 0xe2e8f0,
      metalness: 0.92,
      roughness: 0.12,
    });
    const glassMat = new THREE.MeshPhysicalMaterial({
      color: 0x0f172a,
      metalness: 0.1,
      roughness: 0.05,
      transmission: 0.35,
      transparent: true,
      opacity: 0.88,
    });
    const headlightMat = new THREE.MeshBasicMaterial({ color: 0xfef9c3 });
    const taillightMat = new THREE.MeshBasicMaterial({ color: 0xff2e4c });

    // Lower Aero Chassis
    const chassis = new THREE.Mesh(new THREE.BoxGeometry(4.1, 0.48, 1.82), paintMat);
    chassis.position.set(0, 0.56, 0);
    chassis.castShadow = true;
    carGroup.add(chassis);

    // Front sloped hood & grille assembly
    const hood = new THREE.Mesh(new THREE.BoxGeometry(1.45, 0.22, 1.72), paintMat);
    hood.position.set(1.22, 0.82, 0);
    hood.rotation.z = -0.09;
    hood.castShadow = true;
    carGroup.add(hood);

    const grille = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.26, 1.15), trimMat);
    grille.position.set(2.04, 0.54, 0);
    carGroup.add(grille);

    const frontSplitter = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.07, 1.86), trimMat);
    frontSplitter.position.set(1.98, 0.32, 0);
    carGroup.add(frontSplitter);

    // Fastback Cabin & Panoramic Glasshouse
    const cabin = new THREE.Mesh(new THREE.BoxGeometry(2.05, 0.54, 1.54), glassMat);
    cabin.position.set(-0.22, 1.04, 0);
    cabin.castShadow = true;
    carGroup.add(cabin);

    const roof = new THREE.Mesh(new THREE.BoxGeometry(1.52, 0.08, 1.46), paintMat);
    roof.position.set(-0.24, 1.32, 0);
    roof.castShadow = true;
    carGroup.add(roof);

    // Rear Deck & Lip Spoiler
    const rearDeck = new THREE.Mesh(new THREE.BoxGeometry(0.86, 0.24, 1.74), paintMat);
    rearDeck.position.set(-1.55, 0.84, 0);
    rearDeck.rotation.z = 0.06;
    rearDeck.castShadow = true;
    carGroup.add(rearDeck);

    const spoiler = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.05, 1.62), trimMat);
    spoiler.position.set(-1.95, 0.99, 0);
    carGroup.add(spoiler);

    // LED Headlights & Taillight Bar
    [-0.64, 0.64].forEach((zPos) => {
      const lamp = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.1, 0.38), headlightMat);
      lamp.position.set(2.02, 0.68, zPos);
      carGroup.add(lamp);

      const mirror = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.09, 0.22), trimMat);
      mirror.position.set(0.58, 0.94, zPos * 1.48);
      carGroup.add(mirror);
    });

    const tailBar = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.08, 1.58), taillightMat);
    tailBar.position.set(-2.05, 0.72, 0);
    carGroup.add(tailBar);

    // 4 Rotating Alloy Wheels
    const wheelRadius = 0.36;
    const wheels: THREE.Group[] = [];
    const tireMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.85, metalness: 0.1 });
    const tireGeom = new THREE.CylinderGeometry(wheelRadius, wheelRadius, 0.26, 28);
    const rimGeom = new THREE.CylinderGeometry(0.24, 0.24, 0.27, 16);
    const spokeGeom = new THREE.BoxGeometry(0.42, 0.04, 0.28);

    const wheelCoords: [number, number, number][] = [
      [1.26, wheelRadius, 0.9],
      [1.26, wheelRadius, -0.9],
      [-1.24, wheelRadius, 0.9],
      [-1.24, wheelRadius, -0.9],
    ];
    for (const [wx, wy, wz] of wheelCoords) {
      const wGroup = new THREE.Group();
      wGroup.position.set(wx, wy, wz);
      const tire = new THREE.Mesh(tireGeom, tireMat);
      tire.rotation.x = Math.PI / 2;
      tire.castShadow = true;
      wGroup.add(tire);

      const rim = new THREE.Mesh(rimGeom, chromeMat);
      rim.rotation.x = Math.PI / 2;
      wGroup.add(rim);

      const s1 = new THREE.Mesh(spokeGeom, trimMat);
      const s2 = new THREE.Mesh(spokeGeom, trimMat);
      s2.rotation.z = Math.PI / 2;
      wGroup.add(s1, s2);

      carGroup.add(wGroup);
      wheels.push(wGroup);
    }

    // Track pointer offset softly for interactive depth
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

    const entranceDurationSec = 2.3;
    const startMs = performance.now();
    let prevMs = startMs;
    let turntableAngle = 0.42;
    let entranceSignaled = false;
    let rafId = 0;

    const renderFrame = (nowMs: number) => {
      rafId = window.requestAnimationFrame(renderFrame);
      const dt = Math.min((nowMs - prevMs) / 1000, 0.05);
      prevMs = nowMs;

      if (!inViewport || document.hidden) return;

      if (reducedMotionRef.current) {
        carGroup.position.set(0, 0, 0);
        carGroup.rotation.y = 0.42;
        camera.position.set(4.5, 1.75, 4.9);
        camera.lookAt(0, 0.65, 0);
        renderer.render(scene, camera);
        if (!entranceSignaled) {
          entranceSignaled = true;
          onEntranceComplete?.();
        }
        return;
      }

      const elapsed = (nowMs - startMs) / 1000;
      if (elapsed <= entranceDurationSec) {
        const rawT = Math.min(elapsed / entranceDurationSec, 1);
        const ease = 1 - Math.pow(1 - rawT, 3);
        const currentX = -8.2 * (1 - ease);
        carGroup.position.x = currentX;
        carGroup.position.y = Math.sin(rawT * Math.PI) * 0.02;
        carGroup.rotation.y = -0.05 + ease * 0.47;
        for (const w of wheels) {
          w.rotation.z = -currentX / wheelRadius;
        }
        // Smooth camera sweep from tracking shot to 3/4 spotlight pose
        camera.position.set(
          -5.2 + ease * 9.7 + pointerOffset.x,
          2.0 - ease * 0.25 - pointerOffset.y,
          6.2 - ease * 1.3
        );
        camera.lookAt(currentX * 0.25, 0.68, 0);
      } else {
        if (!entranceSignaled) {
          entranceSignaled = true;
          onEntranceComplete?.();
        }
        carGroup.position.set(0, 0, 0);
        if (!isPausedRef.current) {
          turntableAngle += dt * 0.22;
        }
        carGroup.rotation.y = turntableAngle;
        camera.position.lerp(
          new THREE.Vector3(4.5 + pointerOffset.x, 1.75 - pointerOffset.y, 4.9),
          0.06
        );
        camera.lookAt(0, 0.65, 0);
      }

      renderer.render(scene, camera);
    };

    rafId = window.requestAnimationFrame(renderFrame);

    return () => {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener('resize', handleResize);
      if (resizeObs) resizeObs.disconnect();
      renderer.domElement.removeEventListener('pointermove', onPointerMove);
      if (observer) observer.disconnect();
      scene.traverse((obj) => {
        if (obj instanceof THREE.Mesh) {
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
  }, [webglAvailable, replayNonce, onEntranceComplete]);

  if (!webglAvailable) {
    return (
      <div className="hero-3d-fallback" role="region" aria-label="GoCars Showroom Preview">
        <div className="hero-fallback-badge">GoCars Studio Showroom</div>
        <div className="hero-fallback-title">Self-Drive • With Chauffeur • Driver Only</div>
        <p className="hero-fallback-sub">
          WebGL acceleration is unavailable on this device. Instant fleet browsing and booking remain 100% active.
        </p>
      </div>
    );
  }

  return (
    <div className="hero-3d-stage" role="region" aria-label="Interactive 3D Car Entrance Showcase">
      <div
        ref={mountRef}
        className="hero-3d-canvas-host"
        data-testid="hero-3d-canvas"
      />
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
