"use client";

import { OrbitControls } from "@react-three/drei";
import { Canvas, useThree } from "@react-three/fiber";
import { useLayoutEffect, useMemo } from "react";
import type { PerspectiveCamera } from "three";

import { VoxelBerg } from "@/components/voxel/VoxelBerg";
import { SHIP_LENGTH_M, type Footprint, type SizeClass } from "@/lib/iceberg-size";
import { useReducedMotion } from "@/lib/use-reduced-motion";
import { buildVoxelBerg, seedFromString } from "@/lib/voxel-berg";

// The scale reference: a large container ship, about 45 m wide, with roughly 30 m of hull and
// containers above the water and its bridge about 45 m up.
const SHIP_BEAM_M = 45;
const HULL_M = 14;
const STACKS_M = 16;
const BRIDGE_M = 31;

const SKY = "#eef2f7";
const SEA = "#2b4677";
const FOV_DEG = 35;

function Ship({ z }: { z: number }) {
  const deck = HULL_M;
  return (
    <group position={[0, 0, z]}>
      <mesh position={[0, HULL_M / 2, 0]} castShadow receiveShadow>
        <boxGeometry args={[SHIP_LENGTH_M, HULL_M, SHIP_BEAM_M]} />
        <meshStandardMaterial color="#e2622a" roughness={0.7} flatShading />
      </mesh>
      {/* Container stacks in four bays, leaving the bow and the bridge clear. */}
      {[-90, -30, 30, 90].map((x, bay) => (
        <mesh key={x} position={[x - 15, deck + STACKS_M / 2, 0]} castShadow receiveShadow>
          <boxGeometry args={[52, STACKS_M, SHIP_BEAM_M - 6]} />
          <meshStandardMaterial color={bay % 2 ? "#9aa9bd" : "#c9d2de"} roughness={0.8} flatShading />
        </mesh>
      ))}
      <mesh position={[124, deck + BRIDGE_M / 2, 0]} castShadow receiveShadow>
        <boxGeometry args={[16, BRIDGE_M, SHIP_BEAM_M]} />
        <meshStandardMaterial color="#f4f6fa" roughness={0.6} flatShading />
      </mesh>
    </group>
  );
}

/** Frames the berg and the ship once, fitting both across the canvas's narrower dimension. */
function Framing({ radius, target }: { radius: number; target: [number, number, number] }) {
  const camera = useThree((s) => s.camera) as PerspectiveCamera;
  const aspect = useThree((s) => s.size.width / s.size.height);

  useLayoutEffect(() => {
    const vertical = (FOV_DEG * Math.PI) / 180;
    const horizontal = 2 * Math.atan(Math.tan(vertical / 2) * aspect);
    const distance = (radius * 0.8) / Math.sin(Math.min(vertical, horizontal) / 2);
    const direction = [0.62, 0.42, 0.66];
    camera.position.set(
      target[0] + direction[0] * distance,
      target[1] + direction[1] * distance,
      target[2] + direction[2] * distance,
    );
    camera.near = distance / 50;
    camera.far = distance * 20;
    camera.lookAt(...target);
    camera.updateProjectionMatrix();
  }, [camera, aspect, radius, target]);

  return null;
}

export interface IcebergSizeCanvasProps {
  footprint: Footprint;
  sizeClass: SizeClass;
  seedKey: string;
}

export function IcebergSizeCanvas({ footprint, sizeClass, seedKey }: IcebergSizeCanvasProps) {
  const reducedMotion = useReducedMotion();
  const model = useMemo(
    () =>
      buildVoxelBerg({
        lengthM: footprint.lengthM,
        widthM: footprint.widthM,
        heightM: sizeClass.modelHeightM,
        seed: seedFromString(seedKey),
      }),
    [footprint, sizeClass, seedKey],
  );

  // The ship lies alongside, behind the berg as the camera first sees it.
  const { shipZ, target, radius } = useMemo(() => {
    const z = -(footprint.widthM / 2 + Math.max(40, footprint.widthM * 0.4) + SHIP_BEAM_M / 2);
    return {
      shipZ: z,
      target: [0, sizeClass.modelHeightM * 0.3, z / 2] as [number, number, number],
      radius: Math.max(footprint.lengthM, SHIP_LENGTH_M) / 2 + Math.abs(z) / 2,
    };
  }, [footprint, sizeClass]);
  const span = radius * 2;

  return (
    <div className="relative h-[min(340px,48vh)] w-full overflow-hidden rounded-lg bg-[#eef2f7]">
      <Canvas
        shadows
        dpr={[1, 1.75]}
        frameloop={reducedMotion ? "demand" : "always"}
        camera={{ fov: FOV_DEG }}
        gl={{ antialias: true }}
        fallback={
          <p className="flex h-full items-center justify-center px-6 text-center text-sm text-ink-light">
            The 3D view needs WebGL, which this browser has turned off.
          </p>
        }
        aria-label={`Illustrative 3D model of a ${sizeClass.name.toLowerCase()} beside a ${SHIP_LENGTH_M} m container ship`}
      >
        <color attach="background" args={[SKY]} />
        <fog attach="fog" args={[SKY, span * 1.6, span * 4.5]} />
        <hemisphereLight args={["#ffffff", SEA, 1.4]} />
        <directionalLight
          position={[-span * 0.6, span, span * 0.5]}
          intensity={2.2}
          castShadow
          shadow-mapSize={[1024, 1024]}
          shadow-camera-left={-span}
          shadow-camera-right={span}
          shadow-camera-top={span}
          shadow-camera-bottom={-span}
          shadow-camera-near={1}
          shadow-camera-far={span * 4}
          shadow-bias={-0.0005}
        />
        <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
          <planeGeometry args={[span * 14, span * 14]} />
          <meshStandardMaterial color={SEA} roughness={0.85} />
        </mesh>
        <VoxelBerg model={model} />
        <Ship z={shipZ} />
        <Framing radius={radius} target={target} />
        <OrbitControls
          target={target}
          enablePan={false}
          enableDamping
          autoRotate={!reducedMotion}
          autoRotateSpeed={0.5}
          minDistance={radius * 0.6}
          maxDistance={radius * 6}
          maxPolarAngle={Math.PI / 2 - 0.12}
        />
      </Canvas>
      <span className="pointer-events-none absolute left-3 top-3 rounded-full bg-white/90 px-2.5 py-1 text-xs font-medium text-ink">
        Illustrative
      </span>
    </div>
  );
}
