import { useEffect, useMemo, useRef, useState } from "react";
import { buildDanmakuPool } from "../danmaku.js";

function useLaneCount() {
  const [narrow, setNarrow] = useState(
    () => typeof window !== "undefined" && window.innerWidth <= 620
  );
  useEffect(() => {
    const onResize = () => setNarrow(window.innerWidth <= 620);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return narrow ? 3 : 4;
}

function useReducedMotion() {
  const [reduced, setReduced] = useState(() => {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return undefined;
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = (event) => setReduced(event.matches);
    if (media.addEventListener) media.addEventListener("change", onChange);
    else if (media.addListener) media.addListener(onChange);
    return () => {
      if (media.removeEventListener) media.removeEventListener("change", onChange);
      else if (media.removeListener) media.removeListener(onChange);
    };
  }, []);
  return reduced;
}

export default function DanmakuLayer({
  messages,
  paused = false,
  enabled = true,
  variant = "screen",
}) {
  const pool = useMemo(() => buildDanmakuPool(messages), [messages]);
  const lanes = useLaneCount();
  const reduced = useReducedMotion();
  const [items, setItems] = useState([]);
  const itemsRef = useRef([]);
  const poolRef = useRef(pool);
  const priorityRef = useRef([]);
  const cycleRef = useRef(0);
  const seenRef = useRef(new Set());
  const layerRef = useRef(null);
  const itemRefs = useRef(new Map());
  const instanceRef = useRef(1);

  useEffect(() => {
    itemsRef.current = items;
  }, [items]);

  useEffect(() => {
    poolRef.current = pool;
    const activeIds = new Set(pool.map((message) => message.id));
    const fresh = pool.filter((message) => !seenRef.current.has(message.id));
    seenRef.current = new Set(activeIds);
    if (fresh.length) {
      const newestFirst = [...fresh].sort((a, b) => b.id - a.id);
      priorityRef.current = [
        ...newestFirst,
        ...priorityRef.current.filter((message) => activeIds.has(message.id)),
      ];
    } else {
      priorityRef.current = priorityRef.current.filter((message) =>
        activeIds.has(message.id)
      );
    }
    setItems((previous) =>
      previous.filter((item) => activeIds.has(item.message.id))
    );
    if (pool.length) cycleRef.current %= pool.length;
    else cycleRef.current = 0;
  }, [pool]);

  useEffect(() => {
    if (enabled) return;
    setItems([]);
    priorityRef.current = [];
  }, [enabled]);

  const active = enabled && !reduced && pool.length > 0;

  const measureAndRelease = (itemId) => {
    const layer = layerRef.current;
    const element = itemRefs.current.get(itemId);
    if (!layer || !element) return;
    const containerWidth = layer.clientWidth || window.innerWidth;
    const width = element.getBoundingClientRect().width || 160;
    const speed = variant === "hero" ? 72 : 118;
    const distance = containerWidth + width;
    const duration = distance / speed;
    setItems((previous) =>
      previous.map((item) =>
        item.id === itemId
          ? { ...item, ready: true, distance, duration }
          : item
      )
    );
  };

  useEffect(() => {
    const pendingMeasure = items.filter((item) => !item.ready);
    if (!pendingMeasure.length) return undefined;
    const frame = requestAnimationFrame(() => {
      pendingMeasure.forEach((item) => measureAndRelease(item.id));
    });
    return () => cancelAnimationFrame(frame);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items]);

  useEffect(() => {
    if (!active || paused) return undefined;
    const speed = variant === "hero" ? 72 : 118;
    const gap = variant === "hero" ? 28 : 42;
    const pickMessage = () => {
      const inFlight = new Set(
        itemsRef.current.map((item) => item.message.id)
      );
      while (priorityRef.current.length) {
        const candidate = priorityRef.current.shift();
        if (candidate && !inFlight.has(candidate.id)) return candidate;
      }
      const list = poolRef.current;
      if (!list.length) return null;
      for (let step = 0; step < list.length; step += 1) {
        const index = cycleRef.current % list.length;
        cycleRef.current += 1;
        const candidate = list[index];
        if (!inFlight.has(candidate.id)) return candidate;
      }
      return null;
    };
    const tick = () => {
      const layer = layerRef.current;
      if (!layer || paused) return;
      const layerRect = layer.getBoundingClientRect();
      const busyLanes = new Set();
      for (const element of layer.querySelectorAll("[data-lane]")) {
        const rect = element.getBoundingClientRect();
        const lane = Number(element.dataset.lane);
        if (
          element.classList.contains("measuring") ||
          (rect.right > layerRect.right - gap && rect.left < layerRect.right)
        ) {
          busyLanes.add(lane);
        }
      }
      let lane = -1;
      for (let index = 0; index < lanes; index += 1) {
        if (!busyLanes.has(index)) {
          lane = index;
          break;
        }
      }
      if (lane < 0) return;
      const message = pickMessage();
      if (!message) return;
      const id = instanceRef.current++;
      const item = {
        id,
        message,
        lane,
        ready: false,
        distance: 0,
        duration: 0,
        speed,
      };
      itemsRef.current = [...itemsRef.current, item];
      setItems((previous) => [...previous, item]);
    };
    const timer = setInterval(tick, 380);
    return () => clearInterval(timer);
  }, [active, paused, lanes, variant]);

  const removeItem = (id) => {
    itemRefs.current.delete(id);
    setItems((previous) => previous.filter((item) => item.id !== id));
  };

  if (!enabled || reduced || !pool.length) return null;

  return (
    <div
      ref={layerRef}
      className={`danmaku-layer danmaku-${variant} ${paused ? "paused" : ""}`}
      style={{ "--danmaku-lanes": lanes }}
      aria-hidden="true"
    >
      {items.map((item) => (
        <div
          key={item.id}
          data-lane={item.lane}
          ref={(node) => {
            if (node) itemRefs.current.set(item.id, node);
          }}
          className={`danmaku-item ${item.ready ? "ready" : "measuring"} ${
            paused ? "paused" : ""
          }`}
          style={{
            "--lane": item.lane,
            "--distance": `${item.distance}px`,
            "--duration": `${item.duration}s`,
          }}
          onAnimationEnd={() => removeItem(item.id)}
        >
          <span className="danmaku-nick">
            {(item.message.author_label || "guest") + " "}
          </span>
          <span className="danmaku-body">{item.message.body}</span>
        </div>
      ))}
    </div>
  );
}
