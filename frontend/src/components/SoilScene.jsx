import { useEffect, useRef, useState } from "react";
import { Icon } from "./ui.jsx";

const PAUSE_KEY = "agricloud.weather-paused";

/** True when the browser can draw WebGL at all (false in old browsers and in tests). */
function canDraw3d() {
  return (
    typeof window !== "undefined" &&
    typeof window.WebGLRenderingContext !== "undefined" &&
    typeof window.ResizeObserver !== "undefined" &&
    typeof window.IntersectionObserver !== "undefined"
  );
}

function prefersReducedMotion() {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** The visitor's choice to pause the weather is remembered across pages. */
function readPaused() {
  try {
    return window.localStorage.getItem(PAUSE_KEY) === "1";
  } catch {
    return false; // storage blocked: just start playing
  }
}

function writePaused(paused) {
  try {
    if (paused) window.localStorage.setItem(PAUSE_KEY, "1");
    else window.localStorage.removeItem(PAUSE_KEY);
  } catch {
    // nothing to do: the choice still applies to this page
  }
}

/**
 * The 3D block of soil in a storm, with a crop growing on it.
 *
 * three.js is fetched only when this component is actually shown, so pages
 * without it pay nothing, and a hidden stage (small phones) never starts it.
 * Where WebGL is unavailable the stage falls back to a flat drawing made in
 * CSS, and the page works the same.
 *
 * The rain and wind never stop on their own, so a button pauses them; visitors
 * who ask their system for reduced motion get a still picture from the start.
 */
export default function SoilScene({ crop = "rice", label, className = "", layout = "panel" }) {
  const stageRef = useRef(null);
  const wrapRef = useRef(null);
  const sceneRef = useRef(null);
  const cropRef = useRef(crop);
  const [state, setState] = useState("loading");
  const [paused, setPaused] = useState(readPaused);
  const [still] = useState(() => typeof window !== "undefined" && prefersReducedMotion());
  useEffect(() => {
    cropRef.current = crop;
  }, [crop]);

  useEffect(() => {
    const host = stageRef.current;
    if (!host || !canDraw3d()) {
      setState("flat");
      return undefined;
    }

    let cancelled = false;
    let starting = false;

    const start = () => {
      if (starting || sceneRef.current || !host.clientWidth || !host.clientHeight) return;
      starting = true;
      import("../three/soilBlock.js")
        .then(({ createSoilBlock }) => {
          if (cancelled) return;
          sceneRef.current = createSoilBlock(host, {
            crop: cropRef.current,
            reducedMotion: still,
            layout,
            // Lightning also brightens the sky behind the canvas, through a class.
            onFlash: (active) => wrapRef.current?.classList.toggle("is-flash", active),
          });
          setState("ready");
        })
        .catch(() => {
          // No WebGL context, or the script could not be fetched.
          if (!cancelled) setState("flat");
        });
    };

    // A stage that is not displayed has no size; wait until it has one.
    const watcher = new window.ResizeObserver(start);
    watcher.observe(host);
    start();

    return () => {
      cancelled = true;
      watcher.disconnect();
      sceneRef.current?.dispose();
      sceneRef.current = null;
    };
  }, [layout, still]);

  useEffect(() => {
    sceneRef.current?.setCrop(crop);
  }, [crop, state]);

  useEffect(() => {
    sceneRef.current?.setPaused(paused);
  }, [paused, state]);

  const toggle = () => {
    setPaused((current) => {
      writePaused(!current);
      return !current;
    });
  };

  return (
    <div ref={wrapRef} className={`soil-scene soil-scene--${state}${className ? ` ${className}` : ""}`}>
      <div ref={stageRef} className="soil-scene__stage" role="img" aria-label={label} />
      {state === "ready" && !still ? (
        <button className="soil-scene__pause" type="button" aria-pressed={paused} onClick={toggle}>
          <Icon name={paused ? "play" : "pause"} />
          <span>{paused ? "Play weather" : "Pause weather"}</span>
        </button>
      ) : null}
    </div>
  );
}
