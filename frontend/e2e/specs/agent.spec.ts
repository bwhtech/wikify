import type { Page } from "@playwright/test";
import type { Api, Row } from "../helpers/api";
import {
	NO_MODEL,
	hasAssistant,
	openAssistant,
	sendPrompt,
	finishTurn,
} from "../helpers/assistant";
import { PREFIX } from "../helpers/env";
import { expect, test } from "../helpers/test";
import { textPage, wikiPages } from "../helpers/wikify";

const TURN_TIMEOUT = 300_000;
const createdSessions = new Set<string>();

// Sends the prompt and waits for the turn; a second try covers a turn where the model skipped the tool.
async function ask(
	page: Page,
	api: Api,
	importName: string,
	prompt: string,
	done: () => Promise<boolean>,
	wikiPage?: string,
): Promise<Row> {
	await page.goto(`/wikify/import/${importName}/wiki${wikiPage ? `?page=${wikiPage}` : ""}`);
	await openAssistant(page);
	let run: Row = {};
	for (let attempt = 1; attempt <= 2; attempt++) {
		const text = attempt === 1 ? prompt : `${prompt} (retry)`;
		await sendPrompt(page, text);
		run = await finishTurn(page, api, text, TURN_TIMEOUT);
		createdSessions.add(run.session);
		if (await done()) break;
	}
	return run;
}

async function pageValue(api: Api, name: string, field: string) {
	return api.getValue("Wiki Document", name, field);
}

// Puts a page back by REST so a spec leaves the shared fixture as it found it.
async function restorePage(api: Api, name: string, values: Row): Promise<void> {
	await api.setValue("Wiki Document", name, values).catch((error) => {
		console.warn(`cleanup: restore ${name}: ${error.message}`);
	});
}

