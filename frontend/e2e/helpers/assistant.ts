import { expect, type Page } from "@playwright/test";
import type { Api, Row } from "./api";
import { waitFor } from "./wait";

export const NO_MODEL = "Frappe Flow has no chat model on this site, so Wikify has no assistant";

// Local models serve the import pipeline only. The assistant needs a provider set up in Flow.
export async function hasAssistant(api: Api): Promise<boolean> {
	return Boolean(await api.getValue("Flow Agent", "wikify/Wikify", "enabled"));
}

export async function openAssistant(page: Page): Promise<void> {
	await page.locator("nav").getByText("Assistant", { exact: true }).click();
	await expect(page.getByRole("textbox", { name: "Ask Wikify…" })).toBeVisible();
}

export async function sendPrompt(page: Page, text: string): Promise<void> {
	const input = page.getByRole("textbox", { name: "Ask Wikify…" });
	await input.fill(text);
	await input.press("Enter");
}

// Waits for the Flow Run the prompt started to end, or to stop for an approval.
async function waitForTurn(api: Api, prompt: string, timeout: number): Promise<Row> {
	const [run] = await waitFor(
		() =>
			api.getList("Flow Run", {
				filters: { input: prompt },
				fields: ["name", "session", "status", "output", "error"],
			}),
		(runs) => runs.length > 0 && runs[0].status !== "Running",
		{ timeout, interval: 2_000, label: `assistant turn "${prompt}"` },
	);
	return run;
}

// Approves every card of the turn, and returns its Flow Run once it ends.
export async function finishTurn(
	page: Page,
	api: Api,
	prompt: string,
	timeout: number,
): Promise<Row> {
	const approve = page.getByRole("button", { name: "Approve", exact: true }).first();
	const deadline = Date.now() + timeout;
	let run = await waitForTurn(api, prompt, timeout);
	while (run.status === "Paused" && Date.now() < deadline) {
		if (await approve.isVisible()) await approve.click();
		await page.waitForTimeout(1_000);
		run = await waitForTurn(api, prompt, deadline - Date.now());
	}
	return run;
}
