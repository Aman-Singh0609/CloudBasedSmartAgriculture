// The 3D soil scene, the example readout, the account-page layout and the
// climate lookup.

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { CONFIG, RESULT, SIGNED_IN, fail, mockApi, ok, renderApp } from "./helpers.jsx";

const CLIMATE_CONFIG = { ...CONFIG, climate_enabled: true };
const CLIMATE = {
  location: "Pune, Maharashtra, India",
  temperature: 25.8,
  humidity: 78.4,
  rainfall: 96.2,
  annual_rainfall: 1154,
  period: "June to September",
  years: "2023–2025",
  start_month: 6,
  provider: "open-meteo",
  source: "climate_api",
};

describe("soil scene", () => {
  it("is described in words and degrades to a flat drawing where 3D is unavailable", async () => {
    mockApi();
    const { container } = renderApp("/");
    const scene = await screen.findByRole("img", { name: /block of soil.*young rice plants/i });
    // jsdom has no WebGL, exactly like an old browser: no canvas, no script error.
    expect(scene.parentElement).toHaveClass("soil-scene--flat");
    expect(container.querySelector("canvas")).toBeNull();
    // Nothing is moving, so there is nothing to pause.
    expect(screen.queryByRole("button", { name: /pause weather/i })).not.toBeInTheDocument();
    expect(scene).toHaveAccessibleName(/storm passes over.*lightning/i);
  });

  it("uses no inline styles, so the strict content security policy holds", async () => {
    mockApi();
    const { container } = renderApp("/");
    await screen.findByRole("heading", { level: 1 });
    expect(container.querySelectorAll("[style]")).toHaveLength(0);
  });
});