test.describe("assistant", () => {
	test.describe.configure({ retries: 1 });

	test.beforeAll(async ({ api }) => {
		test.skip(!(await hasAssistant(api)), NO_MODEL);
	});

	test.afterAll(async ({ api }) => {
		for (const session of createdSessions) {
			await api
				.delete("Flow Session", session)
				.catch((error) => console.warn(`cleanup: ${error.message}`));
		}
		createdSessions.clear();
	});

	test(
		"F-AGENT-01 list the pages of the draft wiki",
		{ tag: ["@functional", "@llm", "@agent", "@sanity"] },
		async ({ page, api, fixture }) => {
			test.setTimeout(2 * TURN_TIMEOUT + 60_000);
			const pages = await wikiPages(api, fixture.agent.wikiSpace);
			const prompt = `${PREFIX} agent ${Date.now()} List the pages of this draft wiki.`;
			const run = await ask(page, api, fixture.agent.import, prompt, async () => true);
			expect(run.status, run.error).toBe("Completed");
			const leaf = pages.find((row) => !row.is_group && row.title !== "Contents")!;
			expect(run.output).toContain(leaf.title);
		},
	);

	test(
		"F-AGENT-03 rename a wiki page, the tree and the Done list follow",
		{ tag: ["@functional", "@llm", "@agent"] },
		async ({ page, api, fixture }) => {
			test.setTimeout(3 * TURN_TIMEOUT);
			const target = await textPage(api, fixture.agent.wikiSpace);
			const stamp = Date.now();
			const newTitle = `${PREFIX} agent ${stamp} renamed`;
			const prompt = `${PREFIX} agent ${stamp} Rename the wiki page "${target.title}" to "${newTitle}".`;
			try {
				await ask(
					page,
					api,
					fixture.agent.import,
					prompt,
					async () => (await pageValue(api, target.name, "title")) === newTitle,
				);
				expect(await pageValue(api, target.name, "title")).toBe(newTitle);
				await expect(
					page.getByRole("navigation", { name: "Wiki pages" }).getByText(newTitle, { exact: true }),
				).toBeVisible();

				await page.goto(`/wikify/import/${fixture.agent.import}/wiki`);
				await page.getByRole("button", { name: /^Done \d+/ }).click();
				await expect(page.getByText(`Renamed '${target.title}' to '${newTitle}'`).first()).toBeVisible();
			} finally {
				await restorePage(api, target.name, { title: target.title });
			}
		},
	);

	test(
		"F-AGENT-05 create a page, then delete it after the approval card",
		{ tag: ["@functional", "@llm", "@agent"] },
		async ({ page, api, fixture }) => {
			test.setTimeout(3 * TURN_TIMEOUT);
			const group = (await wikiPages(api, fixture.agent.wikiSpace)).find((row) => row.is_group)!;
			const stamp = Date.now();
			const title = `${PREFIX} agent ${stamp} scratch page`;
			const created = () =>
				api.getList("Wiki Document", { filters: { title, parent_wiki_document: group.name } });
			try {
				await ask(
					page,
					api,
					fixture.agent.import,
					`${PREFIX} agent ${stamp} Create a page titled "${title}" in the group "${group.title}" with the text "Scratch".`,
					async () => (await created()).length === 1,
				);
				const [scratch] = await created();
				expect(await pageValue(api, scratch.name, "is_published")).toBe(0);

				await sendPrompt(page, `Delete the page "${title}".`);
				const approve = page.getByRole("button", { name: "Approve" });
				await expect(approve).toBeVisible({ timeout: TURN_TIMEOUT });
				expect(await created()).toHaveLength(1);
				await approve.click();
				await expect.poll(async () => (await created()).length, { timeout: TURN_TIMEOUT }).toBe(0);
			} finally {
				for (const row of await created())
					await api
						.call("wikify.tests.e2e_support.delete_wiki_page", { wiki_document: row.name })
						.catch((error) => console.warn(`cleanup: ${error.message}`));
			}
		},
	);

	test(
		"F-AGENT-06 edit a page's text, then undo it from the Done list",
		{ tag: ["@functional", "@llm", "@agent"] },
		async ({ page, api, fixture }) => {
			test.setTimeout(3 * TURN_TIMEOUT);
			const target = await textPage(api, fixture.agent.wikiSpace);
			const stamp = Date.now();
			const marker = `Checked by the e2e suite ${stamp}.`;
			const prompt = `${PREFIX} agent ${stamp} Add the sentence "${marker}" as the last line of the wiki page "${target.title}".`;
			try {
				await ask(
					page,
					api,
					fixture.agent.import,
					prompt,
					async () => ((await pageValue(api, target.name, "content")) || "").includes(marker),
					target.name,
				);
				expect(await pageValue(api, target.name, "content")).toContain(marker);
				await expect(page.locator(".wiki-page-body").getByText(marker)).toBeVisible();

				await page.goto(`/wikify/import/${fixture.agent.import}/wiki`);
				await page.getByRole("button", { name: /^Done \d+/ }).click();
				await expect(page.getByText(/Edited the page on/).first()).toBeVisible();
				await page.getByRole("button", { name: "Undo", exact: true }).first().click();
				await expect.poll(() => pageValue(api, target.name, "content")).toBe(target.content);
			} finally {
				await restorePage(api, target.name, { content: target.content });
			}
		},
	);

	test(
		"F-AGENT-08 add a PDF page's image to a wiki page",
		{ tag: ["@functional", "@llm", "@agent"] },
		async ({ page, api, fixture }) => {
			test.setTimeout(3 * TURN_TIMEOUT);
			const target = await textPage(api, fixture.agent.wikiSpace);
			const image = await api.getValue(
				"Source Page",
				{ source_document: fixture.agent.sourceDocument, page_no: 1 },
				"image",
			);
			try {
				await ask(
					page,
					api,
					fixture.agent.import,
					`${PREFIX} agent ${Date.now()} Add the image of PDF page 1 to the wiki page "${target.title}".`,
					async () => ((await pageValue(api, target.name, "content")) || "").includes(image),
				);
				const content = await pageValue(api, target.name, "content");
				expect(content).toContain(`![Page 1](${image})`);
				expect(content.startsWith(target.content.trimEnd())).toBe(true);
			} finally {
				await restorePage(api, target.name, { content: target.content });
			}
		},
	);
});
