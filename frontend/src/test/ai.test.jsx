// The "In plain words" panel: an optional, server-switched explanation of a
// result written by a language model.

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { CONFIG, RESULT, SIGNED_IN, fail, mockApi, ok, renderApp } from "./helpers.jsx";

const AI_CONFIG = { ...CONFIG, ai_explanation: { enabled: true, provider: "openrouter", model: "google/gemma" } };
const EXPLANATION = {
  summary: "Rice fits these warm, wet readings well.",
  why: ["Humidity is typical for rice."],
  risks: ["Waterlogging if drainage is poor."],
  next_steps: ["Build bunds before the rains."],
  model: "google/gemma-4-31b-it:free",
  provider: "openrouter",
  generated_at: "2026-12-11T09:00:00Z",
};

async function panel() {
  return (await screen.findByRole("heading", { name: /in plain words/i })).closest("section");
}

describe("AI explanation panel", () => {
  it("is hidden when the server has AI explanations switched off", async () => {
    mockApi({ ...SIGNED_IN, [`GET /api/predictions/${RESULT.id}`]: ok(RESULT) });
    renderApp(`/history/${RESULT.id}`);
    await screen.findByRole("heading", { name: /alternative crops/i });
    expect(screen.queryByRole("heading", { name: /in plain words/i })).not.toBeInTheDocument();
  });

  it("writes an explanation on request and labels it as AI-written", async () => {
    const calls = mockApi({
      ...SIGNED_IN,
      "GET /api/config": ok(AI_CONFIG),
      [`GET /api/predictions/${RESULT.id}`]: ok({ ...RESULT, ai_explanation: null }),
      [`POST /api/predictions/${RESULT.id}/explanation`]: ok({ explanation: EXPLANATION, cached: false }, 201),
    });
    renderApp(`/history/${RESULT.id}`);
    const section = await panel();
    expect(within(section).getByText(/ai-written, not the model/i)).toBeInTheDocument();

    await userEvent.click(within(section).getByRole("button", { name: /explain this result/i }));
    expect(await within(section).findByText(EXPLANATION.summary)).toBeInTheDocument();
    expect(within(section).getByText("Waterlogging if drainage is poor.")).toBeInTheDocument();
    expect(within(section).getByText(/written by/i)).toHaveTextContent("google/gemma-4-31b-it:free");

    const post = calls.find((call) => call.method === "POST");
    expect(post.body).toEqual({});
    expect(post.headers["X-CSRFToken"]).toBe("csrf-1");
  });

  it("shows a saved explanation straight away and can ask for a new one", async () => {
    const calls = mockApi({
      ...SIGNED_IN,
      "GET /api/config": ok(AI_CONFIG),
      [`GET /api/predictions/${RESULT.id}`]: ok({ ...RESULT, ai_explanation: EXPLANATION }),
      [`POST /api/predictions/${RESULT.id}/explanation`]: ok(
        { explanation: { ...EXPLANATION, summary: "Rice, explained again." }, cached: false },
        201,
      ),
    });
    renderApp(`/history/${RESULT.id}`);
    const section = await panel();
    expect(within(section).getByText(EXPLANATION.summary)).toBeInTheDocument();

    await userEvent.click(within(section).getByRole("button", { name: /write it again/i }));
    expect(await within(section).findByText("Rice, explained again.")).toBeInTheDocument();
    expect(calls.find((call) => call.method === "POST").body).toEqual({ refresh: true });
  });

  it("explains a provider failure without hiding the rest of the result", async () => {
    mockApi({
      ...SIGNED_IN,
      "GET /api/config": ok(AI_CONFIG),
      [`GET /api/predictions/${RESULT.id}`]: ok(RESULT),
      [`POST /api/predictions/${RESULT.id}/explanation`]: fail(
        504,
        "AI_TIMEOUT",
        "The AI explanation took too long. Please try again.",
      ),
    });
    renderApp(`/history/${RESULT.id}`);
    const section = await panel();
    await userEvent.click(within(section).getByRole("button", { name: /explain this result/i }));
    expect(await within(section).findByText(/took too long/i)).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: /explain this result/i })).toBeEnabled();
    expect(screen.getByRole("heading", { name: /alternative crops/i })).toBeInTheDocument();
  });
});