describe("example readout on the landing page", () => {
  it("starts with rice and shows the readings behind the result", async () => {
    mockApi();
    renderApp("/");
    await screen.findByRole("heading", { level: 1, name: /what should this soil grow/i });
    const group = screen.getByRole("group", { name: /show an example for/i });
    expect(within(group).getByRole("button", { name: "Rice" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("94%")).toBeInTheDocument();
    expect(screen.getByText("233 mm")).toBeInTheDocument();
    // abbreviations on screen, full names for screen readers
    expect(screen.getByText("Nitrogen")).toHaveClass("visually-hidden");
    expect(screen.getByText(/also considered: jute, 5%/i)).toBeInTheDocument();
  });

  it("switches crop, readings and the scene description together", async () => {
    const user = userEvent.setup();
    mockApi();
    renderApp("/");
    await screen.findByRole("heading", { level: 1 });
    await user.click(screen.getByRole("button", { name: "Cotton" }));
    expect(screen.getByRole("button", { name: "Cotton" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Rice" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText("97%")).toBeInTheDocument();
    expect(screen.getByText("117")).toBeInTheDocument();
    expect(screen.queryByText("233 mm")).not.toBeInTheDocument();
    expect(screen.getByRole("img", { name: /young cotton plants/i })).toBeInTheDocument();
  });

  it("can be operated from the keyboard", async () => {
    const user = userEvent.setup();
    mockApi();
    renderApp("/");
    await screen.findByRole("heading", { level: 1 });
    screen.getByRole("button", { name: "Maize" }).focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("button", { name: "Maize" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("96%")).toBeInTheDocument();
  });
});

describe("account pages", () => {
  it.each([
    ["/login", /log in/i, /saved analyses and soil trends/i],
    ["/signup", /create your account/i, /from one season to the next/i],
  ])("%s shows the form beside the soil scene", async (path, heading, note) => {
    mockApi();
    renderApp(path);
    expect(await screen.findByRole("heading", { level: 1, name: heading })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /block of soil/i })).toBeInTheDocument();
    expect(screen.getByText(note)).toBeInTheDocument();
  });
});

describe("climate lookup", () => {
  it("fills all three climate readings and labels where they came from", async () => {
    const user = userEvent.setup();
    const calls = mockApi({ ...SIGNED_IN, "GET /api/config": ok(CLIMATE_CONFIG), "GET /api/climate": ok(CLIMATE) });
    renderApp("/advisor");
    await user.type(await screen.findByLabelText(/fill in from climate records/i), "Pune");
    await user.selectOptions(screen.getByLabelText(/growing season/i), "Sowing in June");
    await user.click(screen.getByRole("button", { name: /look up climate/i }));

    await waitFor(() => expect(screen.getByLabelText(/^Temperature/)).toHaveValue("25.8"));
    expect(screen.getByLabelText(/^Humidity/)).toHaveValue("78.4");
    expect(screen.getByLabelText(/^Rainfall/)).toHaveValue("96.2");
    expect(screen.getAllByText("Climate average: Pune, Maharashtra, India")).toHaveLength(3);
    expect(screen.getByRole("status")).toHaveTextContent(/june to september.*1154 mm a year ÷ 12.*2023–2025/i);
    expect(calls.some((call) => call.path === "/api/climate?city=Pune&start_month=6")).toBe(true);
    expect(screen.getByText(/open-meteo\.com/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/^Rainfall/), "9");
    expect(screen.getByText("Edited by you")).toBeInTheDocument();
    expect(screen.getAllByText("Climate average: Pune, Maharashtra, India")).toHaveLength(2);
  });

  it("asks for the whole year unless a sowing month is chosen, and Enter does not submit the form", async () => {
    const user = userEvent.setup();
    const calls = mockApi({
      ...SIGNED_IN,
      "GET /api/config": ok(CLIMATE_CONFIG),
      "GET /api/climate": ok({ ...CLIMATE, period: "Whole year", start_month: null }),
    });
    renderApp("/advisor");
    await user.type(await screen.findByLabelText(/fill in from climate records/i), "Pune{Enter}");
    await waitFor(() => expect(screen.getByLabelText(/^Rainfall/)).toHaveValue("96.2"));
    expect(calls.some((call) => call.path === "/api/climate?city=Pune")).toBe(true);
    expect(calls.some((call) => call.method === "POST")).toBe(false);
    expect(screen.getByRole("status")).toHaveTextContent(/for the whole year/i);
  });

  it("explains the rainfall scale", async () => {
    mockApi({ ...SIGNED_IN, "GET /api/config": ok(CLIMATE_CONFIG) });
    renderApp("/advisor");
    expect(await screen.findByText(/yearly total divided\s+by 12/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/look up current weather/i)).not.toBeInTheDocument();
  });

  it("keeps manual entry available when the lookup fails", async () => {
    const user = userEvent.setup();
    mockApi({
      ...SIGNED_IN,
      "GET /api/config": ok(CLIMATE_CONFIG),
      "GET /api/climate": fail(
        503,
        "CLIMATE_UNAVAILABLE",
        "The climate service is not available right now. Please enter the climate values yourself.",
      ),
    });
    renderApp("/advisor");
    await user.type(await screen.findByLabelText(/fill in from climate records/i), "Pune");
    await user.click(screen.getByRole("button", { name: /look up climate/i }));
    expect(await screen.findByText(/climate service is not available right now/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Temperature/)).toHaveValue("");
    expect(screen.getByRole("button", { name: /look up climate/i })).toBeEnabled();
  });

  it("will not look up an empty place name", async () => {
    const user = userEvent.setup();
    const calls = mockApi({ ...SIGNED_IN, "GET /api/config": ok(CLIMATE_CONFIG) });
    renderApp("/advisor");
    await user.click(await screen.findByRole("button", { name: /look up climate/i }));
    expect(screen.getByText(/enter a town or city name first/i)).toBeInTheDocument();
    expect(calls.some((call) => call.path.startsWith("/api/climate"))).toBe(false);
  });
});

describe("result page with climate averages", () => {
  it("says the climate readings are averages, not a snapshot", async () => {
    mockApi({
      ...SIGNED_IN,
      [`GET /api/predictions/${RESULT.id}`]: ok({
        ...RESULT,
        input_sources: {
          ...RESULT.input_sources,
          temperature: "climate_api",
          humidity: "climate_api",
          rainfall: "climate_api",
        },
        weather: {
          location: "Pune, Maharashtra, India",
          provider: "open-meteo",
          source: "climate_api",
          period: "June to September, 2023–2025 average",
          observed_at: "2026-11-16T09:00:00Z",
        },
      }),
    });
    renderApp(`/history/${RESULT.id}`);
    const climate = (await screen.findByRole("heading", { name: /climate summary/i })).closest("section");
    expect(within(climate).getAllByText("Climate average")).toHaveLength(3);
    expect(within(climate).getByText(/averages for/i)).toHaveTextContent(
      /Pune, Maharashtra, India \(June to September, 2023–2025 average\).*average for one month/i,
    );
    expect(within(climate).queryByText(/snapshot/i)).not.toBeInTheDocument();
  });
});
