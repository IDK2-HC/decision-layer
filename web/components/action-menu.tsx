"use client";

import { type ReactNode, useId, useRef } from "react";
import { Ellipsis } from "lucide-react";
import styles from "./action-menu.module.css";

export function ActionMenu({ label, children }: { label: string; children: (close: () => void) => ReactNode }) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  function close() {
    panel.current?.hidePopover();
    trigger.current?.focus({ preventScroll: true });
  }

  return <>
    <button ref={trigger} type="button" className={styles.trigger} title={label} aria-label={label} popoverTarget={id}>
      <Ellipsis size={18} aria-hidden="true" />
    </button>
    <div ref={panel} id={id} role="group" aria-label={label} popover="auto" className={styles.panel}>
      {children(close)}
    </div>
  </>;
}
