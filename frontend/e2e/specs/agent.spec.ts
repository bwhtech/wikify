import type { Locator, Page } from "@playwright/test";
import type { Api, Row } from "../helpers/api";
import { iconButton, waitForTurn } from "../helpers/assistant";
import { PREFIX } from "../helpers/env";
import { expect, test } from "../helpers/test";
import { waitFor } from "../helpers/wait";
import { textPage, wikiPages } from "../helpers/wikify";

// Turns share the single worker with every parse on the site, so a turn can queue for minutes.
const TURN_TIMEOUT = 600_000;
const TEST_TIMEOUT = 720_000;
const createdSessions = new Set<string>();

type Turn = { session: Row; messages: Row[] };

async function openAssistant(page: Page, importName: string, wikiPage?: string): Promise<Locator> {
	await page.goto(`/wikify/import/${importName}/wiki${wikiPage ? `?page=${wikiPage}` : ""}`);
	await page.locator("nav").getByText("Assistant", { exact: true }).click();
	const panel = page.getByRole("complementary").filter({ hasText: "Assistant" });
	await expect(panel.getByPlaceholder("Ask the assistant…")).toBeVisible();
	return panel;
}

async function sendPrompt(panel: Locator, text: string): Promise<void> {
	const input = panel.getByPlaceholder("Ask the assistant…");
	await input.fill(text);
	await input.press("Enter");
}

async function findSession(api: Api, sourceDocument: string, title: string): Promise<string> {
	const rows = await waitFor(
		() =>
			api.getList("Wikify Agent Session", {
				filters: { source_document: sourceDocument, title: title.slice(0, 120) },
				fields: ["name"],
			}),
		(found) => found.length > 0,
		{ timeout: 60_000, label: `agent session titled "${title}"` },
	);
	createdSessions.add(rows[0].name);
	return rows[0].name;
}

async function readSession(api: Api, sessionId: string): Promise<Turn> {
	const result = await api.call("wikify.api.agent.get_session", { session_id: sessionId });
	return { session: result.session, messages: result.messages };
}

function toolRows(rows: Row[], names: string[]): Row[] {
	return rows.filter((row) => row.role === "tool" && names.includes(row.tool_name));
}

function finalReply(rows: Row[]): Row {
	return rows.filter((row) => row.role === "assistant").at(-1)!;
}

async function settle(api: Api, sessionId: string): Promise<void> {
	await waitFor(
		() => readSession(api, sessionId),
		({ session }) => !session.is_running,
		{ timeout: TURN_TIMEOUT, interval: 3_000, label: `${sessionId} idle` },
	).catch((error) => console.warn(`cleanup: ${error.message}`));
}

