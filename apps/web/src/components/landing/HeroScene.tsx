"use client";

import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useLayoutEffect, useMemo, useRef } from "react";
import type { Group, PerspectiveCamera } from "three";

import { VoxelBerg } from "@/components/voxel/VoxelBerg";
import { useReducedMotion } from "@/lib/use-reduced-motion";
import { buildVoxelBerg } from "@/lib/voxel-berg";

const SKY = "#e9eef5";
const SEA = "#2b4677";

// A decorative scene: a few bergs on open water, drawn with the same blocks as the size view.
const BERGS = [
  { lengthM: 260, widthM: 150, heightM: 92, seed: 11, at: [0, 0, 0] },
  { lengthM: 90, widthM: 52, heightM: 30, seed: 7, at: [-240, 0, 150] },
  { lengthM: 46, widthM: 30, heightM: 13, seed: 3, at: [190, 0, 170] },
  { lengthM: 120, widthM: 64, heightM: 38, seed: 23, at: [330, 0, -260] },
  { lengthM: 36, widthM: 22, heightM: 9, seed: 5, at: [-120, 0, 290] },
] as const;


/** Keeps the main berg in frame on a wide desktop band and a tall phone screen alike. */
function Framing() {
  const camera = useThree((s) => s.camera) as PerspectiveCamera;
  const aspect = useThree((s) => s.size.width / s.size.height);
  useLayoutEffect(() => {
    const distance = aspect < 1 ? 900 : 640;
    camera.position.set(distance * 0.82, distance * 0.2, distance * 0.62);
    camera.lookAt(0, 70, 0);
    camera.updateProjectionMatrix();
  }, [camera, aspect]);
  return null;
}

function Bergs({ turning }: { turning: boolean }) {
  const group = useRef<Group>(null);
  const models = useMemo(
    () => BERGS.map((b) => ({ model: buildVoxelBerg(b), at: [...b.at] as [number, number, number] })),
    [],
  );
  useFrame((_, delta) => {
    if (turning && group.current) group.current.rotation.y += delta * 0.03;
  });
  return (
    <group ref={group}>
      {models.map(({ model, at }, i) => (
        <VoxelBerg key={i} model={model} position={at} />
      ))}
    </group>
  );
}

export default function HeroScene() {
  const reducedMotion = useReducedMotion();
  return (
    <Canvas
      shadows
      dpr={[1, 1.5]}
      frameloop={reducedMotion ? "demand" : "always"}
      camera={{ fov: 30, near: 10, far: 6000 }}
      gl={{ antialias: true }}
      aria-hidden="true"
    >
      <color attach="background" args={[SKY]} />
      <fog attach="fog" args={[SKY, 900, 2600]} />
      <hemisphereLight args={["#ffffff", SEA, 1.4]} />
      <directionalLight
        position={[-500, 700, 300]}
        intensity={2.2}
        castShadow
        shadow-mapSize={[1024, 1024]}
        shadow-camera-left={-600}
        shadow-camera-right={600}
        shadow-camera-top={600}
        shadow-camera-bottom={-600}
        shadow-camera-far={2400}
        shadow-bias={-0.0005}
      />
      <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <planeGeometry args={[12000, 12000]} />
        <meshStandardMaterial color={SEA} roughness={0.85} />
      </mesh>
      <Bergs turning={!reducedMotion} />
      <Framing />
    </Canvas>
  );
}
