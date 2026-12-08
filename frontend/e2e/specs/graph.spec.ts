import type { Response } from "@playwright/test";
import type { Api } from "../helpers/api";
import { expect, test } from "../helpers/test";

type Counts = Record<string, number>;

async function sectionCount(api: Api, sourceDocuments: string[]): Promise<number> {
	const rows = await api.getList("Source Section", {
		filters: { source_document: ["in", sourceDocuments] },
	});
	return rows.length;
}

function nodeKinds(body: any): Counts {
	const counts: Counts = {};
	for (const node of body.data.nodes) counts[node.kind] = (counts[node.kind] || 0) + 1;
	return counts;
}

function isGraphResponse(method: string) {
	return (response: Response) =>
		response.url().includes(`wikify.api.graph.${method}`) && response.ok();
}

// No page links to the graphs any more, so the spec opens them by URL.
test.describe("graph", () => {
	test(
		"F-GRAPH-01 document graph and project graph",
		{ tag: ["@functional", "@graph", "@sanity"] },
		async ({ page, api, fixture }) => {
			const sourceDocument = fixture.review.sourceDocument;

			await expect(async () => {
				const graph = page.waitForResponse(isGraphResponse("get_document_graph"));
				await page.goto(`/wikify/import/${fixture.review.import}/graph`);
				await expect(page).toHaveURL(new RegExp(`/wikify/import/${fixture.review.import}/graph$`));
				const before = await sectionCount(api, [sourceDocument]);
				const kinds = nodeKinds(await (await graph).json());
				await expect(page.locator("canvas")).toBeVisible();
				const after = await sectionCount(api, [sourceDocument]);
				expect([before, after]).toContain(kinds.section);
				expect(kinds.document).toBe(1);
			}).toPass({ timeout: 90_000 });

			await expect(async () => {
				const graph = page.waitForResponse(isGraphResponse("get_project_graph"));
				await page.goto(`/wikify/project/${fixture.project}/graph`);
				await expect(page).toHaveURL(new RegExp(`/wikify/project/${fixture.project}/graph$`));
				const documents = (
					await api.getList("Source Document", { filters: { project: fixture.project } })
				).map((row) => row.name);
				const before = await sectionCount(api, documents);
				const kinds = nodeKinds(await (await graph).json());
				await expect(page.locator("canvas")).toBeVisible();
				await expect(page.getByRole("combobox")).toHaveText("All documents");
				const after = await sectionCount(api, documents);
				expect(kinds.document).toBe(documents.length);
				expect([before, after]).toContain(kinds.section);
			}).toPass({ timeout: 90_000 });
		},
	);
});