// Sends the prompt and waits for the turn; a second try covers a turn where the model skipped the tool.
async function ask(
	page: Page,
	api: Api,
	fixture: { import: string; sourceDocument: string },
	prompt: string,
	done: () => Promise<boolean>,
	wikiPage?: string,
): Promise<Row[]> {
	const panel = await openAssistant(page, fixture.import, wikiPage);
	let rows: Row[] = [];
	for (let attempt = 1; attempt <= 2; attempt++) {
		const text = attempt === 1 ? prompt : `${prompt} (retry)`;
		await sendPrompt(panel, text);
		const sessionId = await findSession(api, fixture.sourceDocument, prompt);
		rows = await waitForTurn(api, sessionId, text, TURN_TIMEOUT);
		if (await done()) break;
	}
	return rows;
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

	test.afterAll(async ({ api }) => {
		test.setTimeout(TURN_TIMEOUT + 60_000);
		for (const sessionId of createdSessions) {
			await settle(api, sessionId);
			await api
				.delete("Wikify Agent Session", sessionId)
				.catch((error) => console.warn(`cleanup: ${error.message}`));
		}
		createdSessions.clear();
	});

	test(
		"F-AGENT-01 list the pages of the draft wiki",
		{ tag: ["@functional", "@llm", "@agent", "@sanity"] },
		async ({ page, api, fixture }) => {
			test.setTimeout(TEST_TIMEOUT);
			const pages = await wikiPages(api, fixture.agent.wikiSpace);
			const prompt = `${PREFIX} agent ${Date.now()} List the pages of this draft wiki.`;
			const rows = await ask(page, api, fixture.agent, prompt, async () => true);
			expect(finalReply(rows).status).toBe("done");
			expect(toolRows(rows, ["read_wiki_tree"]).length).toBeGreaterThan(0);
			const leaf = pages.find((row) => !row.is_group && row.title !== "Contents")!;
			expect(finalReply(rows).content).toContain(leaf.title);
		},
	);

	test(
		"F-AGENT-03 rename a wiki page, the tree and the Done list follow",
		{ tag: ["@functional", "@llm", "@agent"] },
		async ({ page, api, fixture }) => {
			test.setTimeout(2 * TEST_TIMEOUT);
			const target = await textPage(api, fixture.agent.wikiSpace);
			const stamp = Date.now();
			const newTitle = `${PREFIX} agent ${stamp} renamed`;
			const prompt = `${PREFIX} agent ${stamp} Rename the wiki page "${target.title}" to "${newTitle}".`;
			try {
				await ask(
					page,
					api,
					fixture.agent,
					prompt,
					async () => (await pageValue(api, target.name, "title")) === newTitle,
				);
				expect(await pageValue(api, target.name, "title")).toBe(newTitle);
				await expect(
					page.getByRole("navigation", { name: "Wiki pages" }).getByText(newTitle, { exact: true }),
				).toBeVisible();

				await page.goto(`/wikify/import/${fixture.agent.import}/overview`);
				await page.getByRole("radio", { name: /^Done \d+/ }).click();
				await expect(page.getByText(`Renamed '${target.title}' to '${newTitle}'`).first()).toBeVisible();
			} finally {
				await restorePage(api, target.name, { title: target.title });
			}
		},
	);

	test(
		"F-AGENT-05 create a page, then delete it after the confirm card",
		{ tag: ["@functional", "@llm", "@agent"] },
		async ({ page, api, fixture }) => {
			test.setTimeout(2 * TEST_TIMEOUT);
			const group = (await wikiPages(api, fixture.agent.wikiSpace)).find((row) => row.is_group)!;
			const stamp = Date.now();
			const title = `${PREFIX} agent ${stamp} scratch page`;
			const created = () =>
				api.getList("Wiki Document", { filters: { title, parent_wiki_document: group.name } });
			try {
				await ask(
					page,
					api,
					fixture.agent,
					`${PREFIX} agent ${stamp} Create a page titled "${title}" in the group "${group.title}" with the text "Scratch".`,
					async () => (await created()).length === 1,
				);
				const [scratch] = await created();
				expect(await pageValue(api, scratch.name, "is_published")).toBe(0);

				const panel = page.getByRole("complementary").filter({ hasText: "Assistant" });
				await sendPrompt(panel, `Delete the page "${title}".`);
				await expect(panel.getByRole("button", { name: "Run it" })).toBeVisible({ timeout: TURN_TIMEOUT });
				expect(await created()).toHaveLength(1);
				await panel.getByRole("button", { name: "Run it" }).click();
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
			test.setTimeout(2 * TEST_TIMEOUT);
			const target = await textPage(api, fixture.agent.wikiSpace);
			const stamp = Date.now();
			const marker = `Checked by the e2e suite ${stamp}.`;
			const prompt = `${PREFIX} agent ${stamp} Add the sentence "${marker}" as the last line of the wiki page "${target.title}".`;
			try {
				await ask(
					page,
					api,
					fixture.agent,
					prompt,
					async () => ((await pageValue(api, target.name, "content")) || "").includes(marker),
					target.name,
				);
				expect(await pageValue(api, target.name, "content")).toContain(marker);
				await expect(page.locator(".wiki-page-body").getByText(marker)).toBeVisible();

				await page.goto(`/wikify/import/${fixture.agent.import}/overview`);
				await page.getByRole("radio", { name: /^Done \d+/ }).click();
				await expect(page.getByText(/^Edited the page on/).first()).toBeVisible();
				await page.getByRole("button", { name: "Undo" }).first().click();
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
			test.setTimeout(2 * TEST_TIMEOUT);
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
					fixture.agent,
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

	test(
		"F-AGENT-11 cancel a long turn mid-way, then send a new prompt",
		{
			tag: ["@functional", "@llm", "@agent"],
			annotation: { type: "issue", description: "https://github.com/bwhtech/wikify/issues/24" },
		},
		async ({ page, api, fixture }) => {
			// Waits: queue (TURN_TIMEOUT) + stop (15 s) + follow-up or cleanup settle (TURN_TIMEOUT), so a timeout can't hide the bug.
			test.setTimeout(TURN_TIMEOUT * 2 + 120_000);
			const { sourceDocument } = fixture.agent;
			const pages = (await wikiPages(api, fixture.agent.wikiSpace)).filter((row) => !row.is_group);
			const pageCount = await api.getValue("Wikify Import", fixture.agent.import, "page_count");
			const prompt =
				`${PREFIX} agent ${Date.now()} Read the wiki pages strictly one at a time: call read_wiki_page for ONE page, wait for its result, ` +
				`then call it for the next one. Never put more than one tool call in a step. Read all ${pages.length} pages, ` +
				`then call read_page for each of the ${pageCount} PDF pages the same way, then list the wiki pages without figures.`;
			const followUp = "How many PDF pages does this document have? Answer with one number.";
			let sessionId = "";
			try {
				const panel = await openAssistant(page, fixture.agent.import);
				await sendPrompt(panel, prompt);
				sessionId = await findSession(api, sourceDocument, prompt);
				// A turn's rows are committed only when it ends, so progress is read from the live tool cards.
				const toolCards = panel.getByText(/^read_(wiki_page|page)$/);
				await expect
					.poll(() => toolCards.count(), { timeout: TURN_TIMEOUT })
					.toBeGreaterThanOrEqual(2);

				await iconButton(page, "lucide-square", panel).click();
				const toolsAtStop = await toolCards.count();
				await waitFor(
					() => api.getValue("Wikify Agent Session", sessionId, "is_running"),
					(running) => !running,
					{ timeout: 15_000, interval: 1_000, label: "is_running = 0 after Stop" },
				);
				const { messages } = await readSession(api, sessionId);
				// The step in flight when Stop landed may still record its one tool call.
				expect(messages.filter((row) => row.role === "tool").length).toBeLessThanOrEqual(
					toolsAtStop + 1,
				);

				await sendPrompt(panel, followUp);
				const rows = await waitForTurn(api, sessionId, followUp, TURN_TIMEOUT);
				const reply = finalReply(rows);
				expect(reply.status).toBe("done");
				expect(reply.content).toContain(String(pageCount));
			} finally {
				if (sessionId) await settle(api, sessionId);
			}
		},
	);

	test(
		"F-AGENT-12 new session, rename it, archive it",
		{ tag: ["@functional", "@llm", "@agent", "@sanity"] },
		async ({ page, api, fixture }) => {
			test.setTimeout(TEST_TIMEOUT);
			const { sourceDocument } = fixture.agent;
			const stamp = Date.now();
			const firstPrompt = `${PREFIX} agent ${stamp} session list check`;
			const newTitle = `${PREFIX} agent ${stamp} renamed`;
			const panel = await openAssistant(page, fixture.agent.import);
			const header = panel.locator("header");

			await iconButton(page, "lucide-plus", header).click();
			await sendPrompt(panel, firstPrompt);
			const sessionId = await findSession(api, sourceDocument, firstPrompt);
			expect(await api.getValue("Wikify Agent Session", sessionId, ["title", "status"])).toEqual({
				title: firstPrompt,
				status: "Active",
			});

			await iconButton(page, "lucide-history", header).click();
			await expect(page.getByRole("menuitem", { name: firstPrompt })).toBeVisible();
			await page.keyboard.press("Escape");

			await iconButton(page, "lucide-pencil", header).click();
			const dialog = page.getByRole("dialog");
			await expect(dialog.getByText("Rename chat")).toBeVisible();
			await dialog.getByLabel("Chat title").fill(newTitle);
			await dialog.getByRole("button", { name: "Save" }).click();
			await expect(dialog).toBeHidden();
			expect(await api.getValue("Wikify Agent Session", sessionId, "title")).toBe(newTitle);

			await iconButton(page, "lucide-history", header).click();
			await expect(page.getByRole("menuitem", { name: newTitle })).toBeVisible();
			await expect(page.getByRole("menuitem", { name: firstPrompt })).toHaveCount(0);
			await page.keyboard.press("Escape");

			await iconButton(page, "lucide-archive", header).click();
			await expect
				.poll(() => api.getValue("Wikify Agent Session", sessionId, "status"))
				.toBe("Archived");

			const reopened = await openAssistant(page, fixture.agent.import);
			await iconButton(page, "lucide-history", reopened.locator("header")).click();
			await expect(page.getByRole("menu")).toBeVisible();
			await expect(page.getByRole("menuitem", { name: newTitle })).toHaveCount(0);
		},
	);

	test(
		"F-AGENT-13 session with 40+ messages remembers its first message",
		{
			tag: ["@functional", "@llm", "@agent"],
			annotation: { type: "issue", description: "https://github.com/bwhtech/wikify/issues/25" },
		},
		async ({ page, api, fixture }) => {
			test.setTimeout(TEST_TIMEOUT);
			const { sourceDocument } = fixture.agent;
			const stamp = Date.now();
			const codeWord = `ZEPHYR${stamp % 100000}`;
			const pageCount = await api.getValue("Wikify Import", fixture.agent.import, "page_count");
			const title = `${PREFIX} agent ${stamp} long history`;
			const { session_id: sessionId } = await api.call("wikify.api.agent.new_session", {
				scope: "document",
				source_document: sourceDocument,
			});
			createdSessions.add(sessionId);
			await api.call("wikify.api.agent.rename_session", { session_id: sessionId, title });

			// One earlier tool-heavy turn, built by REST: the code word lives only in the first user message.
			const calls = Array.from({ length: 42 }, (_, index) => ({
				id: `call_e2e_${stamp}_${index}`,
				name: "read_page",
				args: { page_no: (index % pageCount) + 1 },
			}));
			const history: Row[] = [
				{
					role: "user",
					content: `${PREFIX} agent ${stamp} Remember this code word for later in this chat: ${codeWord}.`,
				},
				{ role: "assistant", content: "Noted. I will keep it in mind." },
				{ role: "user", content: "Read every page of this document seven times." },
				{ role: "assistant", content: "", tool_calls: JSON.stringify(calls) },
				...calls.map((call) => ({
					role: "tool",
					tool_name: call.name,
					tool_call_id: call.id,
					content: `Page ${call.args.page_no} read.`,
				})),
				{ role: "assistant", content: `I read all ${pageCount} pages seven times.` },
			];
			for (const message of history) {
				await api.call("frappe.client.insert", {
					doc: { doctype: "Wikify Agent Message", session: sessionId, status: "done", ...message },
				});
			}
			const seeded = (await readSession(api, sessionId)).messages;
			expect(seeded.map((row) => row.role)).toEqual(history.map((row) => row.role));
			expect(seeded.filter((row) => row.role === "tool").length).toBeGreaterThanOrEqual(40);

			const panel = await openAssistant(page, fixture.agent.import);
			await iconButton(page, "lucide-history", panel.locator("header")).click();
			await page.getByRole("menuitem", { name: title }).click();
			await expect(panel.getByText(`I read all ${pageCount} pages seven times.`)).toBeVisible();
			const prompt =
				"What was the code word I gave you in my first message of this chat? Reply with only the code word.";
			await sendPrompt(panel, prompt);

			const rows = await waitForTurn(api, sessionId, prompt, TURN_TIMEOUT);
			const reply = finalReply(rows);
			expect(reply.status).toBe("done");
			expect(reply.content).toContain(codeWord);
		},
	);
});
