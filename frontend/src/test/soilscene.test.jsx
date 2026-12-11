// The storm scene's controls, with the 3D module replaced by a stand-in
// (jsdom cannot draw WebGL).

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SoilScene from "../components/SoilScene.jsx";

const scene = { setCrop: vi.fn(), setPaused: vi.fn(), dispose: vi.fn() };
const created = vi.fn();

vi.mock("../three/soilBlock.js", () => ({
  createSoilBlock: (host, options) => {
    created(options);
    return scene;
  },
}));

class FakeObserver {
  observe() {}
  disconnect() {}
}

function pretendBrowserCanDraw({ reducedMotion = false } = {}) {
  vi.stubGlobal("WebGLRenderingContext", function WebGLRenderingContext() {});
  vi.stubGlobal("ResizeObserver", FakeObserver);
  vi.stubGlobal("IntersectionObserver", FakeObserver);
  vi.stubGlobal("matchMedia", (query) => ({ matches: reducedMotion && query.includes("reduce") }));
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(640);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(420);
}

beforeEach(() => {
  window.localStorage.clear();
  created.mockClear();
  Object.values(scene).forEach((spy) => spy.mockClear());
});

afterEach(() => {
  window.localStorage.clear();
});

describe("storm scene controls", () => {
  it("offers a pause button, because the rain and wind never stop on their own", async () => {
    const user = userEvent.setup();
    pretendBrowserCanDraw();
    render(<SoilScene crop="rice" label="A block of soil in a storm" layout="hero" />);

    const button = await screen.findByRole("button", { name: "Pause weather" });
    expect(button).toHaveAttribute("aria-pressed", "false");
    expect(created).toHaveBeenCalledWith(
      expect.objectContaining({ crop: "rice", layout: "hero", reducedMotion: false }),
    );

    await user.click(button);
    expect(screen.getByRole("button", { name: "Play weather" })).toHaveAttribute("aria-pressed", "true");
    expect(scene.setPaused).toHaveBeenLastCalledWith(true);

    await user.click(screen.getByRole("button", { name: "Play weather" }));
    expect(scene.setPaused).toHaveBeenLastCalledWith(false);
    expect(screen.getByRole("button", { name: "Pause weather" })).toBeInTheDocument();
  });

  it("remembers a paused storm on the next page", async () => {
    const user = userEvent.setup();
    pretendBrowserCanDraw();
    const first = render(<SoilScene crop="rice" label="Storm" />);
    await user.click(await screen.findByRole("button", { name: "Pause weather" }));
    first.unmount();
    expect(scene.dispose).toHaveBeenCalledTimes(1);

    render(<SoilScene crop="maize" label="Storm" />);
    expect(await screen.findByRole("button", { name: "Play weather" })).toHaveAttribute("aria-pressed", "true");
    expect(scene.setPaused).toHaveBeenLastCalledWith(true);
  });

  it("can be paused from the keyboard", async () => {
    const user = userEvent.setup();
    pretendBrowserCanDraw();
    render(<SoilScene crop="rice" label="Storm" />);
    (await screen.findByRole("button", { name: "Pause weather" })).focus();
    await user.keyboard(" ");
    expect(scene.setPaused).toHaveBeenLastCalledWith(true);
  });

  it("gives a still picture, with no button, to visitors who ask for reduced motion", async () => {
    pretendBrowserCanDraw({ reducedMotion: true });
    render(<SoilScene crop="rice" label="Storm" />);
    await vi.waitFor(() => expect(created).toHaveBeenCalledWith(expect.objectContaining({ reducedMotion: true })));
    expect(screen.queryByRole("button", { name: /weather/i })).not.toBeInTheDocument();
  });

  it("passes crop changes on to the scene", async () => {
    pretendBrowserCanDraw();
    const view = render(<SoilScene crop="rice" label="Storm" />);
    await screen.findByRole("button", { name: "Pause weather" });
    view.rerender(<SoilScene crop="cotton" label="Storm" />);
    expect(scene.setCrop).toHaveBeenLastCalledWith("cotton");
  });

  it("lights the sky behind the canvas while lightning flashes", async () => {
    pretendBrowserCanDraw();
    const { container } = render(<SoilScene crop="rice" label="Storm" />);
    await screen.findByRole("button", { name: "Pause weather" });
    const { onFlash } = created.mock.calls[0][0];
    onFlash(true);
    expect(container.querySelector(".soil-scene")).toHaveClass("is-flash");
    onFlash(false);
    expect(container.querySelector(".soil-scene")).not.toHaveClass("is-flash");
    expect(container.querySelectorAll("[style]")).toHaveLength(0);
  });
});
