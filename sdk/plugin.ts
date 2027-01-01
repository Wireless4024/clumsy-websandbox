import type { Simulation } from "./websandbox.js";

export interface View {
  /** A fresh mount point for this run only. */
  view: HTMLElement;
  code: HTMLElement;
  /** Aborted on Stop and when execution ends. */
  signal: AbortSignal;
}

export type Renderer = (context: View & Pick<Simulation, "step">) => void | Promise<void>;

/** Register hooks from classic scripts listed in the book's additional-js. */
export interface BookHooks {
  /**
   * Wrap a fragment in whole lines or return nothing to compile it as written.
   * Use source and code.classList, not the page URL: the checker runs on the index page.
   */
  prepare?(fragment: { code: HTMLElement; source: string }): { prefix: string; suffix: string } | void;
  /** Acknowledge each chunk before the worker continues; do not wait for another step here. */
  onOutput?(context: View & { text: string }): void | Promise<void>;
  /** Unnamed simulations use the book's default renderer. */
  simulation?: Renderer;
  /** Keys are extra fence classes, e.g. gravity in rust,runnable,simulation,gravity. */
  renderers?: Record<string, Renderer>;
}

declare global {
  interface Window {
    websandbox?: BookHooks;
  }
}
