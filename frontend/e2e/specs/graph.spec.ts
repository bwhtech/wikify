import type { Page, Response } from "@playwright/test";
import type { Api } from "../helpers/api";
import { expect, test } from "../helpers/test";
import { escapeRegExp } from "../helpers/wikify";

type Counts = Record<string, number>;

async function typeLabels(api: Api): Promise<Record<string, string>> {
	const types = await api.getList("Section Type", {
		fields: ["type_name", "label"],
		orderBy: "creation asc",
	});
	return Object.fromEntries(types.map((type) => [type.type_name, type.label || type.type_name]));
}

// Section counts keyed by Section Type label ("Untagged" for none), and per source document for each label.
async function sectionCounts(api: Api, sourceDocuments: string[], labels: Record<string, string>) {
	const rows = await api.getList("Source Section", {
		filters: { source_document: ["in", sourceDocuments] },
		fields: ["source_document", "section_type"],
	});
	const byType: Counts = {};
	const byDocument: Record<string, Counts> = {};
	for (const row of rows) {
		const label = row.section_type ? labels[row.section_type] : "Untagged";
		byType[label] = (byType[label] || 0) + 1;
		byDocument[label] ??= {};
		byDocument[label][row.source_document] = (byDocument[label][row.source_document] || 0) + 1;
	}
	return { total: rows.length, byType, byDocument };
}

function taggedOnly(byType: Counts): Counts {
	return Object.fromEntries(Object.entries(byType).filter(([label]) => label !== "Untagged"));
}

// Reads "<label> <count>" buttons (Explore type rail, graph legend chips) for every known label.
async function labelledCounts(page: Page, labels: string[]): Promise<Counts> {
	const counts: Counts = {};
	for (const label of new Set(labels)) {
		const buttons = page.getByRole("button", {
			name: new RegExp(`^${escapeRegExp(label)} (\\d+)$`),
		});
		for (const name of await buttons.allInnerTexts()) {
			const count = name.match(/(\d+)\s*$/)?.[1];
			if (count) counts[label] = Number(count);
		}
	}
	return counts;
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
			const labels = await typeLabels(api);
			const allLabels = Object.values(labels);
			const sourceDocument = fixture.review.sourceDocument;

			await expect(async () => {
				const graph = page.waitForResponse(isGraphResponse("get_document_graph"));
				await page.goto(`/wikify/import/${fixture.review.import}/graph`);
				await expect(page).toHaveURL(new RegExp(`/wikify/import/${fixture.review.import}/graph$`));
				const before = await sectionCounts(api, [sourceDocument], labels);
				const kinds = nodeKinds(await (await graph).json());
				await expect(page.locator("canvas")).toBeVisible();
				const legend = await labelledCounts(page, allLabels);
				const after = await sectionCounts(api, [sourceDocument], labels);
				expect([before.total, after.total]).toContain(kinds.section);
				expect(kinds.document).toBe(1);
				expect([taggedOnly(before.byType), taggedOnly(after.byType)]).toContainEqual(legend);
			}).toPass({ timeout: 90_000 });

			await expect(async () => {
				const graph = page.waitForResponse(isGraphResponse("get_project_graph"));
				await page.goto(`/wikify/project/${fixture.project}/graph`);
				await expect(page).toHaveURL(new RegExp(`/wikify/project/${fixture.project}/graph$`));
				const documents = await api.getList("Source Document", {
					filters: { project: fixture.project },
				});
				const before = await sectionCounts(
					api,
					documents.map((row) => row.name),
					labels,
				);
				const kinds = nodeKinds(await (await graph).json());
				await expect(page.locator("canvas")).toBeVisible();
				await expect(page.getByRole("combobox")).toHaveText("All documents");
				const legend = await labelledCounts(page, allLabels);
				const after = await sectionCounts(
					api,
					documents.map((row) => row.name),
					labels,
				);
				expect(kinds.document).toBe(documents.length);
				expect([before.total, after.total]).toContain(kinds.section);
				expect([taggedOnly(before.byType), taggedOnly(after.byType)]).toContainEqual(legend);
			}).toPass({ timeout: 90_000 });
		},
	);
});
